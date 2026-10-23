"""Incomplete RTL reaches a stateless completion call without losing its inputs."""

from copy import deepcopy
import hashlib
import unittest

from agent.context.prompts import SYSTEM, build_messages, messages
from agent.run.context_metrics import ContextBudgetExceeded
from agent.solver.stages import static_observation
from agent.tools.types import ToolResult


SPECIFICATION = "Implement Demo. On each rising clock edge, q takes d. Preserve q otherwise."
INTERFACE = "module Demo(input clk, input d, output reg q);"
DRAFT = INTERFACE + "\nalways @(posedge clk) begin\n    q <= d;\n"
PARENT = INTERFACE + "\nalways @(posedge clk) q <= missing;\nendmodule\n"


class RTLCompletionContextTests(unittest.TestCase):
    def bundle(self, *, max_chars=20000, **kwargs):
        return build_messages(SPECIFICATION, INTERFACE, "", "", max_chars,
                              rtl_draft=DRAFT, **kwargs)

    def test_stateless_completion_retains_specification_interface_and_exact_draft(self):
        bundle = self.bundle(response_feedback="Demo is missing endmodule")
        system, user = (message["content"] for message in bundle.messages)
        self.assertTrue(system.startswith(SYSTEM))
        self.assertIn(SPECIFICATION, user)
        self.assertIn("## Explicit interface\n" + INTERFACE, user)
        self.assertIn("<rtl_draft>\n" + DRAFT + "</rtl_draft>", user)
        self.assertEqual(user.count(DRAFT), 1)
        self.assertIn("Complete and correct RTL draft", user)
        self.assertIn("not just the continuation", user)
        self.assertIn("has not undergone Slang or Vivado checks", user)
        self.assertIn("Demo is missing endmodule", user)
        self.assertNotIn("was rejected before candidate creation", user)
        self.assertNotIn("Implement the RTL described", user)
        self.assertNotIn("Last rejected response", user)
        sections = {section["name"] for section in bundle.manifest["sections"]}
        self.assertIn("rtl_draft", sections)
        self.assertNotIn("previous_candidate", sections)

    def test_complete_source_contract_is_identical_with_and_without_skill(self):
        for skill in ("", "Preserve required reset behavior and output timing."):
            with self.subTest(skill=bool(skill)):
                initial = build_messages(SPECIFICATION, INTERFACE, "", "", 20000,
                                         stage_instructions=skill)
                completion = self.bundle(stage_instructions=skill)
                self.assertEqual(initial.messages[0], completion.messages[0])
                system = completion.messages[0]["content"]
                self.assertIn("ONLY one complete verilog code fence", system)
                self.assertIn("Do not generate // line comments or /* ... */ block comments", system)
                self.assertIn("Do not output explanations, reasoning or self-corrections", system)
                self.assertIn("Do not omit required code or replace it with placeholders", system)
                self.assertIn("every required helper module", system)
                if skill:
                    self.assertIn(skill, system)

    def test_parent_evidence_stays_bound_to_checked_source_not_draft(self):
        observation = {
            "attempt_id": "attempt_002", "outcome": "failed",
            "cause": {"owner": "candidate", "actionable": True},
            "stages": [{"name": "compile", "outcome": "failed"}],
            "diagnostic": {"owner": "candidate", "summary": "missing is undeclared"},
        }
        before = deepcopy(observation)
        bundle = build_messages(
            SPECIFICATION, INTERFACE, PARENT, "", 20000,
            repair_response=True, observation=observation, rtl_draft=DRAFT,
            response_feedback="Demo is missing endmodule")
        user = bundle.messages[-1]["content"]
        self.assertEqual(observation, before)
        self.assertIn("## Current source\n```verilog\n" + PARENT, user)
        self.assertEqual(user.count(PARENT), 1)
        self.assertEqual(user.count(DRAFT), 1)
        self.assertIn("attempt_002", user)
        self.assertIn("missing is undeclared", user)
        self.assertIn("Use RTL draft as work in progress", user)
        self.assertIn("refer only to Current source, not to RTL draft", user)
        self.assertNotIn("Use Current source as the repair base", user)
        self.assertNotIn("Correct Current source to resolve", user)
        self.assertNotIn("was rejected and was not applied", user)
        self.assertEqual(user.count("Complete and correct RTL draft"), 1)

    def test_exact_character_budget_retains_whole_draft_and_rejects_overflow(self):
        full = self.bundle()
        exact = self.bundle(max_chars=full.manifest["total_chars"])
        self.assertEqual(exact.messages, full.messages)
        with self.assertRaises(ContextBudgetExceeded) as caught:
            self.bundle(max_chars=full.manifest["total_chars"] - 1)
        sections = {section["name"]: section for section in caught.exception.manifest["sections"]}
        full_sections = {section["name"]: section for section in full.manifest["sections"]}
        self.assertEqual(sections["rtl_draft"], full_sections["rtl_draft"])
        self.assertIn("mandatory inputs were not truncated", str(caught.exception))

    def test_slang_parent_diagnostic_and_required_edit_survive_completion(self):
        digest = hashlib.sha256(PARENT.encode()).hexdigest()
        error = {"code": "DiagCode(UndeclaredIdentifier)", "severity": "error",
                 "message": "missing is undeclared", "source_sha256": digest,
                 "offset": PARENT.index("missing"), "required_change": "Use the required input d.",
                 "compiler_diagnostic": "error: missing is undeclared\nq <= missing;\n     ^~~~~~~"}
        compiler = ToolResult("failed", "compiler errors", True, {
            "diagnostic_code": "FODEX-STATIC-SLANG-001", "tool": "pyslang",
            "source_sha256": digest, "repair_errors": [error], "diagnostics": [error]})
        observation = static_observation(
            "attempt_002", digest, ToolResult("passed", "supported"), None,
            semantic_results=[("slang", compiler)], source=PARENT)
        bundle = build_messages(SPECIFICATION, INTERFACE, PARENT, "", 20000,
                                repair_response=True, observation=observation, rtl_draft=DRAFT)
        user = bundle.messages[-1]["content"]
        self.assertIn("Use them as parent repair evidence while completing RTL draft", user)
        self.assertIn("missing is undeclared", user)
        self.assertIn("Required edit: Use the required input d.", user)
        self.assertIn("refer only to Current source, not to RTL draft", user)
        self.assertNotIn("Use them to correct Current source", user)
        self.assertEqual(user.count("Complete and correct RTL draft"), 1)
        self.assertEqual(bundle.manifest["packing"]["slang_errors_included"], 1)

    def test_draft_cannot_be_silently_dropped_to_fit_model_context(self):
        full = self.bundle()
        context_size = full.manifest["estimated_input_tokens"]
        with self.assertRaises(ContextBudgetExceeded) as caught:
            self.bundle(model_context_tokens=context_size, reserved_output_tokens=256)
        self.assertTrue(caught.exception.manifest["over_budget"])
        self.assertIn("rtl_draft", [section["name"]
                                    for section in caught.exception.manifest["sections"]])

    def test_large_draft_has_no_rejected_response_character_limit(self):
        draft = DRAFT + "    q <= d;\n" * 500
        bundle = build_messages(SPECIFICATION, INTERFACE, "", "", 20000,
                                rtl_draft=draft)
        self.assertGreater(len(draft), 4000)
        self.assertIn("<rtl_draft>\n" + draft + "</rtl_draft>", bundle.messages[-1]["content"])
        self.assertNotIn("omitted", bundle.messages[-1]["content"])

    def test_contract_rejects_wrong_type_and_competing_retry_payloads(self):
        for bad in (None, True, [], 1):
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, "rtl_draft must be a string"):
                build_messages(SPECIFICATION, INTERFACE, "", "", 20000, rtl_draft=bad)
        for extra in ({"rejected_response": "old response", "response_feedback": "invalid"},
                      {"duplicate_feedback": {}},):
            with self.subTest(extra=extra), self.assertRaisesRegex(ValueError, "cannot accompany"):
                self.bundle(**extra)
        with self.assertRaisesRegex(ValueError, "complete parent candidate"):
            self.bundle(repair_response=True)

    def test_messages_wrapper_forwards_completion_data(self):
        self.assertEqual(
            messages(SPECIFICATION, INTERFACE, "", "", 20000, rtl_draft=DRAFT),
            self.bundle().messages)


if __name__ == "__main__":
    unittest.main()
