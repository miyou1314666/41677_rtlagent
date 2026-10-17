"""Shared stateful guards: teammate additions with our evidence boundaries."""

import unittest
from agent.solver.stages import decompose_problem

from agent.tools.rtl import (check_mixed_output_drivers, check_retry_attempt_bound,
                             check_retry_latched_limits, check_transparent_latch_structure,
                             check_serial_transmitter_progress)
from agent.verification.rtl import review_semantics


FEATURES = ['retry_controller']
BOUND_PROMPT = 'Allow 1 + max_retries attempts. issued counts all attempts, including the initial attempt.'
BOUND_HEADER = ('module TopModule(input logic clk, start, input logic [2:0] max_retries, '
                'output logic [3:0] issued);\n')


def counter(comparison, name='issued'):
    return ((BOUND_HEADER + 'always_ff @(posedge clk) begin if(start) issued<=1; '
             'else if(' + comparison + ') issued<=issued+1; end endmodule').replace('issued', name))


class StatefulMergeTests(unittest.TestCase):
    def test_negated_latch_requirement_does_not_reject_clocked_register(self):
        source = ('module TopModule(input logic clk,d,output logic q);'
                  'always_ff @(posedge clk) q<=d; endmodule')
        for requirement in ('Do not use a transparent latch.',
                            'Never use a transparent latch.',
                            'Implement the register without a transparent latch.',
                            'No transparent latch is allowed.',
                            'Avoid a transparent latch.'):
            with self.subTest(requirement=requirement):
                prompt = 'On each rising edge of clk, q samples d. ' + requirement
                checks = dict(review_semantics(
                    source, prompt, 'TopModule',
                    features=decompose_problem(prompt, '')['retrieval_features']))
                self.assertNotIn('transparent_latch_structure', checks)
        # An independent affirmative requirement still activates the check.
        checks = dict(review_semantics(
            source, 'Do not use an edge-triggered flip-flop. Use a transparent latch.',
            'TopModule', features=['level_sensitive_storage']))
        self.assertEqual(checks['transparent_latch_structure'].status, 'failed')

    def test_parenthesized_next_state_commit_is_not_reported_missing(self):
        source = '''module TopModule(input logic clk,reset,output logic q);
logic state, next_state;
always_comb begin
  case(state)
    1'b0: next_state = 1'b1;
    default: next_state = 1'b0;
  endcase
end
always_ff @(posedge clk) begin
  if(reset) state <= 1'b0;
  else state <= NEXT_VALUE;
end
assign q = state;
endmodule'''
        prompt = 'On each rising edge of clk, reset clears q; otherwise q toggles.'
        for value in ('next_state', '(next_state)', '(( next_state ))',
                      '( /* retained state */\n(next_state) )', "1'(next_state)"):
            with self.subTest(value=value):
                checks = dict(review_semantics(
                    source.replace('NEXT_VALUE', value), prompt, 'TopModule',
                    features=['sequential', 'finite_state_machine']))
                self.assertEqual(checks['uncommitted_next_state'].status, 'passed')
        # Computing a next value without committing it must still be rejected.
        checks = dict(review_semantics(
            source.replace('NEXT_VALUE', 'state'), prompt, 'TopModule',
            features=['sequential', 'finite_state_machine']))
        self.assertEqual(checks['uncommitted_next_state'].status, 'failed')

        # A direct state transition need not use the computed next-state signal.
        for value in ('~state', "reset ? 1'b0 : ~state"):
            checks = dict(review_semantics(
                source.replace('NEXT_VALUE', value), prompt, 'TopModule',
                features=['sequential', 'finite_state_machine']))
            self.assertNotIn('uncommitted_next_state', checks)
        for update in ('state++;', '++state;', "state ^= 1'b1;", '{state} <= next_state;'):
            with self.subTest(update=update):
                checks = dict(review_semantics(
                    source.replace('state <= NEXT_VALUE;', update), prompt, 'TopModule',
                    features=['sequential', 'finite_state_machine']))
                self.assertNotIn('uncommitted_next_state', checks)

    def test_serial_launch_uses_the_final_assignment_on_each_path(self):
        prompt = ('Accepting start captures data and immediately presents data[0]. '
                  'While busy, present one captured bit per cycle in LSB-first order.')
        template = '''module TopModule(input logic clk,start,sel,
input logic [WIDTH:0] data,output logic tx,busy);
logic [WIDTH:0] captured;
always_ff @(posedge clk) begin
  if(start) begin captured <= data; busy <= 1; LAUNCH end
end
endmodule'''
        for width in (2, 8, 16):
            source = template.replace('WIDTH', str(width - 1))
            for launch in (
                    'tx <= captured[0]; tx <= data[0];',
                    'tx <= captured[0]; if(sel) tx <= data[0]; else tx <= data[0];',
                    'tx <= captured[0]; if(start) tx <= data[0];',
                    'if(sel) tx <= captured[0]; else tx <= data[0];'):
                # The final variant still has an independently reachable bad path.
                with self.subTest(width=width, launch=launch):
                    result = check_serial_transmitter_progress(
                        source.replace('LAUNCH', launch), prompt, 'TopModule')
                    self.assertEqual(result.status,
                                     'failed' if launch.startswith('if(sel)') else 'passed')
            for launch in ('tx <= captured[0];',
                           'tx <= data[0]; tx <= captured[0];',
                           'tx <= captured[0]; if(sel) tx <= data[0];'):
                with self.subTest(width=width, launch=launch):
                    result = check_serial_transmitter_progress(
                        source.replace('LAUNCH', launch), prompt, 'TopModule')
                    self.assertEqual(result.status, 'failed')
                    self.assertNotIn('eight', result.summary)
                    self.assertNotIn('bit 7', result.summary)

    def test_serial_complex_path_is_not_treated_as_proven_old_payload(self):
        source = '''module TopModule(input logic clk,start,sel,
input logic [1:0] data,output logic tx,busy);
logic [1:0] captured;
always_ff @(posedge clk) begin
  if(start) begin
    captured <= data; tx <= captured[0];
    case(sel) 1'b0:tx <= data[0]; default:tx <= data[0]; endcase
    busy <= 1;
  end
end
endmodule'''
        result = check_serial_transmitter_progress(
            source, 'Accepting start captures data and immediately presents data[0]. '
            'Use LSB-first order.', 'TopModule')
        self.assertNotEqual(result.status, 'failed')

    def test_serial_internal_condition_is_not_assumed_independently_reachable(self):
        source = '''module TopModule(input logic clk,start,
input logic [1:0] data,output logic tx,busy);
logic [1:0] captured;
wire sel;
assign sel = 1'b0;
always_ff @(posedge clk) begin
  if(start) begin
    captured <= data; busy <= 1;
    if(sel) tx <= captured[0]; else tx <= data[0];
  end
end
endmodule'''
        result = check_serial_transmitter_progress(
            source, 'Accepting start captures data and immediately presents data[0]. '
            'Use LSB-first order.', 'TopModule')
        self.assertNotEqual(result.status, 'failed')

    def test_latch_contract_does_not_prohibit_an_unrelated_register(self):
        source = ('module TopModule(input logic clk,gate,d,output logic q,registered_q);'
                  'always_latch begin if(gate) q<=d; end '
                  'always_ff @(posedge clk) begin registered_q<=q; end endmodule')
        result = check_transparent_latch_structure(source,
                 'q is a transparent latch; registered_q samples q on the rising clock edge.',
                 ['level_sensitive_storage'])
        self.assertIsNone(result)

    def test_internal_state_multiple_writers_is_rejected(self):
        code = ('module TopModule(input logic clk, d, output logic q);\nlogic state;\n'
                'always @(posedge clk) state<=d;\n'
                'always @* state=d;\nassign q=~state;\nendmodule')
        result = check_mixed_output_drivers(code, 'TopModule')
        self.assertEqual(result.status, 'failed')
        self.assertIn('internal signal `state`', result.summary)
        self.assertEqual(result.evidence['location']['line'], 4)
        self.assertNotIn('one `always_ff`', result.summary)

    def test_disjoint_bits_and_separate_state_are_not_conflicting_owners(self):
        for writes in (('state[0]<=d;', 'state[1]<=d;'), ('state<=d;', 'other<=d;')):
            code = ('module TopModule(input logic clk,d,output logic q);logic [1:0] state,other;'
                    'always @(posedge clk) begin ' + writes[0] + ' end '
                    'always @(posedge clk) begin ' + writes[1] + ' end assign q=^state;endmodule')
            self.assertEqual(check_mixed_output_drivers(code, 'TopModule').status, 'passed')

    def test_local_and_helper_names_do_not_create_internal_conflict(self):
        for extra in ('always_comb begin logic state; state=d; end',
                      ''):
            code = ('module Helper(input logic clk,d); logic state; '
                    'always @(posedge clk) state<=d; endmodule\n'
                    'module TopModule(input logic clk,d,output logic q);logic state;'
                    'always @(posedge clk) state<=d; ' + extra + ' assign q=state;endmodule')
            self.assertEqual(check_mixed_output_drivers(code, 'TopModule').status, 'passed')

    def test_retry_bounds_preserve_counter_meaning_and_both_valid_forms(self):
        for expression in ('issued <= max_retries', 'issued < max_retries + 1',
                           'issued < (1 + max_retries)'):
            self.assertIsNone(check_retry_attempt_bound(counter(expression), BOUND_PROMPT, FEATURES))
        for expression in ('issued <= max_retries + 1', 'issued <= (1 + max_retries)',
                           'issued < max_retries'):
            result = check_retry_attempt_bound(counter(expression), BOUND_PROMPT, FEATURES)
            self.assertEqual(result.status, 'failed')
            self.assertEqual(result.evidence['diagnostic_code'], 'FODEX-STATIC-RETRY-BOUND-001')
        # Independent boundary: with zero retries, one issued attempt exhausts the allowance.
        self.assertFalse(1 <= 0)
        self.assertTrue(1 <= 1 + 0)

    def test_bound_does_not_depend_on_counter_spelling(self):
        result = check_retry_attempt_bound(counter('issued <= (max_retries + 1)', 'n'),
                                           BOUND_PROMPT.replace('issued', 'n'), FEATURES)
        self.assertEqual(result.status, 'failed')
        self.assertIn('`n`', result.summary)

    def test_zero_based_and_negated_counter_roles_are_not_reinterpreted(self):
        source = counter('issued <= max_retries+1')
        for prompt in ('Allow 1 + max_retries attempts. issued counts retries only.',
                       'Allow 1 + max_retries attempts. issued does not count all attempts.'):
            self.assertIsNone(check_retry_attempt_bound(source, prompt, FEATURES))
        self.assertIsNone(check_retry_attempt_bound(source.replace('issued<=1;', 'issued<=0;'),
                                                   BOUND_PROMPT, FEATURES))

    def test_comparisons_outside_the_increment_branch_do_not_reject(self):
        source = counter('issued <= max_retries+1').replace('issued<=issued+1;', 'issued<=0;')
        self.assertIsNone(check_retry_attempt_bound(source, BOUND_PROMPT, FEATURES))
        for condition in ('!(issued <= max_retries+1)', 'issued <= max_retries+1 && start',
                          'issued <= max_retries+2'):
            self.assertIsNone(check_retry_attempt_bound(counter(condition), BOUND_PROMPT, FEATURES))

    def test_an_additional_bound_or_overwrite_prevents_extra_retry_claim(self):
        code = counter('issued <= max_retries+1')
        guarded = code.replace('else if(issued', 'else if(issued<=max_retries) if(issued')
        overwritten = code.replace('issued<=issued+1;', 'begin issued<=issued+1; issued<=1; end')
        for source in (guarded, overwritten):
            self.assertIsNone(check_retry_attempt_bound(source, BOUND_PROMPT, FEATURES))

    def test_sample_only_the_limit_requested_by_the_task(self):
        header = ('module TopModule(input logic clk,start,input logic [2:0] max_retries,timeout_limit,'
                  'output logic busy); logic [2:0] saved; ')
        for source in ('max_retries', 'timeout_limit'):
            prompt = 'Accepted start latches `' + source + '` for this transaction.'
            good = header + f'always @(posedge clk) begin if(start) saved<={source}; end endmodule'
            self.assertEqual(check_retry_latched_limits(good, prompt, FEATURES).status, 'passed')
            bad = good.replace('saved<=' + source, 'saved<=0')
            result = check_retry_latched_limits(bad, prompt, FEATURES)
            self.assertEqual(result.status, 'failed')
            self.assertIn('`' + source + '`', result.summary)
            other = 'timeout_limit' if source == 'max_retries' else 'max_retries'
            self.assertNotIn('`' + other + '`', result.summary)

    def test_negated_sampling_does_not_create_a_requirement(self):
        for prompt in ('Do not latch max_retries.', 'Never latch timeout_limit.',
                       'Accepted start does not latch both limits.'):
            self.assertIsNone(check_retry_latched_limits('', prompt, FEATURES))

    def test_mixed_sampled_and_live_limits_retain_task_policy(self):
        code = ('module TopModule(input logic clk,start,input logic [2:0] max_retries,timeout_limit,'
                'output logic busy); logic [2:0] saved; always @(posedge clk) begin '
                'if(start) saved<=max_retries; if(timeout_limit==0) begin busy<=0; end end endmodule')
        prompt = 'Accepted start latches max_retries. Do not latch timeout_limit; use its live value.'
        self.assertEqual(check_retry_latched_limits(code, prompt, FEATURES).status, 'passed')

    def test_existing_gate_route_is_used(self):
        results = dict(review_semantics(counter('issued <= max_retries+1'), BOUND_PROMPT,
                                        'TopModule', features=FEATURES))
        self.assertEqual(results['retry_attempt_bound'].status, 'failed')
        self.assertEqual(sum(result.status == 'failed' for result in results.values()), 1)

    def test_encoded_or_aliased_capture_is_not_reported_absent(self):
        header = ('module TopModule(input logic clk,start,input logic [2:0] max_retries,'
                  'output logic [3:0] saved); ')
        for declaration, expression in (('', "{1'b0,max_retries}+1'b1"),
                                         ('wire [2:0] incoming; assign incoming=max_retries;', 'incoming')):
            source = (header + declaration + 'always @(posedge clk) begin '
                      'if(start) saved<=' + expression + '; end endmodule')
            result = check_retry_latched_limits(source,
                     'Accepted start latches max_retries for this transaction.', FEATURES)
            self.assertEqual(result.status, 'passed')

    def test_live_start_validation_is_not_active_transaction_bypass(self):
        source = ('module TopModule(input logic clk,start,input logic [2:0] max_retries,'
                  'output logic busy); logic [2:0] saved; always @(posedge clk) begin '
                  'if(start) begin saved<=max_retries; if(max_retries==0) begin busy<=1; end '
                  'end end endmodule')
        result = check_retry_latched_limits(source,
                 'Accepted start latches max_retries for this transaction.', FEATURES)
        self.assertEqual(result.status, 'passed')

    def test_counter_spelling_does_not_define_initial_attempt_count(self):
        # This counter counts consumed retries from zero, so < R is correct.
        source = ('module TopModule(input logic clk,start,input logic [2:0] max_retries,'
                  'output logic [2:0] retry_count); always @(posedge clk) begin '
                  'if(start) retry_count<=0; else if(retry_count<max_retries) '
                  'retry_count<=retry_count+1; end endmodule')
        result = check_retry_attempt_bound(source, 'Allow 1 + max_retries attempts.', FEATURES)
        self.assertEqual(result.status, 'passed')
        self.assertTrue(result.evidence['advisory'])
        self.assertFalse(result.retryable)


if __name__ == '__main__':
    unittest.main()
