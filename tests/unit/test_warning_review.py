"""Warning review keeps typed guidance attached to bound compiler evidence."""

import hashlib
import unittest

from agent.context.prompts import build_messages
from agent.run.context_metrics import ContextBudgetExceeded
from agent.solver.stages import static_observation
from agent.tools.types import ToolResult


SOURCE = "module TopModule(input a, output y); assign y=a; endmodule\n"
PROMPT = "Implement module TopModule(input a, output y). Assign y=a."
OVERFLOW = "DiagCode(VectorLiteralOverflow)"
CONVERSION = "DiagCode(ConstantConversion)"


def warning(code, offset=1, message="literal truncated", arguments=None, note=""):
    return {"severity": "warning", "code": code, "offset": offset,
            "message": message, "arguments": arguments or [],
            "compiler_diagnostic": f"warning: {message}\nsite_{offset}\n  ^\n" + note}


def bundle(records, codes, *, source=SOURCE, max_chars=100000, **kwargs):
    digest = hashlib.sha256(SOURCE.encode()).hexdigest()
    observation = {
        "candidate_hash": "sha256:" + digest, "outcome": "passed",
        "source_diagnostics": [{"status": "passed", "evidence": {
            "tool": "pyslang", "source_sha256": digest, "diagnostics": records}}],
    }
    if codes is not None:
        observation["warning_review_codes"] = codes
    return build_messages(PROMPT, "", source, "", max_chars,
                          repair_response=True, observation=observation, **kwargs)


class WarningReviewPromptTests(unittest.TestCase):
    def test_blocking_declaration_error_keeps_auxiliary_warning_advisory(self):
        digest = hashlib.sha256(SOURCE.encode()).hexdigest()
        error = {**warning("DiagCode(Redefinition)", message="redefinition of y"),
                 "severity": "error"}
        check = ToolResult("failed", "redefinition of y", True, {
            "tool": "pyslang", "source_sha256": digest,
            "diagnostic_code": "FODEX-STATIC-SLANG-001",
            "repair_errors": [{**error, "source_sha256": digest,
                               "source_spans": [{"start": 0, "end": len(SOURCE)}],
                               "excerpts": [SOURCE], "required_change": None}],
            "diagnostics": [error, warning("DiagCode(WidthTruncate)")]})
        observation = static_observation(
            "attempt_001", digest, ToolResult("passed", "supported"), None,
            semantic_results=(("slang", check),), source=SOURCE)
        text = build_messages(PROMPT, "", SOURCE, "", 60000,
                              repair_response=True, observation=observation).messages[-1]["content"]
        self.assertIn("Redefinition", text)
        self.assertIn("WidthTruncate", text)
        self.assertIn("Resolve the blocking errors first", text)
        self.assertNotIn("## Warning review", text)
        self.assertNotIn("Review guidance (WidthTruncate)", text)

    def test_only_matched_type_has_guidance_and_legal_warnings_may_be_kept(self):
        cases = {
            OVERFLOW: ("fits its declared width", "value after truncation", "For a negative value", "-8'sd8"),
            CONVERSION: ("destination width and signedness", "retain truncation and low-bit selection"),
            "DiagCode(BitwiseOpParentheses)": ("evaluation order", "preserving the required operators and operands"),
            "DiagCode(CaseDup)": ("duplicate case matches", "preserving required branch behavior and priority",
                                  "wildcard", "do not delete a required branch"),
            "DiagCode(CaseOutsideRange)": ("selector width", "unreachable", "do not delete a required branch"),
            "DiagCode(CaseTypeMismatch)": ("effective widths", "signedness", "unchanged"),
            "DiagCode(ArithOpMismatch)": ("mathematical roles", "specified operand ranges", "boundary values", "unchanged"),
            "DiagCode(UnsignedArithShift)": ("effective type of the left operand", "slice, concatenation or cast",
                                             "signed destination alone", "intentional zero-fill unchanged",
                                             "Do not make unrelated signals or public ports signed"),
            "DiagCode(WidthTruncate)": ("discarded high bits", "accepted field", "published output",
                                        "intentional truncation unchanged", "do not widen public ports",
                                        "preserve the expression that establishes that bound"),
            "DiagCode(UnassignedVariable)": ("reads", "arbitrary initializer"),
            "DiagCode(UndrivenPort)": ("specified output function", "required reset, enable and output timing", "only when the specification requires"),
        }
        for code, phrases in cases.items():
            with self.subTest(code=code):
                text = bundle([warning(code)], [code]).messages[-1]["content"]
                self.assertIn("keep unrelated RTL unchanged", text)
                self.assertIn("return Current source unchanged", text)
                self.assertEqual(text.count("## Slang compiler feedback"), 1)
                self.assertLess(text.index("## Repair requirements"), text.index("## Warning review"))
                self.assertNotIn("FODEX-STATIC-SLANG-001", text)
                self.assertIn("do not edit merely to silence", text)
                self.assertEqual(text.count("Review guidance ("), 1)
                for phrase in phrases:
                    self.assertIn(phrase, text)
                self.assertNotIn("8'sd-8", text)
                if code == "DiagCode(ArithOpMismatch)":
                    self.assertNotIn("magnitude-based", text)
                    self.assertNotIn("sign-bit bias", text)
                self.assertLess(text.index("## Warning review"), text.index("Review guidance (" + code[9:-1] + "):"))
                self.assertLess(text.index("Warning 1"), text.index("Review guidance (" + code[9:-1] + "):"))

    def test_common_contract_and_type_guide_once_with_all_distinct_locations(self):
        first = warning(OVERFLOW, 1)
        records = [first, warning(CONVERSION, 2, "value changed"), dict(first),
                   warning(OVERFLOW, 3), warning("DiagCode(SignConversion)", 4)]
        result = bundle(records, [OVERFLOW, CONVERSION])
        text = result.messages[-1]["content"]
        self.assertEqual(text.count("Check each flagged expression"), 1)
        self.assertEqual(text.count("Review guidance (VectorLiteralOverflow):"), 1)
        self.assertEqual(text.count("Review guidance (ConstantConversion):"), 1)
        self.assertEqual(text.count("literal truncated"), 1)
        self.assertIn("### Warning 1, 3:", text)
        for offset in (1, 2, 3):
            self.assertEqual(text.count(f"site_{offset}"), 1)
        self.assertNotIn("site_4", text)
        self.assertNotIn("SignConversion", text)
        self.assertEqual(result.manifest["packing"]["slang_warnings_included"], 3)

    def test_different_arguments_notes_and_unknown_positions_keep_their_evidence(self):
        records = [warning(OVERFLOW, 1, arguments=["16"]),
                   warning(OVERFLOW, 2, arguments=["32"]),
                   warning(OVERFLOW, 3, note="note: declaration is here\noriginal declaration\n"),
                   warning(OVERFLOW, None)]
        text = bundle(records, [OVERFLOW]).messages[-1]["content"]
        self.assertEqual(text.count("Review guidance (VectorLiteralOverflow):"), 1)
        self.assertEqual(text.count("literal truncated"), 4)
        for record in records:
            self.assertIn(record["compiler_diagnostic"], text)

    def test_advisory_warning_on_error_path_does_not_receive_review_instructions(self):
        text = bundle([warning(OVERFLOW)], None).messages[-1]["content"]
        self.assertIn("## Slang warnings", text)
        self.assertNotIn("## Warning review", text)
        self.assertNotIn("Correct the constant or width to match the specified value", text)

    def test_stale_evidence_does_not_produce_specialist_instructions(self):
        for code in (OVERFLOW, "DiagCode(UnsignedArithShift)"):
            with self.subTest(code=code):
                text = bundle([warning(code)], [code], source=SOURCE + "\n").messages[-1]["content"]
                self.assertNotIn("## Warning review", text)
                self.assertNotIn("Review guidance (", text)
                self.assertNotIn("site_1", text)

    def test_large_review_keeps_complete_occurrences_and_only_retained_type_guidance(self):
        records = [warning(OVERFLOW if i < 12 else CONVERSION, i + 1,
            note=f"note: declaration is here\nlogic [511:0] declaration_{i}; // "
                 + "bound evidence " * 20 + "\n") for i in range(24)]
        codes = [OVERFLOW, CONVERSION]
        small = bundle(records[:4], codes)
        reserve = 2048
        model_context = small.manifest["estimated_input_tokens"] + reserve + 200
        self.assertGreater(bundle(records, codes).manifest["estimated_input_tokens"], model_context)
        cases = {
            "characters": {"max_chars": small.manifest["total_chars"] + 200},
            "tokens": {"model_context_tokens": model_context, "reserved_output_tokens": reserve},
        }
        for name, limits in cases.items():
            with self.subTest(limit=name):
                result = bundle(records, codes, **limits)
                text = result.messages[-1]["content"]
                packing = result.manifest["packing"]
                kept = packing["slang_warnings_included"]
                self.assertGreater(kept, 0)
                self.assertLess(kept, 12)
                self.assertEqual(packing["slang_warnings_available"], len(records))
                self.assertIn(f"{len(records) - kept} warnings omitted", text)
                self.assertIn("## Warning review", text)
                self.assertIn("return Current source unchanged", text)
                self.assertEqual(text.count("Review guidance (VectorLiteralOverflow):"), 1)
                self.assertIn("Correct the constant or width to match the specified value", text)
                self.assertNotIn("Review guidance (ConstantConversion):", text)
                self.assertNotIn("destination width and signedness", text)
                for index, record in enumerate(records):
                    if index < kept:
                        self.assertIn(record["compiler_diagnostic"], text)
                    else:
                        self.assertNotIn(f"site_{index + 1}\n", text)
                        self.assertNotIn(f"declaration_{index};", text)
                self.assertIn(SOURCE, text)
                self.assertFalse(result.manifest["over_budget"])
                if name == "tokens":
                    self.assertEqual(result.manifest["reserved_output_tokens"], reserve)
                    self.assertLessEqual(result.manifest["estimated_input_tokens"] + reserve, model_context)

    def test_one_review_occurrence_cannot_be_silently_removed_to_fit_budget(self):
        empty = bundle([], [OVERFLOW])
        record = warning(OVERFLOW, note="note: declaration\n" + "large declaration " * 400)
        cases = (
            {"max_chars": empty.manifest["total_chars"] + 500},
            {"model_context_tokens": empty.manifest["estimated_input_tokens"] + 500,
             "reserved_output_tokens": 256},
        )
        for limits in cases:
            with self.subTest(limits=limits), self.assertRaises(ContextBudgetExceeded):
                bundle([record], [OVERFLOW], **limits)


if __name__ == "__main__":
    unittest.main()
