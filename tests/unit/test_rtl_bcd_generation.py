"""BCD source hazards and semantically routed, shared runtime guidance."""

import unittest

from agent.context.prompts import build_messages
from agent.context.runtime_skills import RuntimeSkillCatalog
from agent.solver.stages import decompose_problem
from agent.tools.rtl import check_bcd_increment_encoding
from agent.verification.rtl import review_semantics


INTERFACE = ("module TopModule(input logic [7:0] bcd, input logic enable, "
             "output logic [7:0] next_bcd, output logic carry);")
PROMPT = ("Treat bcd[7:4] and bcd[3:0] as decimal tens and ones. "
          "If either digit is greater than 9, output 00 and clear carry. "
          "For valid input enable 0 passes through with carry clear. "
          "With enable 1 increment decimal 00 through 99: 09 becomes 10; "
          "99 becomes 00 with carry. Purely combinational.")
BAD_BODY = """
logic [1:0] tens, ones;
logic valid;
tens = bcd[7:4];
ones = bcd[3:0];
valid = (tens <= 9) && (ones <= 9);
if (!enable) begin next_bcd = bcd; carry = 0; end
else begin next_bcd = {tens, ones}; carry = 0; end
"""


class BCDGenerationTests(unittest.TestCase):
    def test_truncated_digit_is_detected_in_a_legal_procedural_scope(self):
        body = BAD_BODY.replace('tens = bcd[7:4];', 'always_comb begin\ntens = bcd[7:4];') + '\nend\n'
        result = check_bcd_increment_encoding(INTERFACE + body + 'endmodule',
                                              PROMPT, 'TopModule', ['combinational'])
        self.assertEqual(result.status, 'failed')
        self.assertEqual(result.evidence['diagnostic_code'], 'FODEX-STATIC-BCD-DIGIT-WIDTH-001')

    def test_computed_overflow_is_not_misclassified_as_an_invalid_input_digit(self):
        body = """
logic [3:0] upper_digit, lower_digit, new_upper, new_lower;
assign upper_digit = bcd[7:4];
assign lower_digit = bcd[3:0];
always_comb begin
    next_bcd = bcd; carry = 0; new_upper = upper_digit; new_lower = lower_digit;
    if (upper_digit > 9 || lower_digit > 9) begin next_bcd = 0; carry = 0; end
    else if (enable) begin
        if (upper_digit == 9 && lower_digit == 9) begin next_bcd = 0; carry = 1; end
        else if (lower_digit == 9) begin
            new_upper = upper_digit + 1'b1; new_lower = 0;
            if (new_upper > 9) begin next_bcd = 0; carry = 1; end
            else begin next_bcd = {new_upper, new_lower}; carry = 0; end
        end else next_bcd = {upper_digit, lower_digit + 1'b1};
    end
end
"""
        result = check_bcd_increment_encoding(
            INTERFACE + body + "endmodule", PROMPT, "TopModule", ["combinational"])
        self.assertEqual(result.status, "passed")

    def test_actual_invalid_input_carry_is_still_rejected_for_direct_and_single_aliases(self):
        for guard, prefix in (
                ("bcd[7:4] > 9 || bcd[3:0] > 9", ""),
                ("(upper > 4'd9) || (lower > 4'd9)",
                 "logic [3:0] upper, lower; assign upper=bcd[7:4]; assign lower=bcd[3:0];")):
            with self.subTest(guard=guard):
                code = (INTERFACE + prefix + "always_comb begin next_bcd=bcd; carry=0; "
                        f"if ({guard}) begin next_bcd=0; carry=1; end end endmodule")
                result = check_bcd_increment_encoding(
                    code, PROMPT, "TopModule", ["combinational"])
                self.assertEqual(result.status, "failed")
                self.assertEqual(result.evidence["diagnostic_code"],
                                 "FODEX-STATIC-BCD-INVALID-CARRY-001")

    def test_unknown_or_negated_digit_guards_are_deferred_to_behavioral_verification(self):
        for guard, prefix in (
                ("!((bcd[7:4] > 9) || (bcd[3:0] > 9))", ""),
                ("(bcd[3:0] + 1'b1) > 9", ""),
                ("computed > 9", "logic [3:0] computed; assign computed=bcd[3:0]+1'b1;"),
                ("digit > 9", "logic [3:0] digit; assign digit=bcd[3:0]; "
                 "always_comb begin digit=bcd[7:4]+1'b1; end")):
            with self.subTest(guard=guard):
                code = (INTERFACE + prefix + "always_comb begin next_bcd=bcd; carry=0; "
                        f"if ({guard}) begin next_bcd=0; carry=1; end end endmodule")
                result = check_bcd_increment_encoding(
                    code, PROMPT, "TopModule", ["combinational"])
                self.assertEqual(result.status, "passed")  # Not a claim that this DUT is correct.




    def test_truncated_decimal_digit_is_rejected_before_compilation(self):
        for width in (1, 2, 3):
            with self.subTest(width=width):
                body = BAD_BODY.replace("[1:0]", f"[{width - 1}:0]")
                result = check_bcd_increment_encoding(
                    INTERFACE + body + "endmodule", PROMPT, "TopModule",
                    ["combinational"])
                self.assertEqual(result.status, "failed")
                self.assertEqual(result.evidence["diagnostic_code"],
                                 "FODEX-STATIC-BCD-DIGIT-WIDTH-001")
                self.assertIn("before enable/pass-through", result.summary)

    def test_safe_or_unknown_digit_widths_are_left_for_real_verification(self):
        for bounds in ("3:0", "4:0", "0:3", "W-1:0"):
            with self.subTest(bounds=bounds):
                code = INTERFACE + BAD_BODY.replace("1:0", bounds) + "endmodule"
                self.assertEqual(check_bcd_increment_encoding(
                    code, PROMPT, "TopModule", ["combinational"]).status, "passed")
        unrelated = INTERFACE + BAD_BODY + "endmodule"
        self.assertIsNone(check_bcd_increment_encoding(
            unrelated, "Pass a binary byte through.", "TopModule", ["combinational"]))
        # A small probe with no digit-nine comparison is not proven to represent
        # a full decimal digit; do not reject intentionally narrowed bit probes.
        self.assertEqual(check_bcd_increment_encoding(
            unrelated.replace("(tens <= 9) && (ones <= 9)", "enable"),
            PROMPT, "TopModule", ["combinational"]).status, "passed")


    def test_frozen_problem_selects_specialty_without_task_id(self):
        problem = decompose_problem(PROMPT, INTERFACE)
        self.assertEqual(problem["classification"], "combinational")
        self.assertIn("packed_bcd_increment", problem["retrieval_features"])
        catalog = RuntimeSkillCatalog()
        generation = catalog.load("rtl-candidate-generation")
        selected = catalog.retrieve(problem["retrieval_features"], phase="generation").project()[1]
        self.assertEqual([item[0] for item in selected],
                         ["combinational", "packed_bcd_increment"])
        # Both stages consume the one canonical generation-pack collection.
        for stage in ("rtl-candidate-generation", "rtl-candidate-repair"):
            with self.subTest(stage=stage):
                bundle = build_messages(
                    PROMPT, INTERFACE, "module TopModule; endmodule" if stage == "rtl-candidate-repair" else "", "", 20_000,
                    stage_instructions=catalog.load(stage).model_instructions,
                    conditional_rule_packs=catalog.retrieve(problem["retrieval_features"],
                        phase="repair" if stage == "rtl-candidate-repair" else "generation"),
                    repair_response=stage == "rtl-candidate-repair",
                    stage_policy_complete=True, problem_definition=problem)
                self.assertEqual(bundle.conditional_rule_pack_ids,
                                 ("combinational", "packed_bcd_increment"))
                self.assertIn("at least four bits", bundle.messages[0]["content"])

    def test_unrelated_and_negated_problems_do_not_receive_bcd_recipe(self):
        for prompt in ("Implement combinational binary increment logic.",
                       "Implement combinational logic. No BCD increment is required.",
                       "Implement combinational logic. BCD input is passed through.",
                       "Implement a clocked BCD increment with reset.",
                       "Implement combinational logic for decimal 00 through 99."):
            with self.subTest(prompt=prompt):
                problem = decompose_problem(prompt, INTERFACE)
                self.assertNotIn("packed_bcd_increment", problem["retrieval_features"])


if __name__ == "__main__":
    unittest.main()
