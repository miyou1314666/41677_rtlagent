"""Signed-shift mode recognition must preserve direct-copy alias semantics."""

from pathlib import Path
import unittest

from agent.tools.rtl import check_arithmetic_right_shift_signedness


FIXTURE = Path(__file__).resolve().parents[1] / "fixtures/ablation_judge_vivado/dual_mode_shift_alias.sv"
PROMPT = ("Purely combinational barrel shift. When right is zero, shift data left "
          "logically and ignore arithmetic_mode. When right is one and arithmetic_mode "
          "is zero, shift right logically with zero fill. When both are one, shift "
          "right arithmetically by treating data as signed two's complement. "
          "Amount zero passes data unchanged; do not infer storage.")
FEATURES = ["combinational", "arithmetic_signedness"]


class ShiftAliasTests(unittest.TestCase):
    def check(self, source):
        return check_arithmetic_right_shift_signedness(source, PROMPT, "TopModule", FEATURES)

    def test_balanced_grouping_keeps_the_signed_shift_atom(self):
        source = FIXTURE.read_text(encoding="utf-8")
        for expression in ("($signed(data))", "(( $signed(data) ))",
                           "($signed(signed_data))", "(( $signed(signed_data) ))"):
            with self.subTest(expression=expression):
                candidate = source.replace("$signed(signed_data)", expression)
                self.assertEqual(self.check(candidate).status, "passed")
        candidate = source.replace("logic [15:0] signed_data;",
                                   "logic signed [15:0] signed_data;")
        candidate = candidate.replace("$signed(signed_data)", "((signed_data))")
        self.assertEqual(self.check(candidate).status, "passed")

    def test_non_grouping_wrappers_do_not_prove_a_signed_shift(self):
        source = FIXTURE.read_text(encoding="utf-8")
        for expression in ("$unsigned($signed(data))", "helper($signed(data))",
                           "helper(($signed(data)))", "(($signed(data)) + 1'b0)",
                           "{($signed(data))}", "unsigned'($signed(data))",
                           "!($signed(data))", "&($signed(data))", "~|($signed(data))"):
            with self.subTest(expression=expression):
                candidate = source.replace("$signed(signed_data)", expression)
                self.assertEqual(self.check(candidate).status, "failed")

    def test_correct_copy_cast_in_arithmetic_mode_does_not_reject_logical_unsigned_shift(self):
        source = FIXTURE.read_text(encoding="utf-8")
        self.assertEqual(self.check(source).status, "passed")
        self.assertEqual(self.check(source.replace("data >>> amount;", "data >> amount;", 1)).status,
                         "passed")

    def test_same_width_signed_alias_forms_preserve_existing_dual_mode_exception(self):
        source = FIXTURE.read_text(encoding="utf-8")
        for declaration, expression in (
                ("logic signed [15:0] signed_data;", "signed_data >>> amount"),
                ("logic [0:15] signed_data;", "$signed(signed_data) >>> amount"),
                ("logic unsigned [15:0] signed_data;", "$signed(signed_data) >>> amount"),
                ("logic [15:0] spare, signed_data;", "$signed(signed_data) >>> amount")):
            with self.subTest(declaration=declaration):
                candidate = source.replace("logic [15:0] signed_data;", declaration)
                candidate = candidate.replace("$signed(signed_data) >>> amount", expression)
                self.assertEqual(self.check(candidate).status, "passed")

    def test_continuous_copy_with_signed_cast_is_recognized(self):
        source = FIXTURE.read_text(encoding="utf-8")
        source = source.replace("    always_comb begin", "    logic [15:0] copied;\n"
                                "    assign copied = data;\n    always_comb begin", 1)
        source = source.replace("            logic [15:0] signed_data;\n"
                                "            signed_data = data;\n", "")
        source = source.replace("$signed(signed_data)", "$signed(copied)")
        self.assertEqual(self.check(source).status, "passed")

    def test_wrong_width_modified_or_unsigned_alias_does_not_supply_signed_input_form(self):
        source = FIXTURE.read_text(encoding="utf-8")
        mutants = (
            source.replace("[15:0] signed_data", "[7:0] signed_data"),
            source.replace("[15:0] signed_data", "[31:0] signed_data"),
            source.replace("signed_data = data;", "signed_data = ~data;"),
            source.replace("signed_data = data;", "signed_data = data; signed_data = ~signed_data;"),
            source.replace("$signed(signed_data)", "signed_data"),
            source.replace("$signed(signed_data) >>>", "$signed(signed_data) >>"),
        )
        for candidate in mutants:
            with self.subTest(candidate=candidate):
                result = self.check(candidate)
                self.assertEqual(result.status, "failed")
                self.assertEqual(result.evidence["diagnostic_code"],
                                 "FODEX-STATIC-ARSHIFT-SIGNEDNESS-001")

    def test_alias_of_another_input_and_commented_fake_binding_are_not_proof(self):
        source = FIXTURE.read_text(encoding="utf-8")
        other = source.replace("input  logic [15:0] data,",
                               "input logic [15:0] other, input logic [15:0] data,")
        other = other.replace("signed_data = data;", "signed_data = other;")
        comment = source.replace("signed_data = data;", "// signed_data = data;\n"
                                 "            signed_data = ~data;")
        for candidate in (other, comment):
            with self.subTest(candidate=candidate):
                self.assertEqual(self.check(candidate).status, "failed")

    def test_arithmetic_only_task_still_rejects_unsigned_source_shift(self):
        source = FIXTURE.read_text(encoding="utf-8")
        prompt = "Shift right arithmetically by treating data as signed two's complement."
        result = check_arithmetic_right_shift_signedness(source, prompt, "TopModule", FEATURES)
        self.assertEqual(result.status, "failed")

    def test_unparseable_unrelated_width_does_not_crash_alias_scan(self):
        source = FIXTURE.read_text(encoding="utf-8")
        source = source.replace("logic [15:0] signed_data;",
                                "logic [" + "9" * 5000 + ":0] unrelated;\n"
                                "            logic [15:0] signed_data;")
        self.assertEqual(self.check(source).status, "passed")


if __name__ == "__main__":
    unittest.main()
