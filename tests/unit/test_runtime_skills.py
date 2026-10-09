"""Competition runtime Skill loading and structured handoff contracts."""

import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from agent.context.experience import DEFAULT_CATALOGS, ExperienceCatalogError, catalog_snapshot
from agent.context.guidance import model_guidance_chars
from agent.context.prompts import build_messages
from agent.context.runtime_skills import (MODEL_EXECUTION_SKILL_IDS, RUNTIME_SKILL_IDS,
                                          RuntimeSkillCatalog)
from agent.solver.stages import (decompose_problem, design_guidance, error_guidance,
                                 extract_experience, static_observation,
                                 verification_observation)
from agent.verification.base import ToolResult


ROOT = Path(__file__).resolve().parents[2]


def _evidence():
    return {"source_hashes": ["sha256:" + "a" * 64],
            "evidence_refs": ["runs/example/result.json"]}


def _promotion():
    return {"reviewer": "reviewer-1", "policy_version": "policy-v1",
            "evaluation_ref": "evaluation/held-out.json"}


def _promoted_design(identifier="design"):
    return {"id": identifier, "kind": "design_pattern", "trust_state": "promoted",
            "features": ["combinational"], "preconditions": ["combinational"],
            "applicability": ["Combinational output follows current inputs"],
            "design_decision": "Use direct combinational logic.",
            "rationale": "The output has no required state or latency.",
            "invariants": ["Preserve the specified public interface and truth table."],
            "alternatives": [], "tradeoffs": [], "avoid_when": ["state is required"],
            "limitations": [], "verification_scope": ["behavioral simulation"],
            "evidence": _evidence(), "promotion": _promotion()}


def _promoted_error(identifier="error"):
    return {"id": identifier, "kind": "error_lesson", "trust_state": "promoted",
            "applicability": ["Candidate RTL compile failure"],
            "diagnostic_codes": ["[VRFC 10-4982]"], "stable_phrases": ["syntax error"],
            "match_conditions": {
                "stages": ["compile"], "tools": ["vivado"],
                "tool_versions": ["2026.1"], "languages": ["systemverilog"],
                "rtl_constructs": ["declaration_or_syntax"]},
            "cause": "A candidate declaration is syntactically incomplete.",
            "actions": ["Correct the first causal declaration and rerun the frozen plan."],
            "counterindications": ["The source role is a testbench."],
            "limitations": [], "verification_scope": ["compile", "elaborate"],
            "evidence": _evidence(), "promotion": _promotion()}


class RuntimeSkillCatalogTests(unittest.TestCase):
    def test_fixed_runtime_allowlist_loads_without_host_paths(self):
        catalog = RuntimeSkillCatalog()
        identities = [catalog.load(name).identity() for name in RUNTIME_SKILL_IDS]
        self.assertEqual([item["name"] for item in identities], list(RUNTIME_SKILL_IDS))
        self.assertTrue(all(item["path"] == f"skill/{item['name']}/SKILL.md"
                            for item in identities))
        with self.assertRaisesRegex(ValueError, "Unknown competition runtime Skill"):
            catalog.load("rtl-development-workflow")

    def test_model_execution_skills_project_only_explicit_instructions(self):
        catalog = RuntimeSkillCatalog()
        expected_markers = {
            "rtl-candidate-generation": (
                "Choose the simplest complete structure",
                "Preserve every required behavior",
                "Do not add or alter a testbench",
                "Return only one complete `verilog` code fence",
            ),
            "rtl-candidate-repair": (
                "smallest evidence-supported correction",
                "Preserve unrelated logic and every required behavior",
                "Do not change constraints or frozen test expectations",
                "prefer one `diff` fence with exact headers",
                "return only one complete",
            ),
        }
        for name in MODEL_EXECUTION_SKILL_IDS:
            with self.subTest(name=name):
                skill = catalog.load(name)
                full_bytes = skill.path.read_bytes()
                self.assertEqual(skill.sha256, hashlib.sha256(full_bytes).hexdigest())
                for marker in expected_markers[name]:
                    self.assertIn(marker, skill.model_instructions)
                self.assertNotIn("## Model Instructions", skill.model_instructions)
                self.assertNotIn("## Maintainer Reference", skill.model_instructions)
                self.assertNotIn("The loader hashes this complete", skill.model_instructions)
                self.assertLess(len(skill.model_instructions), len(full_bytes.decode("utf-8")))
        self.assertEqual(catalog.load("rtl-solving-workflow").model_instructions, "")

    def test_model_execution_skill_requires_one_ordered_nonempty_projection(self):
        front = ("---\nname: rtl-candidate-generation\n---\n"
                 "# Test\nAudience: the competition RTL agent\n")
        cases = {
            "missing": front + "No model section.\n",
            "duplicate": (front + "## Model Instructions\nFirst\n"
                          "## Model Instructions\nSecond\n"
                          "## Maintainer Reference\nNotes\n"),
            "reversed": (front + "## Maintainer Reference\nNotes\n"
                         "## Model Instructions\nExecute\n"),
            "intervening": (front + "## Model Instructions\nExecute\n"
                            "## Extra Notes\nShould not reach the model.\n"
                            "## Maintainer Reference\nNotes\n"),
            "empty": (front + "## Model Instructions\n\n"
                      "## Maintainer Reference\nNotes\n"),
        }
        for label, content in cases.items():
            with self.subTest(label=label), tempfile.TemporaryDirectory() as directory:
                path = Path(directory) / "rtl-candidate-generation" / "SKILL.md"
                path.parent.mkdir()
                path.write_text(content, encoding="utf-8")
                with self.assertRaises(ValueError):
                    RuntimeSkillCatalog(Path(directory)).load("rtl-candidate-generation")

    def test_mod10_fixed_sample_uses_projected_skill_context(self):
        prompt = (ROOT / "examples/mod10_pulse/task.md").read_text(encoding="utf-8")
        source = (ROOT / "examples/mod10_pulse/mod10_pulse.v").read_text(encoding="utf-8")
        interface = source.split(");", 1)[0] + ");"
        problem = decompose_problem(prompt, interface)
        self.assertEqual(problem["status"], "ready")
        catalog = RuntimeSkillCatalog()
        measured = {}
        for name in sorted(MODEL_EXECUTION_SKILL_IDS):
            skill = catalog.load(name)
            repairing = name == "rtl-candidate-repair"
            repair_feedback = (
                "ERROR: [VRFC 10-4982] syntax error near terminal count comparison."
                if repairing else "")
            repair_observation = ({
                "attempt_id": "attempt_001",
                "candidate_hash": "sha256:" + "a" * 64,
                "plan_id": "sha256:fixed-plan",
                "producer": {"tool": "vivado", "version": "2026.1",
                             "language": "systemverilog"},
                "cause": {"owner": "candidate", "actionable": True,
                          "retryable": True},
                "stages": [{"name": "compile", "outcome": "failed",
                            "diagnostic_codes": ["[VRFC 10-4982]"],
                            "duration": 0.25,
                            "evidence_refs": ["compile.console.log"]}],
                "diagnostic": {
                    "summary": repair_feedback,
                    "source_ref": "attempt_001", "location": {
                        "file": "candidate.sv", "line": 12, "column": 7},
                    "expected": "a complete comparison",
                    "actual": "an incomplete expression",
                    "requirement_ids": ["R2"],
                },
                "scope": {"established": [], "not_established": ["compile"]},
                "artifact_manifest_ref": "runs/fixed/result.json",
            } if repairing else None)
            bundle = build_messages(
                prompt, interface, source if repairing else "",
                repair_feedback,
                100_000, stage_instructions=skill.model_instructions,
                stage_policy_complete=True,
                repair_response=repairing,
                problem_definition=problem,
                observation=repair_observation,
            )
            measured[name] = {
                "full_skill_chars": len(skill.path.read_text(encoding="utf-8")),
                "full_skill_sha256": "sha256:" + skill.sha256,
                "model_instructions_chars": len(skill.model_instructions),
                "context_total_chars": bundle.manifest["total_chars"],
                "context_sections": {
                    section["name"]: section["chars"]
                    for section in bundle.manifest["sections"]
                },
            }
            if repairing:
                projected_chars = measured[name]["context_sections"][
                    "candidate_observation"]
                legacy_observation_chars = len(
                    "\nCurrent candidate observation (data):\n" + json.dumps(
                        repair_observation, ensure_ascii=False,
                        separators=(",", ":")))
                legacy_feedback_chars = len(
                    "\nObserved feedback (data):\n" + repair_feedback[:2000])
                legacy_total = (bundle.manifest["total_chars"] - projected_chars
                                + legacy_observation_chars + legacy_feedback_chars)
                measured[name]["pre_observation_projection_context_chars"] = legacy_total
                measured[name]["observation_projection_saved_chars"] = (
                    legacy_total - bundle.manifest["total_chars"])
            self.assertLessEqual(bundle.manifest["total_chars"], 8_000)
        expected = json.loads((ROOT / "tests/fixtures/model_skill_projection.json").read_text())
        self.assertEqual(measured, expected["skills"])

    def test_wrong_audience_cannot_enter_runtime_context(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = root / "rtl-solving-workflow" / "SKILL.md"
            path.parent.mkdir()
            path.write_text("---\nname: rtl-solving-workflow\n---\nAudience: coding agent\n")
            with self.assertRaisesRegex(ValueError, "wrong audience"):
                RuntimeSkillCatalog(root).load("rtl-solving-workflow")


class StructuredStageTests(unittest.TestCase):
    def test_rtl_identifiers_do_not_override_candidate_failure(self):
        for name in ("timeout", "cancel", "license", "cancelled_request"):
            with self.subTest(name=name):
                result = ToolResult("failed", f"ERROR: [VRFC 10-2989] '{name}' is not declared", True)
                observation = verification_observation("attempt_001", "a" * 64, result)
                self.assertEqual(observation["cause"]["owner"], "candidate")
                self.assertTrue(observation["cause"]["actionable"])

    def test_license_notice_does_not_override_rtl_diagnostic(self):
        result = ToolResult("failed", "INFO: A valid Vivado license has been detected.\n"
                            "ERROR: [VRFC 10-4982] syntax error", True)
        observation = verification_observation("attempt_001", "a" * 64, result)
        self.assertEqual(observation["cause"]["owner"], "candidate")
        self.assertTrue(observation["cause"]["retryable"])

    def test_process_timeout_is_recognized_without_timeout_text(self):
        result = ToolResult("unavailable", "compile failed without diagnostic output",
                            evidence={"report": {"stages": [
                                {"name": "compile", "success": False, "timed_out": True}]}})
        observation = verification_observation("attempt_001", "a" * 64, result)
        self.assertEqual(observation["cause"]["owner"], "cancellation")
        self.assertFalse(observation["cause"]["retryable"])

    def test_cleanup_failure_does_not_trigger_rtl_repair(self):
        result = ToolResult("unavailable", "compile failed", evidence={"report": {"stages": [
            {"name": "compile", "success": False, "cleanup_error": "child exit not confirmed"}]}})
        observation = verification_observation("attempt_001", "a" * 64, result)
        self.assertEqual(observation["cause"]["owner"], "environment")
        self.assertFalse(observation["cause"]["actionable"])

    def test_deadline_diagnostic_and_report_error_stop_repair(self):
        cases = [ToolResult("failed", "wall clock timeout", True),
                 ToolResult("unavailable", "Verification deadline exhausted"),
                 ToolResult("unavailable", "last stage log", evidence={"report": {
                     "error": "Total verification wall clock timeout"}})]
        for result in cases:
            with self.subTest(summary=result.summary):
                observation = verification_observation("attempt_001", "a" * 64, result)
                self.assertEqual(observation["cause"]["owner"], "cancellation")
                self.assertFalse(observation["cause"]["actionable"])

    def test_environment_and_testbench_failures_remain_nonrepairable(self):
        cases = [(ToolResult("unavailable", "License checkout failed"), "license"),
                 (ToolResult("unavailable", "No complete native Vivado installation"), "environment"),
                 (ToolResult("unknown", "Frozen testbench needs review; RTL repair stopped. "
                             "ERROR: [VRFC 10-4982] syntax error"), "testbench")]
        for result, owner in cases:
            with self.subTest(owner=owner):
                observation = verification_observation("attempt_001", "a" * 64, result)
                self.assertEqual(observation["cause"]["owner"], owner)
                self.assertFalse(observation["cause"]["actionable"])

    def test_static_failure_summary_reaches_error_retrieval(self):
        observation = {"attempt_id": "attempt_001",
                       "cause": {"owner": "candidate", "actionable": True},
                       "producer": {"tool": "fodex-static", "version": "1",
                                    "language": "systemverilog"},
                       "rtl_constructs": ["module_interface"],
                       "gates": [{"status": "passed", "summary": "irrelevant diagnostic"},
                                 {"status": "failed", "summary": "Required module TopModule missing"}]}
        catalog = {"lessons": [{"id": "module-name", "kind": "error_lesson",
                                "trust_state": "promoted", "stable_phrases": ["Required module"],
                                "match_conditions": {
                                    "stages": ["static"], "tools": ["fodex-static"],
                                    "tool_versions": ["1"], "languages": ["systemverilog"],
                                    "rtl_constructs": ["module_interface"]},
                                "actions": ["Restore the requested module name"]}]}
        result = error_guidance(observation, {}, catalog, {})
        self.assertEqual(result["status"], "matched")
        self.assertEqual(result["guidance"][0]["memory_ids"], ["module-name"])
        self.assertNotIn("irrelevant", result["query"]["stable_phrases"][0])

    def test_static_observation_records_matching_context(self):
        observation = static_observation(
            "attempt_001", "a" * 64,
            ToolResult("failed", "Generated RTL uses host operations or external files", True),
            None, source="module Demo; initial $readmemh(\"data.hex\", memory); endmodule")
        self.assertEqual(observation["producer"], {
            "tool": "fodex-static", "version": "1", "language": "systemverilog"})
        self.assertIn("external_dependency", observation["rtl_constructs"])

    def test_error_guidance_ranks_exact_code_before_phrase_and_merges_duplicates(self):
        observation = {
            "attempt_id": "attempt_001",
            "cause": {"owner": "candidate", "actionable": True},
            "producer": {"tool": "vivado", "version": "2026.1",
                         "language": "systemverilog"},
            "rtl_constructs": ["declaration_or_syntax", "module_declaration"],
            "stages": [{"name": "compile", "outcome": "failed",
                        "diagnostic_codes": ["[VRFC 10-4982]"]}],
            "diagnostic": {"summary": "ERROR: [VRFC 10-4982] syntax error"},
        }
        phrase = _promoted_error("a-phrase")
        phrase["diagnostic_codes"] = []
        phrase["cause"] = "The diagnostic may reflect a different parser context."
        phrase["actions"] = ["Inspect the parser context before changing a declaration."]
        exact = _promoted_error("z-exact")
        duplicate = _promoted_error("y-exact-duplicate")
        result = error_guidance(
            observation, {}, {"lessons": [phrase, exact, duplicate]}, {}, limit=1)
        self.assertEqual(result["guidance"][0]["memory_ids"],
                         ["y-exact-duplicate", "z-exact"])
        self.assertTrue(result["guidance"][0]["match_basis"][0].startswith(
            "diagnostic code:"))
        self.assertEqual(result["rejection_summary"]["outside_budget"], 1)

    def test_error_guidance_context_budget_keeps_highest_ranked_prefix(self):
        observation = {
            "attempt_id": "attempt_001",
            "cause": {"owner": "candidate", "actionable": True},
            "producer": {"tool": "vivado", "version": "2026.1",
                         "language": "systemverilog"},
            "rtl_constructs": ["declaration_or_syntax"],
            "stages": [{"name": "compile", "outcome": "failed",
                        "diagnostic_codes": ["[VRFC 10-4982]"]}],
            "diagnostic": {"summary": "ERROR: [VRFC 10-4982] syntax error"},
        }
        exact = _promoted_error("exact")
        phrase = _promoted_error("phrase")
        phrase["diagnostic_codes"] = []
        phrase["cause"] = "The parser lost synchronization after an earlier construct."
        phrase["actions"] = ["Inspect the preceding construct before editing the declaration."]
        unbounded = error_guidance(
            observation, {}, {"lessons": [phrase, exact]}, {},
            max_context_chars=10_000)
        first_item_chars = model_guidance_chars([unbounded["guidance"][0]])

        result = error_guidance(
            observation, {}, {"lessons": [phrase, exact]}, {},
            max_context_chars=first_item_chars)

        self.assertEqual(result["guidance"][0]["memory_ids"], ["exact"])
        self.assertEqual(len(result["guidance"]), 1)
        self.assertEqual(result["rejection_summary"]["outside_budget"], 1)

    def test_error_guidance_hard_filters_scope_before_diagnostic_matching(self):
        observation = {
            "attempt_id": "attempt_001",
            "cause": {"owner": "candidate", "actionable": True},
            "producer": {"tool": "vivado", "version": "2026.1",
                         "language": "systemverilog"},
            "rtl_constructs": ["declaration_or_syntax"],
            "stages": [{"name": "compile", "outcome": "failed",
                        "diagnostic_codes": ["[VRFC 10-4982]"]}],
            "diagnostic": {"summary": "ERROR: [VRFC 10-4982] syntax error"},
        }
        lessons = []
        mismatches = {
            "stage": ("stages", ["elaborate"]),
            "tool": ("tools", ["other-tool"]),
            "version": ("tool_versions", ["2025.2"]),
            "language": ("languages", ["verilog"]),
            "construct": ("rtl_constructs", ["memory_or_index"]),
        }
        for identifier, (field, value) in mismatches.items():
            lesson = _promoted_error(identifier)
            lesson["match_conditions"] = {**lesson["match_conditions"], field: value}
            lessons.append(lesson)
        diagnostic = _promoted_error("diagnostic")
        diagnostic["diagnostic_codes"] = ["[VRFC 10-9999]"]
        diagnostic["stable_phrases"] = ["unrelated distinctive diagnostic"]
        lessons.append(diagnostic)
        result = error_guidance(observation, {}, {"lessons": lessons}, {})
        self.assertEqual(result["status"], "empty")
        for reason in ("stage_mismatch", "tool_mismatch", "version_mismatch",
                       "language_mismatch", "rtl_construct_mismatch",
                       "diagnostic_mismatch"):
            self.assertEqual(result["rejection_summary"][reason], 1)

    def test_verification_observation_records_matching_context(self):
        result = ToolResult(
            "failed", "ERROR: [VRFC 10-4982] syntax error", True,
            evidence={"report": {"vivado_version": "2026.1", "stages": [
                {"name": "compile", "success": False}], "diagnostic": {
                    "summary": "ERROR: [VRFC 10-4982] syntax error near count",
                    "diagnostic_codes": ["[VRFC 10-4982]"],
                    "location": {"file": "solution.sv", "line": 12},
                    "expected": "identifier", "actual": ";",
                    "requirement_ids": ["R3"],
                }}})
        observation = verification_observation(
            "attempt_001", "a" * 64, result,
            source=("module Demo(input logic a, output logic y); assign y = a; endmodule "
                    "// always_ff signed [7:0] is only commentary"))
        self.assertEqual(observation["producer"], {
            "tool": "vivado", "version": "2026.1", "language": "systemverilog"})
        self.assertTrue({"declaration_or_syntax", "module_declaration",
                         "continuous_assignment"}.issubset(observation["rtl_constructs"]))
        self.assertNotIn("sequential_logic", observation["rtl_constructs"])
        self.assertEqual(observation["diagnostic"], {
            "summary": "ERROR: [VRFC 10-4982] syntax error near count",
            "source_ref": None,
            "location": {"file": "solution.sv", "line": 12},
            "requirement_ids": ["R3"],
            "expected": "identifier",
            "actual": ";",
        })

    def test_error_retrieval_uses_code_not_escaped_names_or_string_comment_markers(self):
        failure = ToolResult("failed", "ERROR: [VRFC 10-4982] syntax error", True,
            evidence={"report": {"vivado_version": "2026.1", "stages": [
                {"name": "compile", "success": False}], "diagnostic": {
                    "summary": "ERROR: [VRFC 10-4982] syntax error",
                    "diagnostic_codes": ["[VRFC 10-4982]"]}}})
        cases = (
            ("module Demo; wire \\always_ff ; endmodule", "sequential_logic", False),
            ("module Demo; wire \\signed ; endmodule", "signed_arithmetic", False),
            ('module Demo; localparam TEXT="//"; wire signed [7:0] data; endmodule',
             "signed_arithmetic", True),
            ('module Demo; localparam TEXT="/*"; always_ff @(posedge clk) q<=d; endmodule',
             "sequential_logic", True),
            ('module Demo; localparam TEXT="always_ff signed"; endmodule',
             "sequential_logic", False),
        )
        for source, construct, should_match in cases:
            with self.subTest(source=source, construct=construct):
                observation = verification_observation("attempt_001", "a" * 64,
                                                       failure, source=source)
                lesson = _promoted_error()
                lesson["match_conditions"]["rtl_constructs"] = [construct]
                result = error_guidance(observation, {}, {"lessons": [lesson]}, {})
                self.assertEqual(bool(result["guidance"]), should_match)
                if not should_match:
                    self.assertEqual(result["rejection_summary"]["rtl_construct_mismatch"], 1)

    def test_design_guidance_uses_current_requirement_text_not_historical_ids(self):
        problem = {"retrieval_features": ["counter"], "requirements": [
            {"id": "R1", "requirement": "Reset is synchronous."},
            {"id": "R2", "requirement": "Implement a counter."}]}
        lesson = {"id": "count", "kind": "design_pattern", "trust_state": "promoted",
                  "preconditions": ["counter"], "features": ["counter"],
                  "requirement_ids": ["R1", "R99"]}
        result = design_guidance(problem, {"lessons": [lesson]}, {})
        self.assertEqual(result["guidance"][0]["applies_to_requirement_ids"], ["R2"])

    def test_design_guidance_rejects_unrelated_feature_even_without_preconditions(self):
        problem = {"retrieval_features": ["counter"], "requirements": [
            {"id": "R1", "requirement": "Implement a counter."}]}
        lesson = {"id": "pipeline", "kind": "design_pattern", "trust_state": "promoted",
                  "preconditions": [], "features": ["pipeline"],
                  "design_decision": "Keep data and control aligned."}
        result = design_guidance(problem, {"lessons": [lesson]}, {})
        self.assertEqual(result["status"], "empty")
        self.assertEqual(result["rejection_summary"]["precondition_mismatch"], 1)

    def test_design_guidance_ranks_specific_matches_and_merges_duplicate_decisions(self):
        problem = {"retrieval_features": ["combinational", "vector_packing"],
                   "requirements": [
                       {"id": "R1", "requirement": "Implement combinational logic."},
                       {"id": "R2", "requirement": "Place fields in the upper and lower half."}]}
        broad = {"id": "broad", "kind": "design_pattern", "trust_state": "promoted",
                 "preconditions": ["combinational"], "features": ["combinational"],
                 "design_decision": "Use explicit dataflow."}
        specific = {"id": "specific", "kind": "design_pattern", "trust_state": "promoted",
                    "preconditions": ["combinational"],
                    "features": ["combinational", "vector_packing"],
                    "design_decision": "Use explicit concatenation."}
        duplicate = {**specific, "id": "specific-second"}
        result = design_guidance(
            problem, {"lessons": [broad, duplicate, specific]}, {}, limit=1)
        self.assertEqual(result["guidance"][0]["memory_ids"],
                         ["specific", "specific-second"])
        self.assertEqual(result["guidance"][0]["matched_features"],
                         ["combinational", "vector_packing"])
        self.assertEqual(result["rejection_summary"]["outside_budget"], 1)

    def test_design_guidance_context_budget_keeps_highest_ranked_prefix(self):
        problem = {"retrieval_features": ["combinational", "vector_packing"],
                   "requirements": [
                       {"id": "R1", "requirement": "Implement combinational logic."},
                       {"id": "R2", "requirement": "Pack upper and lower fields."}]}
        specific = _promoted_design("specific")
        specific["features"] = ["combinational", "vector_packing"]
        specific["design_decision"] = "Use explicit concatenation."
        broad = _promoted_design("broad")
        broad["design_decision"] = "Use direct combinational dataflow."
        unbounded = design_guidance(
            problem, {"lessons": [broad, specific]}, {}, max_context_chars=10_000)
        first_item_chars = model_guidance_chars([unbounded["guidance"][0]])

        result = design_guidance(
            problem, {"lessons": [broad, specific]}, {},
            max_context_chars=first_item_chars)

        self.assertEqual(result["guidance"][0]["memory_ids"], ["specific"])
        self.assertEqual(len(result["guidance"]), 1)
        self.assertEqual(result["rejection_summary"]["outside_budget"], 1)
        self.assertEqual(result["limits"]["max_context"], {
            "value": first_item_chars, "unit": "characters"})

    def test_design_guidance_does_not_truncate_an_oversized_item(self):
        problem = {"retrieval_features": ["combinational"],
                   "requirements": [{"id": "R1",
                                     "requirement": "Implement combinational logic."}]}
        result = design_guidance(
            problem, {"lessons": [_promoted_design()]}, {}, max_context_chars=1)
        self.assertEqual(result["status"], "empty")
        self.assertEqual(result["guidance"], [])
        self.assertEqual(result["rejection_summary"]["outside_budget"], 1)

    def test_split_catalogs_freeze_validated_sources(self):
        with tempfile.TemporaryDirectory() as directory:
            design = Path(directory) / "design.json"
            error = Path(directory) / "error.json"
            design.write_text(json.dumps(
                {"schema_version": 1, "lessons": [_promoted_design()]}))
            error.write_text(json.dumps(
                {"schema_version": 1, "lessons": [_promoted_error()]}))
            catalog, snapshot = catalog_snapshot((design, error))
            self.assertEqual([item["id"] for item in catalog["lessons"]], ["design", "error"])
            problem = decompose_problem(
                "Implement combinational module Demo(input a, output y).", "")
            guidance = design_guidance(problem, catalog, snapshot)
            self.assertEqual(guidance["guidance"][0]["memory_ids"], ["design"])
            error.write_text('{"schema_version": 1, "lessons": []}')
            _, changed = catalog_snapshot((design, error))
            self.assertNotEqual(snapshot["catalog_hash"], changed["catalog_hash"])
            self.assertEqual(len(catalog["lessons"]), 2)
            error.unlink()
            with self.assertRaises(FileNotFoundError):
                catalog_snapshot((design, error))
            error.write_text('invalid JSON')
            with self.assertRaises(ValueError):
                catalog_snapshot((design, error))
            error.write_text(json.dumps(
                {"schema_version": 1, "lessons": [_promoted_error("design")]}))
            with self.assertRaisesRegex(ValueError, "unique"):
                catalog_snapshot((design, error))

    def test_reviewed_experience_fixture_contains_only_reviewed_entries(self):
        root = ROOT / "tests/fixtures/reviewed_experience"
        catalog, snapshot = catalog_snapshot((
            root / "design-lessons.json", root / "error-lessons.json"))
        ids = [item["id"] for item in catalog["lessons"]]
        self.assertEqual(ids[:2], [
            "vector-operator-semantics", "explicit-vector-packing"])
        self.assertEqual(ids[2:], ["vivado-candidate-declaration-syntax",
                                   "ansi-port-redeclaration"])
        self.assertFalse(snapshot["empty"])
        self.assertEqual(snapshot["counts"]["design_pattern"], 2)
        self.assertEqual(snapshot["counts"]["error_lesson"], len(ids[2:]))

    def test_missing_top_blocks_without_inventing_topmodule(self):
        problem = decompose_problem("Create a small combinational circuit.", "")
        self.assertEqual(problem["status"], "blocked")
        self.assertIsNone(problem["design_top"]["name"])

    def test_explicit_inline_signature_is_traceable(self):
        problem = decompose_problem(
            "Implement module Demo(input logic a, output logic y). Assign y to a.", "")
        self.assertEqual(problem["status"], "ready_with_assumptions")
        self.assertEqual(problem["design_top"]["name"], "Demo")
        self.assertEqual([port["name"] for port in problem["ports"]], ["a", "y"])

    def test_requirement_ids_retain_original_physical_line_numbers(self):
        problem = decompose_problem(
            "Implement module Demo(input a, output y).\n\nAssign y to a.\n", "")
        self.assertEqual([(item["id"], item["source_line"])
                          for item in problem["requirements"]],
                         [("R1", 1), ("R2", 3)])
        self.assertEqual(problem["verification_obligations"][1]["observable"],
                         "Assign y to a.")

    def test_latch_exception_requires_positive_problem_evidence(self):
        required = decompose_problem(
            "Design a D latch as module Hold(input d, input en, output q).", "")
        forbidden = decompose_problem(
            "Implement module Logic(input a, output y). Avoid unintended latches.", "")
        self.assertIn("level_sensitive_storage", required["retrieval_features"])
        self.assertNotIn("level_sensitive_storage", forbidden["retrieval_features"])

    def test_negated_timing_reset_and_latch_terms_do_not_create_features(self):
        problem = decompose_problem(
            "Design a purely combinational module named Logic. Produce current outputs with no "
            "clock, reset, state, or cycle latency. Use complete combinational dataflow and do "
            "not infer a latch. Compute a bitwise result, a logical AND, and concatenate fields.",
            "module Logic(input logic [7:0] a, output logic [7:0] y);")
        self.assertEqual(problem["classification"], "combinational")
        self.assertEqual(problem["retrieval_features"], [
            "combinational", "vector_bitwise_logic", "scalar_logical_logic",
            "vector_packing",
        ])

    def test_affirmed_sequential_features_remain_detectable_after_negation_fix(self):
        problem = decompose_problem(
            "Design module Seq with state updated on the posedge clock. A synchronous reset is "
            "required and the output has one cycle latency. Implement a D latch helper.",
            "module Seq(input logic clock, input logic reset, output logic q);")
        self.assertEqual(problem["classification"], "sequential")
        self.assertTrue({"sequential", "reset", "pipeline", "level_sensitive_storage"}
                        .issubset(problem["retrieval_features"]))

    def test_snapshot_rejects_legacy_or_unpromoted_entries(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "lessons.json"
            path.write_text(json.dumps({"schema_version": 1, "lessons": [
                {"id": "legacy", "verification": {"status": "verified"}}
            ]}), encoding="utf-8")
            with self.assertRaises(ExperienceCatalogError):
                catalog_snapshot(path)
            entry = _promoted_design("promoted")
            entry["trust_state"] = "verified"
            path.write_text(json.dumps(
                {"schema_version": 1, "lessons": [entry]}), encoding="utf-8")
            with self.assertRaisesRegex(ExperienceCatalogError, "not promoted"):
                catalog_snapshot(path)
            entry["trust_state"] = "promoted"
            path.write_text(json.dumps(
                {"schema_version": 1, "lessons": [entry]}), encoding="utf-8")
            catalog, snapshot = catalog_snapshot(path)
        self.assertEqual([item["id"] for item in catalog["lessons"]], ["promoted"])
        self.assertEqual(snapshot["promoted_entry_count"], 1)
        problem = decompose_problem(
            "Implement combinational module Demo(input a, output y).", "")
        guidance = design_guidance(problem, catalog, snapshot)
        self.assertEqual(guidance["guidance"][0]["memory_ids"], ["promoted"])

    def test_extraction_requires_failed_focused_repair_then_fresh_pass(self):
        attempts = [
            {"attempt_id": "attempt_001", "parent_attempt_id": None,
             "candidate_hash": "a" * 64, "repair": None},
            {"attempt_id": "attempt_002", "parent_attempt_id": "attempt_001",
             "candidate_hash": "b" * 64,
             "repair": {"change_summary": "--- attempt_001\n+++ attempt_002\n-old\n+new\n",
                        "change_summary_truncated": False}},
        ]
        observations = {
            1: {"outcome": "failed", "cause": {"owner": "candidate", "actionable": True},
                "stages": [{"name": "compile", "outcome": "failed",
                            "diagnostic_codes": ["[VRFC 10-4982]"]}],
                "archive_ref": "attempts/attempt_001/observations/vivado.json"},
            2: {"outcome": "passed", "scope": {"established": ["compile", "synthesize"]},
                "archive_ref": "attempts/attempt_002/observations/vivado.json"},
        }
        candidates = extract_experience(
            problem={"retrieval_features": ["combinational"]}, attempts=attempts,
            observations=observations, selected_number=2, selected_verified=True,
            selected_source="", retrieved_memory_ids=[])
        self.assertEqual(len(candidates), 1)
        self.assertEqual(candidates[0]["trust_state"], "candidate")
        self.assertIn("[VRFC 10-4982]", candidates[0]["claim"])
        self.assertNotIn("old", json.dumps(candidates))
        self.assertEqual(extract_experience(
            problem={}, attempts=attempts, observations=observations,
            selected_number=2, selected_verified=False, selected_source="",
            retrieved_memory_ids=[]), [])

    def test_extraction_accepts_static_failure_followed_by_verified_repair(self):
        attempts = [
            {"attempt_id": "attempt_001", "parent_attempt_id": None,
             "candidate_hash": "a" * 64, "repair": None},
            {"attempt_id": "attempt_002", "parent_attempt_id": "attempt_001",
             "candidate_hash": "b" * 64,
             "repair": {"change_summary": "--- attempt_001\n+++ attempt_002\n-old\n+new\n",
                        "change_summary_truncated": False}},
        ]
        static_observations = {
            1: {"status": "failed", "cause": {"owner": "candidate", "actionable": True},
                "gates": [{"name": "interface", "status": "failed",
                           "diagnostic_code": None,
                           "summary": "Required module SecretTaskTop is missing"}],
                "archive_ref": "attempts/attempt_001/observations/static.json"},
        }
        verification_observations = {
            2: {"outcome": "passed", "scope": {"established": ["compile", "synthesize"]},
                "archive_ref": "attempts/attempt_002/observations/vivado.json"},
        }
        candidates = extract_experience(
            problem={"retrieval_features": ["combinational"]}, attempts=attempts,
            observations=verification_observations,
            static_observations=static_observations,
            selected_number=2, selected_verified=True, selected_source="",
            retrieved_memory_ids=[])
        self.assertEqual(len(candidates), 1)
        candidate = candidates[0]
        self.assertEqual(candidate["kind"], "error_lesson")
        self.assertIn("static interface", candidate["claim"])
        self.assertIn("required top module is missing", candidate["claim"])
        self.assertNotIn("SecretTaskTop", json.dumps(candidate))
        self.assertEqual(candidate["evidence"]["observation_refs"], [
            "attempts/attempt_001/observations/static.json",
            "attempts/attempt_002/observations/vivado.json",
        ])

    def test_extraction_rejects_nonactionable_static_failure(self):
        attempts = [
            {"attempt_id": "attempt_001", "parent_attempt_id": None,
             "candidate_hash": "a" * 64, "repair": None},
            {"attempt_id": "attempt_002", "parent_attempt_id": "attempt_001",
             "candidate_hash": "b" * 64,
             "repair": {"change_summary": "-old\n+new\n",
                        "change_summary_truncated": False}},
        ]
        candidates = extract_experience(
            problem={}, attempts=attempts,
            observations={2: {"outcome": "passed",
                              "scope": {"established": ["synthesize"]},
                              "archive_ref": "success.json"}},
            static_observations={1: {"status": "failed",
                                    "cause": {"owner": "tool", "actionable": False},
                                    "gates": [{"name": "interface", "status": "failed",
                                               "summary": "internal checker failure"}],
                                    "archive_ref": "static.json"}},
            selected_number=2, selected_verified=True, selected_source="",
            retrieved_memory_ids=[])
        self.assertEqual(candidates, [])

    def test_extraction_rejects_static_failure_without_stable_diagnostic(self):
        attempts = [
            {"attempt_id": "attempt_001", "parent_attempt_id": None,
             "candidate_hash": "a" * 64, "repair": None},
            {"attempt_id": "attempt_002", "parent_attempt_id": "attempt_001",
             "candidate_hash": "b" * 64,
             "repair": {"change_summary": "-old\n+new\n",
                        "change_summary_truncated": False}},
        ]
        candidates = extract_experience(
            problem={}, attempts=attempts,
            observations={2: {"outcome": "passed",
                              "scope": {"established": ["synthesize"]},
                              "archive_ref": "success.json"}},
            static_observations={1: {"status": "failed",
                                    "cause": {"owner": "candidate", "actionable": True},
                                    "gates": [{"name": "future_gate", "status": "failed",
                                               "diagnostic_code": None,
                                               "summary": "task-specific finding"}],
                                    "archive_ref": "static.json"}},
            selected_number=2, selected_verified=True, selected_source="",
            retrieved_memory_ids=[])
        self.assertEqual(candidates, [])

    def test_verified_first_candidate_extracts_design_patterns_without_a_repair(self):
        source = ("module TopModule(input [2:0] a, b, output [2:0] y, "
                  "output truth, output [5:0] packed); "
                  "assign y = a | b; assign truth = a || b; "
                  "assign packed = {~b, ~a}; endmodule\n")
        digest = hashlib.sha256(source.encode()).hexdigest()
        attempts = [{"attempt_id": "attempt_001", "parent_attempt_id": None,
                     "candidate_hash": digest, "repair": None}]
        observations = {1: {"outcome": "passed",
                            "scope": {"established": ["compile", "elaborate", "simulate",
                                                        "synthesize"]},
                            "archive_ref": "attempts/attempt_001/observations/vivado.json"}}
        problem = decompose_problem(
            "Implement a module named TopModule. Compute bitwise-OR and logical-OR. "
            "Place fields in the upper half and lower half of a packed output.", "")
        candidates = extract_experience(
            problem=problem, attempts=attempts, observations=observations,
            selected_number=1, selected_verified=True, selected_source=source,
            retrieved_memory_ids=[])
        self.assertEqual([item["kind"] for item in candidates],
                         ["design_pattern", "design_pattern"])
        self.assertIn("vector_bitwise_logic", candidates[0]["preconditions"])
        self.assertIn("vector_packing", candidates[1]["preconditions"])
        self.assertTrue(all(item["trust_state"] == "candidate" for item in candidates))
        self.assertTrue(all("simulate" in item["evidence"]["verification_scope"]
                            for item in candidates))

        reviewed = candidates[0]
        promoted = {
            "id": "vector-operator-semantics", "kind": "design_pattern",
            "trust_state": "promoted", "features": reviewed["applicability"],
            "preconditions": reviewed["preconditions"],
            "applicability": reviewed["applicability"],
            "design_decision": reviewed["claim"],
            "rationale": "The reviewed source and verification evidence support this scope.",
            "invariants": reviewed["invariants_or_actions"], "alternatives": [],
            "tradeoffs": [], "avoid_when": reviewed["counterindications_or_avoid_when"],
            "limitations": reviewed["limitations"],
            "verification_scope": reviewed["evidence"]["verification_scope"],
        }
        guidance = design_guidance(problem, {"lessons": [promoted]}, {})
        self.assertEqual(guidance["status"], "matched")
        self.assertEqual(guidance["guidance"][0]["memory_ids"],
                         ["vector-operator-semantics"])

    def test_design_extraction_rejects_source_that_does_not_match_selected_attempt(self):
        attempts = [{"attempt_id": "attempt_001", "parent_attempt_id": None,
                     "candidate_hash": "a" * 64, "repair": None}]
        observations = {1: {"outcome": "passed", "scope": {"established": ["synthesize"]},
                            "archive_ref": "attempts/attempt_001/observations/vivado.json"}}
        candidates = extract_experience(
            problem={"retrieval_features": ["combinational"]}, attempts=attempts,
            observations=observations, selected_number=1, selected_verified=True,
            selected_source="module TopModule; endmodule", retrieved_memory_ids=[])
        self.assertEqual(candidates, [])


if __name__ == "__main__":
    unittest.main()
