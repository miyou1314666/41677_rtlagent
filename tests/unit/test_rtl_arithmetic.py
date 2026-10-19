"""Conservative RTL arithmetic anti-pattern checks without an HDL tool."""

import unittest
from pathlib import Path

from agent.solver.routing import next_stage
from agent.solver.stages import static_observation
from agent.tools.rtl import check_saturating_add_width, check_standalone
from agent.verification.rtl import review_text


FEATURES = ["sequential", "saturating_arithmetic"]
INTERFACE = (
    "module TopModule(input logic clk, input logic [7:0] acc, "
    "input logic [7:0] operand, output logic sat);"
)
BAD = INTERFACE + "\nassign sat = (acc + operand) > 8'hFF;\nendmodule\n"
GOOD = (INTERFACE + "\nlogic [8:0] sum_wide;\n"
        "assign sum_wide = {1'b0, acc} + {1'b0, operand};\n"
        "assign sat = sum_wide > 9'h0FF;\nendmodule\n")


class SaturatingArithmeticStaticTests(unittest.TestCase):
    def widened_limit_mutant(self):
        path = (Path(__file__).resolve().parents[1] /
                "fixtures/ablation_judge_vivado/accumulator_widened_limit_mutant.sv")
        return path.read_text(encoding="utf-8")

    def test_width_feedback_keeps_the_original_numeric_limit(self):
        result = check_saturating_add_width(BAD, "TopModule", FEATURES)
        self.assertIn("9'd255", result.summary)
        self.assertIn("not 9'd511", result.summary)

    def test_widened_intermediate_maximum_cannot_replace_destination_limit(self):
        result = check_saturating_add_width(self.widened_limit_mutant(), "TopModule", FEATURES)
        self.assertEqual(result.status, "failed")
        self.assertTrue(result.retryable)
        self.assertEqual(result.evidence["diagnostic_code"], "FODEX-STATIC-ARITH-LIMIT-001")
        self.assertIn("9'd255", result.summary)

    def test_widening_preserves_destination_bound_and_boundary_equality(self):
        source = self.widened_limit_mutant().replace("9'h1FF", "9'h0FF")
        self.assertEqual(check_saturating_add_width(source, "TopModule", FEATURES).status,
                         "passed")
        self.assertIsNone(check_saturating_add_width(source, "TopModule", []))

    def test_unproven_sum_shapes_and_correct_prior_carry_guard_are_deferred(self):
        source = self.widened_limit_mutant()
        variants = (
            source.replace("acc <= acc_next", "acc <= acc"),
            source.replace("logic [8:0] sum_wide", "logic signed [8:0] sum_wide"),
            source.replace("{1'b0, acc} + {1'b0, operand}", "acc + operand"),
            source.replace("if (sum_wide > 9'h1FF)",
                           "if (sum_wide[8]) begin acc_next=8'hFF; sat_pulse_next=1; end "
                           "else if (sum_wide > 9'h1FF)"),
        )
        for candidate in variants:
            with self.subTest(candidate=candidate):
                self.assertEqual(check_saturating_add_width(
                    candidate, "TopModule", FEATURES).status, "passed")

    def test_same_width_add_against_unsigned_maximum_is_candidate_error(self):
        result = check_saturating_add_width(BAD, "TopModule", FEATURES)
        self.assertEqual(result.status, "failed")
        self.assertTrue(result.retryable)
        self.assertEqual(result.evidence["diagnostic_code"],
                         "FODEX-STATIC-ARITH-WIDTH-001")
        self.assertEqual(result.evidence["location"],
                         {"file": "candidate.sv", "line": 2})
        self.assertIn("explicit 9-bit intermediate", result.summary)

    def test_explicit_widening_and_unrelated_tasks_are_not_rejected(self):
        self.assertEqual(
            check_saturating_add_width(GOOD, "TopModule", FEATURES).status,
            "passed")
        self.assertIsNone(check_saturating_add_width(BAD, "TopModule", []))
        comment_only = (INTERFACE + "\n// (acc + operand) > 8'hFF\n"
                        "assign sat = 1'b0;\nendmodule\n")
        self.assertEqual(
            check_saturating_add_width(comment_only, "TopModule", FEATURES).status,
            "passed")

    def test_signed_or_already_wider_operands_remain_outside_narrow_gate(self):
        signed = BAD.replace("input logic [7:0] acc", "input logic signed [7:0] acc")
        wider_bound = BAD.replace("8'hFF", "9'h0FF")
        for source in (signed, wider_bound):
            with self.subTest(source=source):
                self.assertEqual(
                    check_saturating_add_width(source, "TopModule", FEATURES).status,
                    "passed")

    def test_failed_gate_records_code_and_enters_existing_repair_route(self):
        standalone, interface_result, arithmetic, counter = review_text(
            BAD, "Implement unsigned saturating addition.", INTERFACE,
            "TopModule", features=FEATURES)
        observation = static_observation(
            "attempt_001", "a" * 64, standalone, interface_result,
            arithmetic_result=arithmetic, counter_result=counter, source=BAD)
        failed = [gate for gate in observation["gates"]
                  if gate["status"] == "failed"]
        self.assertEqual([gate["name"] for gate in failed],
                         ["saturating_add_width"])
        self.assertEqual(failed[0]["diagnostic_code"],
                         "FODEX-STATIC-ARITH-WIDTH-001")
        self.assertEqual(failed[0]["location"],
                         {"file": "candidate.sv", "line": 2})
        self.assertEqual(observation["cause"]["owner"], "candidate")
        self.assertEqual(next_stage(
            "static_check", observation, round_number=1, round_limit=3,
            remaining_s=10), "error_memory_retrieval")

    def test_feedback_preserves_bound_across_widths_names_and_radices(self):
        for width, literal in [(4, "4'd15"), (8, "8'hFF"), (12, "12'o7777")]:
            source = (f"module TopModule(input [{width-1}:0] first, second, output flag);"
                      f"assign flag = (first + second) > {literal}; endmodule")
            with self.subTest(width=width):
                result = check_saturating_add_width(source, "TopModule", FEATURES)
                bound = (1 << width) - 1
                self.assertEqual(result.status, "failed")
                self.assertEqual(result.evidence["upper_bound"], bound)
                self.assertIn(f"original upper bound {bound}", result.summary)
                self.assertIn("preserve its numeric value", result.summary)
                self.assertNotIn("widened maximum", result.summary)
                self.assertNotIn("at line", result.summary)

    def test_partial_expressions_and_other_module_scopes_are_not_rejected(self):
        for expression in ["1 + acc + operand > 8'hFF",
                           "(acc + operand > 8'hFF) == 1'b0",
                           "9'(acc + operand) > 8'hFF",
                           "acc + operand > 8'hFF + 9'd1",
                           "acc + acc > 8'hFF"]:
            source = INTERFACE + f"assign sat = {expression}; endmodule"
            with self.subTest(expression=expression):
                self.assertNotEqual(check_saturating_add_width(
                    source, "TopModule", FEATURES).status, "failed")
        helper = (INTERFACE + "assign sat=0; endmodule\n"
                  "module Helper(input [7:0] acc, operand, output sat);"
                  "assign sat=acc+operand>8'hFF; endmodule")
        self.assertNotEqual(check_saturating_add_width(helper, "TopModule", FEATURES).status,
                            "failed")


    def widened_limit_mutant(self):
        path = (Path(__file__).resolve().parents[1] /
                "fixtures/ablation_judge_vivado/accumulator_widened_limit_mutant.sv")
        return path.read_text(encoding="utf-8")

    def test_width_feedback_keeps_the_original_numeric_limit(self):
        result = check_saturating_add_width(BAD, "TopModule", FEATURES)
        self.assertIn("9'd255", result.summary)
        self.assertIn("not 9'd511", result.summary)

    def test_widened_intermediate_maximum_cannot_replace_destination_limit(self):
        result = check_saturating_add_width(self.widened_limit_mutant(), "TopModule", FEATURES)
        self.assertEqual(result.status, "failed")
        self.assertTrue(result.retryable)
        self.assertEqual(result.evidence["diagnostic_code"], "FODEX-STATIC-ARITH-LIMIT-001")
        self.assertIn("9'd255", result.summary)

    def test_widening_preserves_destination_bound_and_boundary_equality(self):
        source = self.widened_limit_mutant().replace("9'h1FF", "9'h0FF")
        self.assertEqual(check_saturating_add_width(source, "TopModule", FEATURES).status,
                         "passed")
        self.assertIsNone(check_saturating_add_width(source, "TopModule", []))

    def test_unproven_sum_shapes_and_correct_prior_carry_guard_are_deferred(self):
        source = self.widened_limit_mutant()
        variants = (
            source.replace("acc <= acc_next", "acc <= acc"),
            source.replace("logic [8:0] sum_wide", "logic signed [8:0] sum_wide"),
            source.replace("{1'b0, acc} + {1'b0, operand}", "acc + operand"),
            source.replace("if (sum_wide > 9'h1FF)",
                           "if (sum_wide[8]) begin acc_next=8'hFF; sat_pulse_next=1; end "
                           "else if (sum_wide > 9'h1FF)"),
        )
        for candidate in variants:
            with self.subTest(candidate=candidate):
                self.assertEqual(check_saturating_add_width(
                    candidate, "TopModule", FEATURES).status, "passed")


if __name__ == "__main__":
    unittest.main()
