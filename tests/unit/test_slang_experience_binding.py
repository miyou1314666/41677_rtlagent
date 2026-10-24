"""Slang experience associations preserve distinct errors and shared guidance."""

from copy import deepcopy
import hashlib
import unittest

from agent.context.guidance import slang_diagnostic_key
from agent.context.observation import slang_feedback_sections
from agent.context.prompts import build_messages
from agent.solver.stages import error_guidance, static_observation
from agent.verification.base import ToolResult


class SlangExperienceBindingTests(unittest.TestCase):
    def setUp(self):
        self.errors = [dict(code="DiagCode(AssignToNet)", message="cannot assign to net",
                            offset=i, source_sha256="a" * 64) for i in (10, 20)]
        self.errors.append(dict(code="DiagCode(ExpectedToken)", message="expected ';'",
                                offset=30, source_sha256="a" * 64))
        self.observation = {
            "cause": {"owner": "candidate", "actionable": True},
            "producer": {"tool": "fodex-static", "language": "systemverilog"},
            "gates": [{"status": "failed", "summary":
                       "pyslang DiagCode(AssignToNet): cannot assign to net",
                       "diagnostic_code": "FODEX-STATIC-SLANG-001", "evidence": {
                           "diagnostic_code": "FODEX-STATIC-SLANG-001",
                           "repair_errors": self.errors}}]}
        self.lesson = {
            "id": "variable-target", "kind": "error_lesson", "trust_state": "promoted",
            "stable_phrases": ["pyslang DiagCode(AssignToNet): cannot assign to net"],
            "cause": "Procedural target is a net", "actions": ["Use a variable target"],
            "match_conditions": {"stages": ["static"], "tools": ["fodex-static"],
                                 "languages": ["systemverilog"]}}

    def test_retrieval_associates_only_matching_native_diagnostics(self):
        result = error_guidance(self.observation, {}, {"lessons": [self.lesson]}, {})
        self.assertEqual(result["guidance"][0]["slang_diagnostic_keys"],
                         [slang_diagnostic_key(e) for e in self.errors[:2]])

    def test_generic_gate_code_does_not_bind_every_error(self):
        lesson = deepcopy(self.lesson)
        lesson["stable_phrases"] = []
        lesson["diagnostic_codes"] = ["FODEX-STATIC-SLANG-001"]
        result = error_guidance(self.observation, {}, {"lessons": [lesson]}, {})
        self.assertNotIn("slang_diagnostic_keys", result["guidance"][0])

    def test_duplicate_lessons_merge_their_diagnostic_associations(self):
        duplicate = dict(self.lesson, id="equivalent-variable-target")
        result = error_guidance(self.observation, {},
                                {"lessons": [self.lesson, duplicate]}, {})
        self.assertEqual(len(result["guidance"]), 1)
        item = result["guidance"][0]
        self.assertCountEqual(item["memory_ids"],
                              ["variable-target", "equivalent-variable-target"])
        self.assertEqual(item["slang_diagnostic_keys"],
                         [slang_diagnostic_key(e) for e in self.errors[:2]])

    def test_shared_experience_is_displayed_once_with_all_visible_references(self):
        errors, _ = slang_feedback_sections(
            self.errors, [], source="", error_groups=[[0], [1], [2]],
            include_declarations=False, warning_review=False,
            error_experience=[([0, 1], "Use a variable target")])
        self.assertEqual(errors.count("Use a variable target"), 1)
        self.assertIn("Error 1, Error 2", errors)
        self.assertIn("ExpectedToken", errors)

    def test_trimmed_errors_do_not_leave_dangling_experience_references(self):
        for groups, expected in [([[0]], 1), ([[2]], 0)]:
            with self.subTest(groups=groups):
                text, _ = slang_feedback_sections(
                    self.errors, [], source="", error_groups=groups,
                    include_declarations=False, warning_review=False,
                    error_experience=[([0, 1], "Use a variable target")])
                self.assertEqual(text.count("Use a variable target"), expected)
                self.assertNotIn("Error 2", text)

    def test_same_error_can_receive_distinct_experiences(self):
        text, _ = slang_feedback_sections(
            self.errors, [], source="", error_groups=[[0]],
            include_declarations=False, warning_review=False,
            error_experience=[([0], "Inspect declaration"), ([0], "Inspect drivers")])
        self.assertIn("Inspect declaration", text)
        self.assertIn("Inspect drivers", text)

    def test_prompt_moves_bound_experience_without_duplicating_stage_guidance(self):
        source = "module TopModule(output wire y); always @* y = 1'b0; endmodule"
        digest = hashlib.sha256(source.encode()).hexdigest()
        error = dict(self.errors[0], source_sha256=digest, offset=source.index("y ="))
        observation = static_observation(
            "attempt_001", digest, ToolResult("passed", "source supported"), None,
            semantic_results=(("slang", ToolResult(
                "failed", self.observation["gates"][0]["summary"], True,
                evidence={"source_sha256": digest,
                          "diagnostic_code": "FODEX-STATIC-SLANG-001",
                          "repair_errors": [error]})),), source=source)
        guidance = error_guidance(observation, {}, {"lessons": [self.lesson]}, {})
        bundle = build_messages("Implement TopModule.", "", source, "", 60000,
                                observation=observation, guidance=guidance,
                                repair_response=True)
        text = "\n".join(m["content"] for m in bundle.messages)
        self.assertIn("Repair experience:", text)
        self.assertEqual(text.count("Use a variable target"), 1)
        self.assertNotIn("Bounded stage guidance:", text)
        self.assertNotIn("slang_diagnostic_keys", text)
        self.assertEqual(bundle.manifest["total_chars"],
                         sum(len(m["content"]) for m in bundle.messages))

        guidance["guidance"][0].pop("slang_diagnostic_keys")
        fallback = build_messages("Implement TopModule.", "", source, "", 60000,
                                  observation=observation, guidance=guidance,
                                  repair_response=True)
        text = "\n".join(m["content"] for m in fallback.messages)
        self.assertIn("Bounded stage guidance:", text)
        self.assertNotIn("Repair experience:", text)

        # A diagnosis from another candidate must not acquire this source's IDs.
        guidance["guidance"][0]["slang_diagnostic_keys"] = [
            slang_diagnostic_key(dict(error, source_sha256="b" * 64))]
        stale = build_messages("Implement TopModule.", "", source, "", 60000,
                               observation=observation, guidance=guidance,
                               repair_response=True)
        self.assertNotIn("Repair experience:", str(stale.messages))

        guidance["guidance"][0]["slang_diagnostic_keys"] = [slang_diagnostic_key(error)]
        guidance["guidance"].append({"guidance_id": "DG1",
                                      "design_decision": "Retain the specified queue order"})
        mixed = build_messages("Implement TopModule.", "", source, "", 60000,
                               observation=observation, guidance=guidance,
                               repair_response=True)
        text = "\n".join(m["content"] for m in mixed.messages)
        self.assertEqual(text.count("Use a variable target"), 1)
        self.assertEqual(text.count("Retain the specified queue order"), 1)
        self.assertIn("Bounded stage guidance:", text)
        self.assertIn("Repair experience:", text)
