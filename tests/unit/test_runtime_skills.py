"""Competition runtime Skill loading and structured handoff contracts."""

import json
from pathlib import Path
import tempfile
import unittest

from agent.context.runtime_skills import RUNTIME_SKILL_IDS, RuntimeSkillCatalog
from agent.solver.stages import (catalog_snapshot, decompose_problem, design_guidance,
                                 error_guidance, extract_experience, verification_observation)
from agent.verification.base import ToolResult


class RuntimeSkillCatalogTests(unittest.TestCase):
    def test_fixed_runtime_allowlist_loads_without_host_paths(self):
        catalog = RuntimeSkillCatalog()
        identities = [catalog.load(name).identity() for name in RUNTIME_SKILL_IDS]
        self.assertEqual([item["name"] for item in identities], list(RUNTIME_SKILL_IDS))
        self.assertTrue(all(item["path"] == f"skill/{item['name']}/SKILL.md"
                            for item in identities))
        with self.assertRaisesRegex(ValueError, "Unknown competition runtime Skill"):
            catalog.load("rtl-development-workflow")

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
                       "gates": [{"status": "passed", "summary": "irrelevant diagnostic"},
                                 {"status": "failed", "summary": "Required module TopModule missing"}]}
        catalog = {"lessons": [{"id": "module-name", "kind": "error_lesson",
                                "trust_state": "promoted", "stable_phrases": ["Required module"],
                                "actions": ["Restore the requested module name"]}]}
        result = error_guidance(observation, {}, catalog, {})
        self.assertEqual(result["status"], "matched")
        self.assertEqual(result["guidance"][0]["memory_ids"], ["module-name"])
        self.assertNotIn("irrelevant", result["query"]["stable_phrases"][0])

    def test_design_guidance_uses_current_requirement_text_not_historical_ids(self):
        problem = {"retrieval_features": ["counter"], "requirements": [
            {"id": "R1", "requirement": "Reset is synchronous."},
            {"id": "R2", "requirement": "Implement a counter."}]}
        lesson = {"id": "count", "kind": "design_pattern", "trust_state": "promoted",
                  "preconditions": ["counter"], "features": ["counter"],
                  "requirement_ids": ["R1", "R99"]}
        result = design_guidance(problem, {"lessons": [lesson]}, {})
        self.assertEqual(result["guidance"][0]["applies_to_requirement_ids"], ["R2"])

    def test_split_catalogs_freeze_sources_and_preserve_legacy_exclusion(self):
        with tempfile.TemporaryDirectory() as directory:
            design = Path(directory) / "design.json"
            error = Path(directory) / "error.json"
            design.write_text(json.dumps({"lessons": [
                {"id": "design", "kind": "design_pattern", "trust_state": "promoted",
                 "preconditions": ["combinational"], "features": ["combinational"],
                 "design_decision": "Use direct logic."}]}))
            error.write_text(json.dumps({"lessons": [
                {"id": "legacy", "verification": {"status": "verified"}},
                {"id": "error", "kind": "error_lesson", "trust_state": "promoted"}]}))
            catalog, snapshot = catalog_snapshot((design, error))
            self.assertEqual([item["id"] for item in catalog["lessons"]], ["design", "error"])
            problem = decompose_problem("Implement module Demo(input a, output y).", "")
            problem["retrieval_features"].append("combinational")
            guidance = design_guidance(problem, catalog, snapshot)
            self.assertEqual(guidance["guidance"][0]["memory_ids"], ["design"])
            error.write_text('{"lessons": []}')
            _, changed = catalog_snapshot((design, error))
            self.assertNotEqual(snapshot["catalog_hash"], changed["catalog_hash"])
            self.assertEqual(len(catalog["lessons"]), 2)
            error.unlink()
            with self.assertRaises(FileNotFoundError):
                catalog_snapshot((design, error))
            error.write_text('invalid JSON')
            with self.assertRaises(ValueError):
                catalog_snapshot((design, error))
            error.write_text(design.read_text())
            with self.assertRaisesRegex(ValueError, "unique"):
                catalog_snapshot((design, error))

    def test_default_experience_sources_keep_legacy_records_ineligible(self):
        from agent.context.prompts import DEFAULT_CATALOGS
        catalog, snapshot = catalog_snapshot(DEFAULT_CATALOGS)
        self.assertEqual(catalog["lessons"], [])
        self.assertTrue(snapshot["empty"])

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

    def test_snapshot_exposes_only_typed_promoted_entries(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "lessons.json"
            path.write_text(json.dumps({"lessons": [
                {"id": "legacy", "verification": {"status": "verified"}},
                {"id": "promoted", "kind": "design_pattern",
                 "trust_state": "promoted", "preconditions": ["combinational"],
                 "features": ["combinational"], "design_decision": "Use direct logic."},
            ]}), encoding="utf-8")
            catalog, snapshot = catalog_snapshot(path)
        self.assertEqual([item["id"] for item in catalog["lessons"]], ["promoted"])
        self.assertEqual(snapshot["promoted_entry_count"], 1)
        problem = decompose_problem("Implement module Demo(input a, output y).", "")
        problem["retrieval_features"].append("combinational")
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
            {"retrieval_features": ["combinational"]}, attempts, observations, 2, True, [])
        self.assertEqual(len(candidates), 1)
        self.assertEqual(candidates[0]["trust_state"], "candidate")
        self.assertIn("[VRFC 10-4982]", candidates[0]["claim"])
        self.assertNotIn("old", json.dumps(candidates))
        self.assertEqual(extract_experience({}, attempts, observations, 2, False, []), [])


if __name__ == "__main__":
    unittest.main()
