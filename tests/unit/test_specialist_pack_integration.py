"""New specialist guidance reuses the existing bounded projection path."""

from dataclasses import replace
import unittest

from agent.context.prompts import build_messages
from agent.context.runtime_skills import RuntimeSkillCatalog
from agent.solver.stages import decompose_problem


INTERFACE = "module Demo(input logic clk, input logic [7:0] data, output logic [7:0] y);"
CASES = {
    "packed_bcd_increment": "Implement a combinational packed BCD incrementer.",
    "serial_transmitter": "Implement a serial transmitter. On each clock edge, present one captured bit per cycle in LSB-first order.",
    "handshake_timeout": "On each clock edge complete when the next elapsed value would equal timeout_limit.",
}


class SpecialistPackIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.catalog = RuntimeSkillCatalog()
        self.generation = self.catalog.load("rtl-candidate-generation")

    def test_each_recipe_is_selected_after_its_generic_guidance(self):
        for identifier, prompt in CASES.items():
            with self.subTest(identifier=identifier):
                problem = decompose_problem(prompt, INTERFACE)
                self.assertIn(identifier, problem["retrieval_features"])
                _, selected = self.catalog.retrieve(problem["retrieval_features"], phase="generation").project()
                self.assertIn(identifier, dict(selected))

    def test_bcd_requires_combinational_decimal_increment_contract(self):
        for prompt in (
            "Implement a clocked BCD incrementer.",
            "Implement a combinational binary incrementer from decimal 00 to 99.",
            "Implement a combinational BCD decoder.",
            "Implement a combinational BCD decoder for decimal 00 through 99.",
            "Implement a combinational BCD display for decimal 00 through 99; do not increment the value.",
            "Implement a combinational circuit without a packed BCD incrementer.",
            "Implement a combinational BCD incrementer with a registered output.",
        ):
            with self.subTest(prompt=prompt):
                problem = decompose_problem(prompt, INTERFACE)
                self.assertNotIn("packed_bcd_increment", problem["retrieval_features"])

    def test_negated_or_unrelated_serial_and_timeout_do_not_select(self):
        for prompt in (
            "Implement a register with no serial transmitter.",
            "A serial transmitter is not required.",
            "Forward timeout_limit to elapsed on each clock edge.",
            "Do not compare the next elapsed value with timeout_limit.",
            "Do not complete when the next elapsed value would equal timeout_limit.",
            "The next elapsed value must be independent of timeout_limit.",
        ):
            with self.subTest(prompt=prompt):
                features = decompose_problem(prompt, INTERFACE)["retrieval_features"]
                self.assertNotIn("serial_transmitter", features)
                self.assertNotIn("handshake_timeout", features)

    def test_range_wording_still_selects_an_explicit_bcd_increment(self):
        problem = decompose_problem(
            "Implement a combinational BCD circuit for decimal 00 through 99. "
            "Increment the enabled input by one.", INTERFACE)
        self.assertIn("packed_bcd_increment", problem["retrieval_features"])

    def test_generation_and_repair_share_exact_recipe_and_keep_original_task(self):
        for identifier, prompt in CASES.items():
            for repair in (False, True):
                with self.subTest(identifier=identifier, repair=repair):
                    stage = self.catalog.load("rtl-candidate-repair") if repair else self.generation
                    problem = decompose_problem(prompt, INTERFACE)
                    bundle = build_messages(
                        prompt, INTERFACE, "module Demo; endmodule" if repair else "", "", 12000,
                        stage_instructions=stage.model_instructions,
                        conditional_rule_packs=self.catalog.retrieve(
                            problem["retrieval_features"], phase="repair" if repair else "generation"),
                        repair_response=repair, problem_definition=problem)
                    system = bundle.messages[0]["content"]
                    recipe = next(rule.skill.model_instructions.strip() for rule in self.catalog.retrieve(
                        problem["retrieval_features"], phase="generation").rules if rule.metadata.id == identifier)
                    self.assertEqual(system.count(recipe), 1)
                    self.assertIn(prompt, bundle.messages[-1]["content"])
                    self.assertEqual(bundle.manifest["packing"]["domain_skills"]["omitted"], [])
                    self.assertIn(identifier, bundle.conditional_rule_pack_ids)
                    self.assertLessEqual(bundle.manifest["total_chars"], 12000)
                    self.assertEqual(system.count("[sequential_base]"), int(identifier != "packed_bcd_increment"))

    def test_skill_off_projects_none_of_the_recipes(self):
        for identifier, prompt in CASES.items():
            bundle = build_messages(prompt, INTERFACE, "", "", 20000,
                                    problem_definition=decompose_problem(prompt, INTERFACE))
            self.assertEqual(bundle.conditional_rule_pack_ids, ())
            self.assertNotIn("[" + identifier + "]", bundle.messages[0]["content"])

    def test_budget_drops_whole_recipe_and_preserves_required_foundation(self):
        prompt = CASES["handshake_timeout"]
        problem = decompose_problem(prompt, INTERFACE)
        selection = self.catalog.retrieve(problem["retrieval_features"], phase="generation")
        foundation = replace(selection, roots=())
        options = dict(stage_instructions=self.generation.model_instructions, problem_definition=problem)
        minimum = build_messages(prompt, INTERFACE, "", "", 20000,
                                 conditional_rule_packs=foundation, **options)
        packed = build_messages(prompt, INTERFACE, "", "", minimum.manifest["total_chars"],
                                conditional_rule_packs=selection, **options)
        self.assertEqual(packed.messages, minimum.messages)
        self.assertEqual(packed.conditional_rule_pack_ids, ())
