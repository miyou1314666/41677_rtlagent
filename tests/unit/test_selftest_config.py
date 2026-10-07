"""Offline contracts for the configured self-test path (T06 S1/S2).

Every check here runs without Vivado and without a paid model: the model is a scripted
Completion and the tools are the real ones. Passing these proves wiring, identity and
provenance only, never that a configuration states the right behaviour.
"""

import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from copy import deepcopy
from unittest.mock import patch

from agent.models.base import Completion, ModelError
from agent.run.events import Events
from agent.run.workspace import Workspace
from agent.tools.testbench.evaluate import config_sha256, evaluate
from agent.tools.testbench.build import build_testbench
from agent.verification.base import ToolResult
from agent.verification.selftest import (TESTBENCH_TOP, TestbenchError, check_testbench_source,
                                        parse_testbench)
from agent.verification.selftest_config import (CONFIG_TOOL_VERSIONS, ConfiguredSelftestError,
                                                generate_configuration,
                                                generate_configured_testbench,
                                                freeze_configured_testbench)

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "tests/fixtures/testbench_config/positive"
PROPERTIES = FIXTURES / "t05_properties"


def load_properties():
    return (json.loads((PROPERTIES / "config.json").read_text(encoding="utf-8")),
            (PROPERTIES / "prompt.txt").read_text(encoding="utf-8"))


class ScriptedModel:
    """Returns one prepared configuration and records every context it was given."""

    name = "scripted-config-model"

    def __init__(self, content, *, model_id="scripted-v1", finish_reason="stop",
                 tokens=(1000, 200, 500, 7)):
        self.content = content
        self.model_id = model_id
        self.finish_reason = finish_reason
        self.tokens = tokens
        self.calls = []

    def complete(self, messages, **kwargs):
        self.calls.append({"messages": messages, **kwargs})
        if isinstance(self.content, Exception):
            raise self.content
        return Completion(self.content, self.model_id, self.finish_reason, *self.tokens)


class TemporaryArchive(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.events = Events(self.root / "trace.jsonl")
        self.addCleanup(self.events.close)
        self.config, self.prompt = load_properties()
        self.top = self.config["interface"]["design_top"]

    def frozen(self, config=None, **overrides):
        arguments = {"prompt": self.prompt, "design_top": self.top, "interface": "",
                     "archive": self.root, "events": self.events}
        arguments.update(overrides)
        payload = deepcopy(config if config is not None else self.config)
        return freeze_configured_testbench(payload, **arguments)

    def event_records(self):
        return [json.loads(line) for line in
                (self.root / "trace.jsonl").read_text(encoding="utf-8").splitlines()]


class ToolShortCircuitTests(TemporaryArchive):
    """A rejected stage must stop the sequence before the next tool runs."""

    def test_structure_rejection_skips_later_tools(self):
        sentinel = AssertionError("a later tool ran after validation failed")
        with patch("agent.verification.selftest_config.evaluate", side_effect=sentinel):
            with patch("agent.verification.selftest_config.build_testbench",
                       side_effect=sentinel):
                with self.assertRaises(ConfiguredSelftestError) as caught:
                    freeze_configured_testbench({"schema_version": 2}, prompt=self.prompt,
                                                design_top=self.top, interface="",
                                                archive=self.root, events=self.events)
        self.assertEqual(caught.exception.stage, "validate")
        self.assertTrue(caught.exception.findings, "typed findings were not retained")

    def test_semantic_rejection_is_archived_and_never_a_passed_artifact(self):
        broken = deepcopy(self.config)
        broken["checks"][0]["kind"] = "output_equals"
        broken["checks"][0]["expect"] = {"kind": "net", "ref": "no_such_net"}
        with self.assertRaises(ConfiguredSelftestError) as caught:
            self.frozen(broken)
        self.assertEqual(caught.exception.stage, "validate")
        self.assertFalse((self.root / "selftest/tb_fodex.sv").exists())
        self.assertFalse((self.root / "selftest/manifest.json").exists())
        retained = json.loads((self.root / "selftest/validation.json").read_text(encoding="utf-8"))
        self.assertEqual(retained["status"], "unknown")
        self.assertTrue(retained["evidence"]["findings"])

    def test_evaluation_failure_skips_build(self):
        sentinel = AssertionError("build ran after evaluation failed")
        with patch("agent.verification.selftest_config.evaluate",
                   return_value=ToolResult("unknown", "unsupported component")):
            with patch("agent.verification.selftest_config.build_testbench", side_effect=sentinel):
                with self.assertRaises(ConfiguredSelftestError) as caught:
                    self.frozen()
        self.assertEqual(caught.exception.stage, "evaluate")
        self.assertFalse((self.root / "selftest/build.json").exists())

    def test_build_failure_freezes_nothing(self):
        with patch("agent.verification.selftest_config.build_testbench",
                   return_value=ToolResult("unknown", "Testbench construction stopped: budget")):
            with self.assertRaises(ConfiguredSelftestError) as caught:
                self.frozen()
        self.assertEqual(caught.exception.stage, "build")
        self.assertFalse((self.root / "selftest/tb_fodex.sv").exists())
        frozen = [item for item in self.event_records() if item["event"] == "frozen"]
        self.assertEqual(frozen, [], "a failed sequence must not emit a frozen event")

    def test_failure_never_becomes_a_dut_rejection(self):
        """Configuration defects raise a stop; they are not a ToolResult('failed') for the DUT."""
        with patch("agent.verification.selftest_config.evaluate",
                   return_value=ToolResult("unknown", "tool says no")):
            with self.assertRaises(ConfiguredSelftestError) as caught:
                self.frozen()
        self.assertEqual(caught.exception.stage, "evaluate")
        self.assertNotEqual(getattr(caught.exception, "status", None), "failed")


class ConfigurationIdentityTests(TemporaryArchive):
    """Semantic and byte identities are distinct and both are protected."""

    def test_semantic_hash_differs_from_written_file_hash(self):
        artifact = self.frozen()
        self.assertEqual(artifact.config_sha256, config_sha256(self.config))
        written = hashlib.sha256(artifact.config_path.read_bytes()).hexdigest()
        self.assertEqual(artifact.config_file_sha256, written)
        self.assertNotEqual(artifact.config_sha256, artifact.config_file_sha256,
                            "indentation-only differences must not collapse the two hashes")

    def test_reordered_whitespace_keeps_semantic_identity(self):
        first = self.frozen()
        reflowed = json.loads(json.dumps(self.config, sort_keys=True, indent=7))
        second = self.frozen(reflowed)
        self.assertEqual(first.config_sha256, second.config_sha256)
        self.assertNotEqual(first.config_file_sha256, second.config_file_sha256,
                            "a reflowed file must not silently reuse the old byte identity")

    def test_configuration_edit_is_refused_without_refreezing(self):
        artifact = self.frozen()
        before = {path.name: path.read_bytes() for path in (self.root / "selftest").iterdir()
                  if path.is_file()}
        artifact.config_path.write_bytes(artifact.config_path.read_bytes() + b"{\"x\":1}\n")
        with self.assertRaises(TestbenchError):
            artifact.check_integrity()
        after = {path.name: path.read_bytes() for path in (self.root / "selftest").iterdir()
                 if path.is_file()}
        self.assertEqual(set(before) - {"config.json"}, set(after) - {"config.json"})
        for name in set(before) - {"config.json"}:
            self.assertEqual(before[name], after[name], f"{name} changed after a refused re-freeze")

    def test_testbench_edit_is_refused(self):
        artifact = self.frozen()
        artifact.path.write_text(artifact.path.read_text(encoding="utf-8") + "// appended\n",
                                 encoding="utf-8")
        with self.assertRaises(TestbenchError):
            artifact.check_integrity()

    def test_generated_source_hash_matches_the_build_evidence(self):
        artifact = self.frozen()
        manifest = json.loads((self.root / "selftest/manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["sha256"], artifact.sha256)
        self.assertEqual(manifest["config_sha256"], artifact.config_sha256)
        self.assertEqual(manifest["tool_versions"], CONFIG_TOOL_VERSIONS)


class SharedSafetyCheckTests(TemporaryArchive):
    """Revision B: one source-safety rule set for both freezing paths."""

    def existing_cases(self):
        cases = []
        for path in sorted(FIXTURES.glob("ex*.json")):
            cases.append((path, FIXTURES / "prompts" / f"{path.stem.split('_')[0]}_prompt.txt"))
        for path in sorted((FIXTURES / "closeout").glob("*.json")):
            cases.append((path, FIXTURES / "closeout/prompts" / f"{path.stem}_prompt.txt"))
        return cases

    def test_every_existing_configuration_passes_the_shared_check(self):
        seen = 0
        for config_path, prompt_path in self.existing_cases():
            if not prompt_path.exists():
                continue
            config = json.loads(config_path.read_text(encoding="utf-8"))
            evaluation = evaluate(config)
            if evaluation.status != "passed":
                continue
            build = build_testbench(config, evaluation, tb_top=TESTBENCH_TOP)
            self.assertEqual(build.status, "passed", config_path.name)
            check_testbench_source(build.evidence["source"],
                                   design_top=config["interface"]["design_top"])
            seen += 1
        self.assertGreaterEqual(seen, 12, "expected the six plus six closeout configurations")

    def test_only_isunknown_monitor_is_accepted(self):
        source = """`timescale 1ns/1ps
module tb_fodex;
  logic a; wire y;
  TopModule dut (.a(a), .y(y));
  initial begin
    a = 1'b0; #1;
    if ($isunknown(y)) $fatal(1, "x on y");
    $display("FODEX_TB_PASS");
    $finish;
  end
  initial begin #100; $fatal(1, "watchdog"); end
endmodule
"""
        self.assertTrue(check_testbench_source(source, design_top="TopModule"))

    def test_no_x_z_guard_is_still_rejected(self):
        source = """`timescale 1ns/1ps
module tb_fodex;
  logic a; wire y;
  TopModule dut (.a(a), .y(y));
  initial begin
    a = 1'b0; #1;
    if (y != 1'b0) $fatal(1, "mismatch");
    $display("FODEX_TB_PASS");
    $finish;
  end
  initial begin #100; $fatal(1, "watchdog"); end
endmodule
"""
        with self.assertRaisesRegex(TestbenchError, "X/Z-aware"):
            check_testbench_source(source, design_top="TopModule")

    def test_rejected_constructs_survive_the_extraction(self):
        base = """`timescale 1ns/1ps
module tb_fodex;
  logic a; wire y;
  TopModule dut (.a(a), .y(y));
  initial begin
    if ($isunknown(y)) $fatal(1, "x");
    $display("FODEX_TB_PASS");
    $finish;
  end
  initial begin #100; $fatal(1, "watchdog"); end
endmodule
"""
        for label, mutation in (
                ("second module", base.replace("endmodule", "endmodule\nmodule extra; endmodule")),
                ("missing DUT instance", base.replace("TopModule dut (.a(a), .y(y));", "")),
                ("external file access", base.replace("$finish", "$fopen(\"f\")")),
                ("no watchdog", base.replace("initial begin #100; $fatal(1, \"watchdog\"); end", "")),
                ("no pass marker", base.replace('"FODEX_TB_PASS"', '"DONE"')),
        ):
            with self.subTest(label):
                with self.assertRaises(TestbenchError):
                    check_testbench_source(mutation, design_top="TopModule")

    def test_model_checklist_bounds_are_unchanged_by_the_extraction(self):
        source = """`timescale 1ns/1ps
module tb_fodex;
  TopModule dut (.a(a), .y(y));
  initial begin
    if ($isunknown(y)) $fatal(1, "x");
    #1; $display("FODEX_TB_PASS"); $finish;
  end
  initial begin #100; $fatal(1, "watchdog"); end
endmodule
"""
        oversized = {"requirements": [{"id": f"R{n}", "requirement": "x", "checks": ["c"]}
                                      for n in range(101)], "testbench": source}
        with self.assertRaises(TestbenchError):
            parse_testbench(json.dumps(oversized), design_top="TopModule")

    def test_configuration_path_never_runs_the_model_json_bound(self):
        """A 256-check configuration cannot be silently shrunk by the old 100-item parser."""
        with patch("agent.verification.selftest.parse_testbench",
                   side_effect=AssertionError("model JSON checklist applied to the config path")):
            artifact = self.frozen()
        labels = {label for item in artifact.requirements for label in item["checks"]}
        expected = {f"{check['id']}:{check['kind']}" for check in self.config["checks"]}
        self.assertTrue(expected <= labels, "configured check IDs are missing from the checklist")
        self.assertGreaterEqual(len(artifact.requirements), len(self.config["requirements"]))


class StructuralRequirementLabelsTests(TemporaryArchive):
    def test_structural_requirement_is_not_claimed_as_a_dynamic_assertion(self):
        artifact = self.frozen()
        structural = [item for item in artifact.requirements
                      if item["evidence_kind"] != "runtime_check"]
        self.assertTrue(structural)
        for item in structural:
            self.assertTrue(all("no_dynamic_assertion" in label for label in item["checks"]),
                            item["checks"])

    def test_runtime_requirement_labels_come_from_configured_check_ids(self):
        artifact = self.frozen()
        labels = {label for item in artifact.requirements for label in item["checks"]}
        expected = {f"{check['id']}:{check['kind']}" for check in self.config["checks"]}
        self.assertTrue(expected <= labels)


class ModelContextIsolationTests(TemporaryArchive):
    """S2: the model supplies a configuration and sees neither a candidate nor internal data."""

    def generation(self, config=None, **overrides):
        payload = json.dumps(config if config is not None else self.config)
        model = ScriptedModel(payload)
        arguments = {"prompt": self.prompt, "interface": "", "design_top": self.top,
                     "archive": self.root, "events": self.events, "timeout": 5.0,
                     "max_tokens": 8192, "context_chars": 60_000, "context_tokens": 60_000}
        arguments.update(overrides)
        return model, generate_configuration(model, **arguments)

    def test_exactly_one_call_returns_a_configuration_not_systemverilog(self):
        model, config = self.generation()
        self.assertEqual(len(model.calls), 1)
        self.assertIn("checks", config)
        self.assertNotIn("testbench", config)

    def test_context_holds_specification_schema_and_interface_only(self):
        candidate = "module TopModule; assign leaked = 1; endmodule  # CANDINATE_RTL_MARKER"
        model, _ = self.generation()
        transmitted = json.dumps(model.calls[0]["messages"])
        self.assertNotIn("CANDINATE_RTL_MARKER", transmitted)
        self.assertNotIn("FODEX_TB_PASS", transmitted, "a frozen testbench body leaked inward")
        for forbidden in ("tests/fixtures", "fodex-task-artifacts", "/home/yl",
                          "ref.sv", "error-memory", "incident", "T05-REPORT"):
            self.assertNotIn(forbidden, transmitted, f"{forbidden} leaked into the model context")
        self.assertNotIn(candidate, transmitted)
        self.assertIn(self.prompt.strip()[:40], transmitted, "the specification must be supplied")

    def test_empty_interface_is_a_legal_context(self):
        model, config = self.generation()
        self.assertIn("Explicit interface:", model.calls[0]["messages"][1]["content"])
        self.assertEqual(config["interface"]["design_top"], self.top)

    def test_host_records_prompt_hash_model_identity_and_usage(self):
        _, config = self.generation()
        provenance = config["provenance"]
        self.assertEqual(provenance["prompt_text_sha256"],
                         hashlib.sha256(self.prompt.encode("utf-8")).hexdigest())
        self.assertEqual(provenance["generated_by"]["model_id"], "scripted-v1")
        self.assertTrue(provenance["generated_by"]["actually_invoked"])
        self.assertEqual(provenance["generated_by"]["params"]["tokens_in"], 1000)
        self.assertEqual(provenance["builder"]["library_version"], "components-v1")

    def test_prompt_schema_accepts_only_model_owned_metadata_and_host_completes_it(self):
        import jsonschema
        payload = deepcopy(self.config)
        for name in ("prompt_text_sha256", "generated_by", "builder"):
            del payload["provenance"][name]
        model, completed = self.generation(payload)
        user_context = model.calls[0]["messages"][1]["content"]
        schema, _ = json.JSONDecoder().raw_decode(
            user_context.removeprefix("Configuration schema:\n"))
        jsonschema.Draft7Validator(schema).validate(payload)
        artifact = freeze_configured_testbench(completed, prompt=self.prompt,
                                              design_top=self.top, interface="",
                                              archive=self.root, events=self.events)
        self.assertEqual(artifact.origin, "model")
        self.assertTrue(artifact.config_file_sha256)

    def test_prompt_projection_keeps_all_model_owned_validation_constraints(self):
        from agent.tools.testbench.validate import SCHEMA_PATH
        original = json.loads(SCHEMA_PATH.read_text())
        model, _ = self.generation()
        user_context = model.calls[0]["messages"][1]["content"]
        projected, _ = json.JSONDecoder().raw_decode(
            user_context.removeprefix("Configuration schema:\n"))
        projected_provenance = deepcopy(projected["definitions"]["provenance"])
        model_provenance = deepcopy(original["definitions"]["provenance"])
        for name in ("prompt_text_sha256", "generated_by", "builder"):
            del model_provenance["properties"][name]
            model_provenance["required"].remove(name)
        projected["definitions"]["provenance"] = original["definitions"]["provenance"]
        self.assertEqual(projected, original)
        self.assertEqual(projected_provenance, model_provenance)

    def test_partial_and_ambiguous_interface_confidence_are_not_upgraded(self):
        for confidence in ("partial", "ambiguous"):
            with self.subTest(confidence):
                payload = deepcopy(self.config)
                payload["provenance"]["interface_confidence"] = confidence
                _, config = self.generation(payload)
                self.assertEqual(config["provenance"]["interface_confidence"], confidence)

    def test_synthetic_prompt_with_model_configuration_is_legal(self):
        """Revision A: a hand-authored prompt may still be configured by a model."""
        payload = deepcopy(self.config)
        payload["provenance"]["synthetic"] = True
        _, config = self.generation(payload)
        self.assertTrue(config["provenance"]["synthetic"])
        self.assertTrue(config["provenance"]["generated_by"]["actually_invoked"])
        artifact = freeze_configured_testbench(config, prompt=self.prompt,
                                              design_top=self.top, interface="",
                                              archive=self.root, events=self.events)
        self.assertEqual(artifact.origin, "model")
        self.assertEqual(artifact.method, "configured")

    def test_synthetic_still_rejects_a_dataset_problem_id(self):
        """The retained negative control: synthetic must not impersonate a Prob task."""
        payload = deepcopy(self.config)
        payload["provenance"]["synthetic"] = True
        payload["provenance"]["problem_id"] = "Prob076_counter"
        _, config = self.generation(payload)
        with self.assertRaises(ConfiguredSelftestError) as caught:
            freeze_configured_testbench(config, prompt=self.prompt, design_top=self.top,
                                        interface="", archive=self.root, events=self.events)
        codes = {item.get("error_code") for item in caught.exception.findings}
        self.assertIn("provenance_synthetic_inconsistent", codes)

    def test_hand_authored_configuration_keeps_a_human_origin(self):
        artifact = self.frozen()
        self.assertEqual(artifact.origin, "human", "an uninvoked model cannot be credited")


class GenerationFailureTests(TemporaryArchive):
    """Truncated, non-stop, malformed or transport failures stop before freezing."""

    def attempt(self, content, **overrides):
        model = ScriptedModel(content, **overrides)
        arguments = {"prompt": self.prompt, "interface": "", "design_top": self.top,
                     "archive": self.root, "events": self.events, "timeout": 5.0,
                     "max_tokens": 8192, "context_chars": 60_000, "context_tokens": 60_000}
        return generate_configuration(model, **arguments)

    def test_non_stop_finish_keeps_the_raw_response_and_stops(self):
        with self.assertRaisesRegex(TestbenchError, "incomplete"):
            self.attempt(json.dumps(self.config)[:500], finish_reason="length")
        retained = json.loads((self.root / "selftest/config-generation.json").read_text())
        self.assertEqual(retained["finish_reason"], "length")
        self.assertFalse((self.root / "selftest/config.json").exists())

    def test_invalid_json_is_rejected(self):
        with self.assertRaises(TestbenchError):
            self.attempt("not json at all")

    def test_json_array_is_rejected(self):
        with self.assertRaises(TestbenchError):
            self.attempt("[]")

    def test_model_error_is_recorded_and_reraised(self):
        with self.assertRaises(ModelError):
            self.attempt(ModelError("transport failed"))
        failures = [item for item in self.event_records()
                    if item["tool"] == "llm" and item.get("rc") == 1]
        self.assertEqual(len(failures), 1)
        self.assertEqual(failures[0]["purpose"], "selftest_config")

    def test_context_over_budget_is_rejected_before_any_call(self):
        model = ScriptedModel(json.dumps(self.config))
        with self.assertRaises(TestbenchError):
            generate_configuration(model, prompt=self.prompt, interface="",
                                   design_top=self.top, archive=self.root, events=self.events,
                                   timeout=5.0, max_tokens=8192, context_chars=1000,
                                   context_tokens=1000)
        self.assertEqual(model.calls, [], "an over-budget context must not consume a call")
        rejected = [item for item in self.event_records() if item["event"] == "rejected"]
        self.assertEqual(len(rejected), 1)


class PortCheckTests(TemporaryArchive):
    AGREED_INTERFACE = ("module TopModule(\n  input clk,\n  input rst_n,\n  input en,\n"
                        "  input [2:0] d,\n  input req,\n  output [2:0] q,\n  output ack,\n"
                        "  output pulse\n);\nendmodule\n")

    def test_explicit_interface_uses_the_existing_port_tool(self):
        self.frozen(interface=self.AGREED_INTERFACE)
        manifest = json.loads((self.root / "selftest/manifest.json").read_text())
        self.assertEqual(manifest["port_check"]["source"], "interface")
        self.assertEqual(manifest["port_check"]["status"], "passed")

    def test_contradicting_interface_stops_before_evaluation(self):
        narrowed = ("module TopModule(\n  input clk,\n  input rst_n,\n  input en,\n"
                    "  input [2:0] d,\n  input req,\n  output [2:0] q\n);\nendmodule\n")
        with self.assertRaises(ConfiguredSelftestError) as caught:
            self.frozen(interface=narrowed)
        self.assertEqual(caught.exception.stage, "interface")
        self.assertFalse((self.root / "selftest/tb_fodex.sv").exists())

    def test_missing_interface_stays_advisory_and_does_not_claim_completeness(self):
        self.frozen(interface="")
        manifest = json.loads((self.root / "selftest/manifest.json").read_text())
        self.assertEqual(manifest["port_check"]["source"], "prompt_advisory")
        self.assertEqual(manifest["coverage"], "configured_requirements_unreviewed")
        self.assertEqual(manifest["functional_correctness"], "not_verified")

    def test_configuration_top_must_match_the_host_top(self):
        with self.assertRaises(ConfiguredSelftestError) as caught:
            self.frozen(design_top="OtherTop")
        self.assertEqual(caught.exception.stage, "design_top")

    def test_wrong_tb_top_is_refused(self):
        with self.assertRaises(TestbenchError):
            self.frozen(tb_top="tb_something_else")


if __name__ == "__main__":
    unittest.main()


class ConfigurationGuidanceTests(TemporaryArchive):
    """F2: the guidance must teach the usage that actually failed in live Groq rounds."""

    def transmitted(self):
        payload = json.dumps(self.config)
        model = ScriptedModel(payload)
        generate_configuration(model, prompt=self.prompt, interface="", design_top=self.top,
                               archive=self.root, events=self.events, timeout=5.0,
                               max_tokens=8192, context_chars=200_000,
                               context_tokens=1_000_000)
        messages = model.calls[0]["messages"]
        # Policy assertions must not depend on where the text happens to wrap; the schema
        # section is parsed verbatim instead.
        return (" ".join(messages[0]["content"].split()), messages[1]["content"])

    def test_guidance_is_the_system_policy_and_names_the_missing_block(self):
        system, user = self.transmitted()
        self.assertIn("clocking", system)
        self.assertIn("a sequential design must supply clocking", system)
        # The rejected live response named an edge/period/reset trio, so those must be taught.
        for element in ("active edge", "period", "polarity", "drive and compare phases"):
            self.assertIn(element, system)
        self.assertIn("combinational design must not declare clocking", system)
        self.assertIn("Configuration schema:", user)

    def test_guidance_steers_stimulus_away_from_per_value_constants(self):
        system, _ = self.transmitted()
        for pattern in ("const", "sequence", "counter", "toggle", "hold", "random", "net"):
            self.assertIn(pattern, system)
        self.assertIn("Never create one constant per cycle or per value", system)
        self.assertIn("prefer a few long schedule entries", system)

    def test_guidance_requires_one_complete_json_object_within_the_output_budget(self):
        system, _ = self.transmitted()
        self.assertIn("one complete JSON object that fits the output budget", system)
        self.assertIn("output budget", system)


    def test_guidance_does_not_restate_the_whole_schema_or_the_rule_catalog(self):
        system, _ = self.transmitted()
        self.assertLess(len(system), 4_000, "the policy reply has grown into a second schema")
        self.assertNotIn("R-VAL-", system)
        self.assertIn("come only from the schema you are given", system)

    def test_projected_context_keeps_every_model_owned_constraint(self):
        """Projection may only drop the three host-filled reply fields."""
        _, user = self.transmitted()
        schema = json.loads(user.split("Configuration schema:\n", 1)[1]
                            .split("\nRequired DUT top:", 1)[0])
        provenance = schema["definitions"]["provenance"]
        for host_field in ("prompt_text_sha256", "generated_by", "builder"):
            self.assertNotIn(host_field, provenance["properties"])
            self.assertNotIn(host_field, provenance["required"])
        for model_field in ("interface_origin", "interface_confidence",
                            "evaluation_side_material_accessed", "synthetic",
                            "problem_id", "set_id", "dataset_delivery"):
            self.assertIn(model_field, provenance["properties"])
        self.assertIn("evaluation_side_material_accessed", provenance["required"])
        self.assertEqual(provenance["properties"]["evaluation_side_material_accessed"],
                         {"const": False})
        # The sequential/clocking conditionality that rejected the live reply stays intact.
        self.assertTrue(any("clocking" in json.dumps(branch) for branch in schema["allOf"]))
        for section in ("requirements", "interface", "components", "stimulus", "checks",
                        "budgets", "nets", "constants"):
            self.assertIn(section, schema["properties"])

    def test_projection_leaves_the_untouched_authority_schema_alone(self):
        """The reply view is a copy; the frozen schema still demands the host fields."""
        from agent.tools.testbench.validate import SCHEMA_PATH, validate_config
        original = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
        provenance = original["definitions"]["provenance"]
        for host_field in ("prompt_text_sha256", "generated_by", "builder"):
            self.assertIn(host_field, provenance["properties"],
                          "the frozen schema itself must not be edited for the reply view")
            self.assertIn(host_field, provenance["required"])
        # Full validation of a host-completed configuration is the public proof that the
        # authority did not shrink.
        completed = json.loads(json.dumps(self.config))
        self.assertEqual(validate_config(completed, self.prompt).status, "passed")
