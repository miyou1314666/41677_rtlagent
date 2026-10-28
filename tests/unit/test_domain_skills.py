"""Domain retrieval, lazy body loading and dependency-safe prompt budgeting."""

from dataclasses import replace
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from agent.context.prompts import build_messages
from agent.context.runtime_skills import RuntimeSkillCatalog
from agent.solver.stages import decompose_problem


SKILL_ROOT = Path(__file__).resolve().parents[2] / "skill"
INTERFACE = "module TopModule(input logic clk, input logic data, output logic y);"


class DomainSkillTests(unittest.TestCase):
    def setUp(self):
        self.catalog = RuntimeSkillCatalog()

    def test_bit_operation_guidance_is_scoped_in_actual_model_messages(self):
        cases = (
            ("Rotate the input left by one bit.", "rotate-left by one",
             ("slot-width temporary", "MSB-first assembly")),
            ("Capture serial bits LSB-first and publish the completed word.",
             "LSB-first uses", ("slot-width temporary", "rotate-left by one")),
            ("Pack values into padded output slots.", "slot-width temporary",
             ("MSB-first assembly", "rotate-left by one")),
            ("flags[0] indicates overflow; flags[2] reports completion.",
             "specified bit", ("slot-width temporary", "MSB-first assembly", "rotate-left by one")),
        )
        for prompt, retained, excluded in cases:
            for repair in (False, True):
                with self.subTest(prompt=prompt, repair=repair):
                    bundle = self.bundle(prompt, repair=repair)
                    text = "\n".join(message["content"] for message in bundle.messages)
                    self.assertIn(prompt, text)
                    self.assertIn(retained, text)
                    for fragment in excluded:
                        self.assertNotIn(fragment, text)
                    self.assertEqual(bundle.manifest["packing"]["domain_skills"]["omitted"], [])

    def bundle(self, prompt, *, repair=False, limit=30000, selection=None):
        problem = decompose_problem(prompt, INTERFACE)
        phase = "repair" if repair else "generation"
        selection = selection or self.catalog.retrieve(problem["retrieval_features"], phase=phase)
        stage = self.catalog.load("rtl-candidate-repair" if repair else "rtl-candidate-generation")
        return build_messages(
            prompt, INTERFACE, "module TopModule; endmodule" if repair else "", "", limit,
            stage_instructions=stage.model_instructions, stage_policy_complete=True,
            conditional_rule_packs=selection, problem_definition=problem, repair_response=repair)

    def test_phase_core_does_not_read_domain_catalog_or_bodies(self):
        read = Path.read_bytes
        paths = []

        def capture(path):
            paths.append(path)
            return read(path)

        with patch.object(Path, "read_bytes", capture):
            self.catalog.load("rtl-candidate-generation")
        self.assertEqual(paths, [SKILL_ROOT / "rtl-candidate-generation/SKILL.md"])

    def test_metadata_discovery_reads_only_the_index(self):
        read = Path.read_bytes
        paths = []

        def capture(path):
            paths.append(path)
            return read(path)

        with patch.object(Path, "read_bytes", capture):
            self.catalog.domain_metadata()
        self.assertEqual(paths, [SKILL_ROOT / "domain-skills.json"])

    def test_every_runtime_skill_is_a_registered_phase_or_domain(self):
        from agent.context.runtime_skills import RUNTIME_SKILL_IDS
        registered = set(RUNTIME_SKILL_IDS) | {rule.skill for rule in self.catalog.domain_metadata()}
        self.assertEqual(registered, {path.parent.name for path in SKILL_ROOT.glob("*/SKILL.md")})

    def test_unrelated_missing_bodies_do_not_affect_combinational_retrieval(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "domain-skills.json").write_bytes((SKILL_ROOT / "domain-skills.json").read_bytes())
            leaf = root / "rtl-combinational-logic/SKILL.md"
            leaf.parent.mkdir()
            leaf.write_bytes((SKILL_ROOT / "rtl-combinational-logic/SKILL.md").read_bytes())
            catalog = RuntimeSkillCatalog(root)
            selected = catalog.retrieve(["combinational"], phase="generation")
            self.assertEqual([rule.metadata.id for rule in selected.rules], ["combinational"])
            with self.assertRaisesRegex(ValueError, "missing"):
                catalog.retrieve(["retry_controller"], phase="generation")

    def test_retrieval_reads_each_matched_body_once_and_reuses_immutable_objects(self):
        features = ["sequential", "reset", "handshake", "serial_transmitter", "pulse"]
        read = Path.read_bytes
        paths = []

        def capture(path):
            paths.append(path)
            return read(path)

        with patch.object(Path, "read_bytes", capture):
            first = self.catalog.retrieve(features, phase="generation")
            second = self.catalog.retrieve(features, phase="repair")
        self.assertGreater(len(first.rules), 2)
        self.assertEqual(len(paths), len(set(paths)))
        self.assertEqual({rule.skill.path for rule in first.rules},
                         set(paths) - {SKILL_ROOT / "domain-skills.json"})
        for left, right in zip(first.rules, second.rules):
            self.assertIs(left.skill, right.skill)

    def test_related_rules_can_exceed_two_without_loading_fifo_or_retry(self):
        bundle = self.bundle("Implement a serial transmitter with ready/valid handshake, "
                             "synchronous reset and one-cycle pulses.")
        selected = set(bundle.conditional_rule_pack_ids)
        self.assertGreater(len(selected), 2)
        self.assertTrue({"serial_transmitter", "ready_valid", "pulse_timing"} <= selected)
        self.assertTrue({"two_entry_fifo", "retry_controller"}.isdisjoint(selected))
        audit = bundle.manifest["packing"]["domain_skills"]
        self.assertIn("sequential", audit["projected_ids"])
        self.assertEqual(audit["omitted"], [])
        self.assertEqual(set(audit["loaded_ids"]), set(audit["projected_ids"]))

    def test_plain_register_loads_only_clocked_foundation_and_reset_knowledge(self):
        bundle = self.bundle("On each clock edge use a synchronous reset; otherwise capture input data.")
        audit = bundle.manifest["packing"]["domain_skills"]
        self.assertEqual(set(audit["loaded_ids"]), {"sequential_base", "sequential"})

    def test_negated_and_unrelated_mentions_do_not_load_recipes(self):
        for text in (
                "Implement a register with no serial transmitter or retry controller.",
                "Implement a register. A two-entry FIFO is not required.",
                "Implement a combinational symbol decoder, not a temporal sequence detector."):
            with self.subTest(text=text):
                audit = self.bundle(text).manifest["packing"]["domain_skills"]
                self.assertTrue({"serial_transmitter", "retry_controller", "two_entry_fifo",
                                 "sequence_detector"}.isdisjoint(audit["loaded_ids"]))

    def test_unknown_features_do_not_load_every_domain_as_a_fallback(self):
        selection = self.catalog.retrieve(["ambiguous"], phase="generation")
        self.assertEqual(selection.rules, ())
        self.assertEqual(selection.project(), ((), ()))

    def test_negative_clock_cycle_latency_does_not_enable_pipeline_or_clocked_rules(self):
        for denial in ("Do not add a clock cycle of latency.", "There is no clock cycle of latency.",
                       "Do not add signed ports or a clock cycle of latency."):
            with self.subTest(denial=denial):
                prompt = "Implement a purely combinational multiplexer. No clock, reset or storage. " + denial
                problem = decompose_problem(prompt, INTERFACE)
                self.assertEqual(problem["classification"], "combinational")
                self.assertNotIn("pipeline", problem["retrieval_features"])
                audit = self.bundle(prompt).manifest["packing"]["domain_skills"]
                self.assertNotIn("sequential_base", audit["loaded_ids"])
        positive = decompose_problem("No signed ports or clock latency. "
                                     "A clock updates q with synchronous reset.", INTERFACE)
        self.assertEqual(positive["classification"], "sequential")

    def test_negative_domain_list_does_not_enable_sequence_guidance_for_a_register(self):
        prompt = ("On each clock edge reset synchronously or capture d into q. "
                  "There are no handshakes, FIFOs, payload transforms, counters or sequence detectors.")
        audit = self.bundle(prompt).manifest["packing"]["domain_skills"]
        self.assertEqual(set(audit["loaded_ids"]), {"sequential_base", "sequential"})

    def test_transformed_synchronous_fifo_does_not_receive_literal_raw_async_template(self):
        prompt = ("Implement a two-entry ready/valid FIFO with synchronous reset. "
                  "Transform each accepted input payload to trunc8(3*x-5) before storage.")
        bundle = self.bundle(prompt)
        audit = bundle.manifest["packing"]["domain_skills"]
        self.assertIn("two_entry_fifo", audit["loaded_ids"])
        self.assertNotIn("two_entry_fifo_template", audit["loaded_ids"])
        system = bundle.messages[0]["content"]
        self.assertNotIn("Use the public `output logic [1:0] level`", system)
        self.assertNotIn("Put the specified asynchronous reset", system)
        self.assertNotIn("head <= in_data", system)
        self.assertIn("required transformed value", system)

    def test_literal_fifo_template_requires_public_ports_async_reset_and_unchanged_data(self):
        interface = ("module TopModule(input logic clk, rst_n, in_valid, out_ready, "
                     "input logic [7:0] in_data, output logic in_ready, out_valid, "
                     "output logic [7:0] out_data, output logic [1:0] level);")
        prompt = ("Implement a two-entry ready/valid FIFO. Use an active-low asynchronous reset. "
                  "Store accepted in_data unchanged.")
        for text, header, expected in (
                (prompt, interface, True),
                (prompt.replace("asynchronous", "synchronous"), interface, False),
                (prompt.replace("unchanged", "after the required transform"), interface, False),
                (prompt, interface.replace(", output logic [1:0] level", ""), False)):
            with self.subTest(text=text, header=header):
                problem = decompose_problem(text, header)
                selected = self.catalog.retrieve(problem["retrieval_features"], phase="generation")
                self.assertEqual("two_entry_fifo_template" in {rule.metadata.id for rule in selected.rules}, expected)

    def test_parameter_only_does_not_load_addressed_memory(self):
        selected = self.catalog.retrieve(["parameter_edge_cases"], phase="generation")
        self.assertEqual([rule.metadata.id for rule in selected.rules], ["parameter_boundaries"])

    def test_memory_write_first_recipe_requires_the_collision_contract(self):
        for explicit in (False, True):
            features = ["memory_parameter"] + (["write_first_memory"] if explicit else [])
            selected = self.catalog.retrieve(features, phase="generation")
            self.assertEqual("write_first_memory" in {rule.metadata.id for rule in selected.rules}, explicit)

    def test_symbol_pattern_does_not_load_bit_window_or_1011_example(self):
        bundle = self.bundle("Recognize two symbol patterns on accepted events in a symbol stream. "
                             "Input has 3-bit symbols and synchronous reset.")
        loaded = set(bundle.manifest["packing"]["domain_skills"]["loaded_ids"])
        self.assertIn("symbol_sequence_window", loaded)
        self.assertTrue({"bit_sequence_window", "sequence_1011"}.isdisjoint(loaded))

    def test_wait_gap_protocol_does_not_load_single_busy_recipe(self):
        bundle = self.bundle("Implement a retry controller with separate WAIT/GAP phases, "
                             "captured limits and completed responses.")
        loaded = set(bundle.manifest["packing"]["domain_skills"]["loaded_ids"])
        self.assertIn("retry_wait_gap", loaded)
        self.assertNotIn("retry_busy_response", loaded)

    def test_completed_response_recipe_requires_captured_limits_and_no_gap(self):
        for captured in (False, True):
            features = ["retry_controller", "completed_response"] + (["captured_limits"] if captured else [])
            selected = self.catalog.retrieve(features, phase="generation")
            self.assertEqual("retry_busy_response" in {rule.metadata.id for rule in selected.rules}, captured)

    def test_generation_and_repair_project_the_same_canonical_domain_body(self):
        prompt = "Implement a serial transmitter with synchronous reset."
        generation, repair = self.bundle(prompt), self.bundle(prompt, repair=True)
        self.assertEqual(generation.manifest["packing"]["domain_skills"]["sources"],
                         repair.manifest["packing"]["domain_skills"]["sources"])
        selection = self.catalog.retrieve(decompose_problem(prompt, INTERFACE)["retrieval_features"],
                                          phase="generation")
        for rule in selection.rules:
            for bundle in (generation, repair):
                self.assertEqual(bundle.messages[0]["content"].count(rule.skill.model_instructions.strip()), 1)

    def test_budget_drops_whole_dependency_closure_and_preserves_foundation(self):
        prompt = "Implement a one-entry ready/valid elastic buffer on each clock edge."
        problem = decompose_problem(prompt, INTERFACE)
        selection = self.catalog.retrieve(problem["retrieval_features"], phase="generation")
        minimum = self.bundle(prompt, selection=replace(selection, roots=()))
        packed = self.bundle(prompt, selection=selection, limit=minimum.manifest["total_chars"])
        self.assertEqual(packed.messages, minimum.messages)
        audit = packed.manifest["packing"]["domain_skills"]
        self.assertEqual(audit["projected_ids"], ["sequential_base"])
        self.assertEqual({row["id"] for row in audit["omitted"]}, {"elastic_buffer", "ready_valid"})
        self.assertTrue(all(row["reason"] == "context_budget" for row in audit["omitted"]))

    def test_shared_dependency_survives_while_another_consumer_is_retained(self):
        selected = self.catalog.retrieve(["saturating_arithmetic", "signed_arithmetic"], phase="generation")
        _, projected = selected.project(("saturating_arithmetic",))
        self.assertEqual({identifier for identifier, _ in projected},
                         {"arithmetic_signedness", "saturating_arithmetic"})

    def test_dependencies_always_precede_their_consumers(self):
        for metadata in self.catalog.domain_metadata():
            features = [*metadata.any_features[:1], *metadata.all_features]
            selection = self.catalog.retrieve(features, phase="generation")
            identifiers = [rule.metadata.id for rule in selection.rules]
            for rule in selection.rules:
                for dependency in rule.metadata.requires:
                    self.assertLess(identifiers.index(dependency), identifiers.index(rule.metadata.id))

    def test_query_binding_rejects_another_task_or_phase(self):
        selected = self.catalog.retrieve(["serial_transmitter"], phase="generation")
        with self.assertRaisesRegex(ValueError, "problem and phase"):
            self.bundle("Implement a combinational bitwise AND.", selection=selected)
        prompt = "Implement a serial transmitter."
        problem = decompose_problem(prompt, INTERFACE)
        selected = self.catalog.retrieve(problem["retrieval_features"], phase="generation")
        with self.assertRaisesRegex(ValueError, "problem and phase"):
            build_messages(prompt, INTERFACE, "module TopModule; endmodule", "", 30000,
                           conditional_rule_packs=selected, problem_definition=problem, repair_response=True)

    def test_skill_off_does_not_read_any_skill_or_domain_index(self):
        with patch.object(Path, "read_bytes", side_effect=AssertionError("unexpected Skill read")):
            bundle = build_messages("Implement a combinational AND.", "", "", "", 20000)
        self.assertEqual(bundle.conditional_rule_pack_ids, ())
        self.assertNotIn("domain_skills", bundle.manifest["packing"])

    def test_catalog_rejects_unknown_dependencies_cycles_and_duplicate_ids_before_body_reads(self):
        cases = [
            [{"id": "one", "skill": "rtl-one", "any_features": ["one"], "requires": ["missing"]}],
            [{"id": "one", "skill": "rtl-one", "any_features": ["one"], "requires": ["two"]},
             {"id": "two", "skill": "rtl-two", "any_features": ["two"], "requires": ["one"]}],
            [{"id": "one", "skill": "rtl-one", "any_features": ["one"]},
             {"id": "one", "skill": "rtl-two", "any_features": ["two"]}],
        ]
        for rules in cases:
            with self.subTest(rules=rules), tempfile.TemporaryDirectory() as folder:
                root = Path(folder)
                (root / "domain-skills.json").write_text(
                    json.dumps({"schema_version": 1, "rules": rules}), encoding="utf-8")
                with self.assertRaises(ValueError):
                    RuntimeSkillCatalog(root).retrieve(["one"], phase="generation")

    def test_catalog_rejects_path_escape_and_stage_names_as_domain_skills(self):
        for name in ("../outside", "rtl-candidate-generation"):
            with self.subTest(name=name), tempfile.TemporaryDirectory() as folder:
                root = Path(folder)
                (root / "domain-skills.json").write_text(json.dumps({"schema_version": 1, "rules": [
                    {"id": "one", "skill": name, "any_features": ["one"]}]}), encoding="utf-8")
                with self.assertRaises(ValueError):
                    RuntimeSkillCatalog(root).domain_metadata()


if __name__ == "__main__":
    unittest.main()
