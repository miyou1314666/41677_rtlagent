"""Requirement counterexamples and legal alternatives for integration step 3."""

import unittest

from agent.context.observation import model_observation_view
from agent.context.prompts import build_messages
from agent.solver.stages import static_observation
from agent.tools.rtl import (
    check_arithmetic_right_shift_signedness as shift_check,
    check_bcd_increment_encoding as bcd_check,
    check_gray_uses_new_binary as gray_check,
)
from agent.tools.types import ToolResult
from agent.verification.rtl import review_semantics
from tests.prompt_assertions import assert_numbered_source


BCD_PROMPT = ('Treat bcd[7:4] and bcd[3:0] as decimal tens and ones. '
              'If either digit is greater than 9, output 00 and clear carry. '
              'With enable 1 increment decimal 00 through 99: 09 becomes 10.')
GRAY_PROMPT = ('Increment binary and update gray to the reflected Gray encoding '
               'of the new binary value.')
SHIFT_PROMPT = 'Perform a signed arithmetic right shift of the data input by amount.'
BCD_HEADER = ('module TopModule(input logic [7:0] bcd, input logic enable, '
              'output logic [7:0] result, output logic carry);\n')
GRAY_HEADER = ('module TopModule(input logic clk, en, rst, '
               'output logic [3:0] binary, gray);\n')
SHIFT_HEADER = ('module TopModule(input logic [7:0] data, input logic [2:0] amount, '
                'output logic [7:0] result);\n')
GRAY_BAD = 'binary <= binary + 1; gray <= binary ^ (binary >> 1);'


class IndependentSemanticsTests(unittest.TestCase):
    def assertNotRejected(self, result):
        self.assertTrue(result is None or result.status != 'failed', result)

    def test_bcd_direct_binary_increment_has_independent_counterexample(self):
        # Decimal 09 -> 10 is encoded 0x09 -> 0x10, whereas binary +1 -> 0x0a.
        self.assertNotEqual(0x09 + 1, 0x10)
        for body in ('assign result=bcd+1; assign carry=0;',
                     'always_comb begin result=bcd+1; carry=0; end',
                     'always @(*) begin if(enable) begin result=bcd+1; carry=0; end '
                     'else begin result=bcd; carry=0; end end'):
            with self.subTest(body=body):
                result = bcd_check(BCD_HEADER + body + '\nendmodule', BCD_PROMPT,
                                   'TopModule', ['combinational'])
                self.assertEqual(result.status, 'failed')
                self.assertEqual(result.evidence['diagnostic_code'],
                                 'FODEX-STATIC-BCD-BINARY-INCREMENT-001')

    def test_bcd_invalid_raw_digit_carry_is_rejected(self):
        for guard in ("bcd[7:4] > 9", "(bcd[7:4] > 4'd9) || (bcd[3:0] > 9)"):
            source = (BCD_HEADER + 'always_comb begin if (' + guard + ') begin '
                      'result=0; carry=1; end else begin result=bcd; carry=0; end end\nendmodule')
            result = bcd_check(source, BCD_PROMPT, 'TopModule', ['combinational'])
            self.assertEqual(result.evidence['diagnostic_code'], 'FODEX-STATIC-BCD-INVALID-CARRY-001')

    def test_bcd_branch_default_does_not_hide_invalid_carry(self):
        source = (BCD_HEADER + 'always_comb begin carry=0; result=bcd; '
                  'if(bcd[3:0]>9) begin result=0; carry=1; end end endmodule')
        result = bcd_check(source, BCD_PROMPT, 'TopModule', ['combinational'])
        self.assertEqual(result.evidence['diagnostic_code'], 'FODEX-STATIC-BCD-INVALID-CARRY-001')

    def test_bcd_following_correction_and_partial_write_are_not_rejected(self):
        for body in (
                'result=bcd+1; if (bcd[3:0]==9) result=result+6; carry=0;',
                'result=bcd+1; result[3:0]=0; carry=0;',
                'result=bcd+1; result=bcd; carry=0;',
                'if (bcd[3:0]<9) begin result=bcd+1; carry=0; end '
                'else begin result={bcd[7:4]+1\'b1,4\'b0}; carry=0; end',
                'if (bcd[3:0]+1>9) begin result=0; carry=1; end',
                'if (!(bcd[3:0]>9)) begin result=0; carry=1; end',
                'if (bcd[3:0]>9) begin result=0; carry=1; carry=0; end'):
            with self.subTest(body=body):
                self.assertNotRejected(bcd_check(BCD_HEADER + 'always_comb begin ' + body
                                                + ' end\nendmodule', BCD_PROMPT,
                                                'TopModule', ['combinational']))

    def test_bcd_debug_output_does_not_define_result_encoding(self):
        header = BCD_HEADER.replace('output logic carry', 'output logic [7:0] debug, output logic carry')
        self.assertNotRejected(bcd_check(header + 'assign debug=bcd+1; assign result=bcd; '
                                        'assign carry=0; endmodule', BCD_PROMPT,
                                        'TopModule', ['combinational']))

    def test_gray_same_edge_old_value_has_independent_counterexample(self):
        for old in range(16):
            new = (old + 1) & 15
            self.assertNotEqual(old ^ (old >> 1), new ^ (new >> 1))
        for body in (GRAY_BAD, 'if(en) begin ' + GRAY_BAD + ' end',
                     'if(rst) begin binary<=0; gray<=0; end else begin '
                     'if(en) begin ' + GRAY_BAD + ' end end'):
            source = GRAY_HEADER + 'always_ff @(posedge clk) begin ' + body + ' end\nendmodule'
            result = gray_check(source, GRAY_PROMPT, 'TopModule', ['sequential'])
            self.assertEqual(result.status, 'failed')
            self.assertEqual(result.evidence['diagnostic_code'], 'FODEX-STATIC-GRAY-OLD-BINARY-001')

    def test_gray_shared_next_temporary_and_correct_expression(self):
        prefix = GRAY_HEADER + 'logic [3:0] next_binary;\nalways_ff @(posedge clk) begin '
        bad = prefix + 'next_binary=binary+1; binary<=next_binary; gray<=binary^(binary>>1); end endmodule'
        self.assertEqual(gray_check(bad, GRAY_PROMPT, 'TopModule', ['sequential']).status, 'failed')
        good = bad.replace('gray<=binary^(binary>>1)', 'gray<=next_binary^(next_binary>>1)')
        self.assertNotRejected(gray_check(good, GRAY_PROMPT, 'TopModule', ['sequential']))

    def test_gray_inline_next_expression_is_not_sampled_old(self):
        body = 'binary<=binary+1; gray<=(binary+1)^((binary+1)>>1);'
        self.assertNotRejected(gray_check(GRAY_HEADER + 'always_ff @(posedge clk) begin '
                                         + body + ' end endmodule', GRAY_PROMPT,
                                         'TopModule', ['sequential']))

    def test_gray_disjoint_branches_overrides_and_hold_are_not_rejected(self):
        for body in (
                'if(en) begin binary<=binary+1; end else begin gray<=binary^(binary>>1); end',
                GRAY_BAD + ' gray<=(binary+1)^((binary+1)>>1);',
                'binary<=binary; gray<=binary^(binary>>1);',
                'binary=binary+1; gray<=binary^(binary>>1);',
                'if(en) begin if(!en) begin ' + GRAY_BAD + ' end end',
                'if(!clk) begin ' + GRAY_BAD + ' end',
                'if(binary==0) begin ' + GRAY_BAD + ' end',
                'gray<=binary^(binary>>1); binary<=0;',
                'if(en) begin ' + GRAY_BAD + ' end gray<=0;'):
            with self.subTest(body=body):
                self.assertNotRejected(gray_check(GRAY_HEADER + 'always_ff @(posedge clk) begin '
                                                 + body + ' end endmodule', GRAY_PROMPT,
                                                 'TopModule', ['sequential']))

    def test_unsigned_shift_direct_to_output(self):
        # For -128 at width 8, a one-place arithmetic shift yields 0xc0, not 0x40.
        self.assertNotEqual(0x80 >> 1, (-128 >> 1) & 255)
        for body in ('assign result=data>>>amount;',
                     'always_comb begin result=data>>>amount; end'):
            result = shift_check(SHIFT_HEADER + body + '\nendmodule', SHIFT_PROMPT,
                                 'TopModule', ['arithmetic_signedness'])
            self.assertEqual(result.status, 'failed')
            self.assertIn('$signed(data)', result.summary)

    def test_signed_shift_cast_alias_explicit_fill_and_dual_mode_are_not_rejected(self):
        for expression in ('$signed(data)>>>amount',
                           '{8{data[7]}} << (8-amount) | (data >> amount)',
                           '($signed(data))>>>amount'):
            with self.subTest(expression=expression):
                self.assertNotRejected(shift_check(SHIFT_HEADER + 'assign result=' + expression
                                                  + '; endmodule', SHIFT_PROMPT,
                                                  'TopModule', ['arithmetic_signedness']))
        self.assertNotRejected(shift_check(SHIFT_HEADER.replace('[7:0] data', 'signed [7:0] data')
                                          + 'assign result=data>>>amount; endmodule', SHIFT_PROMPT,
                                          'TopModule', ['arithmetic_signedness']))
        # A logical-only implementation still lacks the requested arithmetic mode.
        self.assertEqual(shift_check(SHIFT_HEADER + 'assign result=data>>>amount; endmodule',
                                    SHIFT_PROMPT + ' Also provide a logical right shift.',
                                    'TopModule', ['arithmetic_signedness']).status, 'failed')

    def test_requirement_and_feature_gates_do_not_accept_negation(self):
        cases = [(bcd_check, BCD_HEADER + 'assign result=bcd+1; assign carry=0; endmodule',
                  BCD_PROMPT, ['combinational']),
                 (gray_check, GRAY_HEADER + 'always_ff @(posedge clk) begin ' + GRAY_BAD
                  + ' end endmodule', GRAY_PROMPT, ['sequential']),
                 (shift_check, SHIFT_HEADER + 'assign result=data>>>amount; endmodule',
                  SHIFT_PROMPT, ['arithmetic_signedness'])]
        for check, source, prompt, features in cases:
            with self.subTest(check=check.__name__):
                self.assertIsNone(check(source, prompt, 'TopModule', []))
                self.assertIsNone(check(source, 'Implement a different operation.', 'TopModule', features))
                # Negate the actual contract clauses, not an unrelated sentence.
                negated = '. '.join('Do not ' + part for part in prompt.split('.'))
                self.assertIsNone(check(source, negated, 'TopModule', features))

    def test_zero_shift_branch_does_not_prove_bad_sign_fill(self):
        header = SHIFT_HEADER.replace('[2:0] amount', 'amount')
        source = (header + 'always_comb begin if(!amount) begin result=data>>>amount; '
                  'end else begin result=$signed(data)>>>amount; end end endmodule')
        self.assertNotRejected(shift_check(source, SHIFT_PROMPT, 'TopModule', ['arithmetic_signedness']))

    def test_deep_nesting_defers_without_crashing(self):
        source = (GRAY_HEADER + 'always_ff @(posedge clk) begin ' + 'if(en) begin ' * 100
                  + GRAY_BAD + ' end' * 100 + ' end endmodule')
        self.assertIsNone(gray_check(source, GRAY_PROMPT, 'TopModule', ['sequential']))

    def test_helpers_comments_and_original_location(self):
        source = ('module Helper;\nendmodule\n' + BCD_HEADER
                  + '// assign result=bcd+1;\nassign result=bcd+1; assign carry=0;\nendmodule')
        result = bcd_check(source, BCD_PROMPT, 'TopModule', ['combinational'])
        self.assertEqual(result.evidence['location']['line'], 5)
        self.assertNotRejected(bcd_check(source.replace('assign result=bcd+1; assign carry=0;',
                                                       'assign result=bcd; assign carry=0;'),
                                        BCD_PROMPT, 'TopModule', ['combinational']))

    def test_unsupported_scope_is_not_guessed(self):
        for prefix in ('function automatic logic f; f=0; endfunction\n',
                       'wire [7:0] other = bcd;\n',
                       'Helper u(bcd,result);\n',
                       'typedef logic [7:0] word_t;\n'):
            self.assertNotRejected(bcd_check(BCD_HEADER + prefix + 'always_comb begin '
                                            'result=bcd+1; carry=0; end endmodule',
                                            BCD_PROMPT, 'TopModule', ['combinational']))

    def test_slang_failure_unknown_and_unavailable_suppress_semantics(self):
        source = BCD_HEADER + 'assign result=bcd+1; assign carry=0; endmodule'
        for status in ('failed', 'unknown', 'unavailable'):
            tool = ToolResult(status, 'Source checker did not pass')
            self.assertEqual(review_semantics(source, BCD_PROMPT, 'TopModule',
                                             features=['combinational'], source_result=tool),
                             (('slang', tool),))

    def test_semantic_error_uses_existing_repair_projection(self):
        source = BCD_HEADER + 'assign result=bcd+1; assign carry=0; endmodule'
        passed = ToolResult('passed', 'Source checked')
        checks = review_semantics(source, BCD_PROMPT, 'TopModule', features=['combinational'],
                                 source_result=passed)
        observation = static_observation('attempt_001', 'c' * 64, passed, passed,
                                         semantic_results=checks, source=source)
        self.assertEqual(observation['status'], 'failed')
        self.assertFalse(observation['eligible_for_vivado'])
        primary = model_observation_view(observation)
        self.assertIn('BCD-BINARY-INCREMENT', str(primary))
        messages = build_messages(BCD_PROMPT, '', source, '', 20000,
                                  repair_response=True, observation=observation).messages
        self.assertIn('BCD-BINARY-INCREMENT', messages[-1]['content'])
        assert_numbered_source(self, messages[-1]['content'], source)


if __name__ == '__main__':
    unittest.main()
