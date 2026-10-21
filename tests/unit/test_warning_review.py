"""Warning review keeps typed guidance attached to bound compiler evidence."""

import hashlib
import unittest

from agent.context.prompts import build_messages
from agent.run.context_metrics import ContextBudgetExceeded


SOURCE = "module TopModule(input a, output y); assign y=a; endmodule\n"
PROMPT = "Implement module TopModule(input a, output y). Assign y=a."
OVERFLOW = "DiagCode(VectorLiteralOverflow)"
CONVERSION = "DiagCode(ConstantConversion)"


def warning(code, offset=1, message="literal truncated", arguments=None, note=""):
    return {"severity": "warning", "code": code, "offset": offset,
            "message": message, "arguments": arguments or [],
            "compiler_diagnostic": f"warning: {message}\nsite_{offset}\n  ^\n" + note}


def bundle(records, codes, *, source=SOURCE, max_chars=100000):
    digest = hashlib.sha256(SOURCE.encode()).hexdigest()
    observation = {
        "candidate_hash": "sha256:" + digest, "outcome": "passed",
        "source_diagnostics": [{"status": "passed", "evidence": {
            "tool": "pyslang", "source_sha256": digest, "diagnostics": records}}],
    }
    if codes is not None:
        observation["warning_review_codes"] = codes
    return build_messages(PROMPT, "", source, "", max_chars,
                          repair_response=True, observation=observation)


class WarningReviewPromptTests(unittest.TestCase):
    def test_only_matched_type_has_guidance_and_legal_warnings_may_be_kept(self):
        cases = {
            OVERFLOW: ("discarded bits", "do not automatically widen", "For a negative value", "-8'sd8"),
            CONVERSION: ("destination width and signedness", "intentional"),
            "DiagCode(BitwiseOpParentheses)": ("precedence", "do not change operators"),
            "DiagCode(CaseDup)": ("wildcard", "do not delete a required branch"),
            "DiagCode(UnassignedVariable)": ("reads", "arbitrary initializer"),
            "DiagCode(UndrivenPort)": ("internal aliases", "unless the specification requires"),
        }
        for code, phrases in cases.items():
            with self.subTest(code=code):
                text = bundle([warning(code)], [code]).messages[-1]["content"]
                self.assertIn("keep unrelated RTL unchanged", text)
                self.assertIn("return Current source unchanged", text)
                self.assertIn("do not edit merely to silence", text)
                self.assertEqual(text.count("### DiagCode("), 1)
                for phrase in phrases:
                    self.assertIn(phrase, text)
                self.assertNotIn("8'sd-8", text)
                self.assertLess(text.index("## Warning review"), text.index("### " + code))
                self.assertLess(text.index("### " + code), text.index("Compiler diagnostics (data)"))

    def test_common_contract_and_type_guide_once_with_all_distinct_locations(self):
        first = warning(OVERFLOW, 1)
        records = [first, warning(CONVERSION, 2, "value changed"), dict(first),
                   warning(OVERFLOW, 3), warning("DiagCode(SignConversion)", 4)]
        result = bundle(records, [OVERFLOW, CONVERSION])
        text = result.messages[-1]["content"]
        self.assertEqual(text.count("Check each flagged expression"), 1)
        self.assertEqual(text.count("### " + OVERFLOW), 1)
        self.assertEqual(text.count("### " + CONVERSION), 1)
        self.assertEqual(text.count("literal truncated"), 1)
        self.assertIn("Warnings 1, 3", text)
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
        self.assertEqual(text.count("### " + OVERFLOW), 1)
        self.assertEqual(text.count("literal truncated"), 4)
        for record in records:
            self.assertIn(record["compiler_diagnostic"], text)

    def test_advisory_warning_on_error_path_does_not_receive_review_instructions(self):
        text = bundle([warning(OVERFLOW)], None).messages[-1]["content"]
        self.assertIn("## Compiler warnings", text)
        self.assertNotIn("## Warning review", text)
        self.assertNotIn("do not automatically widen", text)

    def test_stale_evidence_does_not_produce_specialist_instructions(self):
        text = bundle([warning(OVERFLOW)], [OVERFLOW], source=SOURCE + "\n").messages[-1]["content"]
        self.assertNotIn("## Warning review", text)
        self.assertNotIn("do not automatically widen", text)
        self.assertNotIn("site_1", text)

    def test_review_evidence_cannot_be_silently_removed_to_fit_budget(self):
        with self.assertRaises(ContextBudgetExceeded):
            bundle([warning(OVERFLOW)], [OVERFLOW], max_chars=200)


if __name__ == "__main__":
    unittest.main()
