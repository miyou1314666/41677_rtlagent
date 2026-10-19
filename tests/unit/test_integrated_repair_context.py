"""Integrated semantic evidence reaches the existing repair prompt in both arms."""

import hashlib
import unittest

from agent.context.prompts import build_messages
from agent.context.runtime_skills import RuntimeSkillCatalog
from agent.solver.stages import static_observation
from agent.tools.rtl import check_mixed_output_drivers, check_retry_attempt_bound
from agent.tools.types import ToolResult


class IntegratedRepairContextTests(unittest.TestCase):
    def bundles(self, source, prompt, results):
        observation = static_observation(
            'attempt_001', hashlib.sha256(source.encode()).hexdigest(),
            ToolResult('passed', 'Source supported'), None,
            semantic_results=results, source=source)
        for enabled in (False, True):
            with self.subTest(skills=enabled):
                instructions = (RuntimeSkillCatalog().load(
                    'rtl-candidate-repair').model_instructions if enabled else '')
                bundle = build_messages(
                    prompt, '', source, '', 12000,
                    stage_instructions=instructions, observation=observation,
                    repair_response=True, repair_full_source=True)
                content = '\n'.join(message['content'] for message in bundle.messages)
                self.assertIn(source, content)
                self.assertIn(prompt, content)
                self.assertLessEqual(bundle.manifest['total_chars'], 12000)
                yield observation, content

    def test_independent_failures_keep_signal_and_counterexample(self):
        prompt = ('Allow 1 + max_retries attempts. issued counts all attempts, '
                  'including the initial attempt. q follows state.')
        source = (
            'module TopModule(input logic clk,start,d,input logic [2:0] max_retries,'
            'output logic [3:0] issued,output logic q); logic state;'
            'always @(posedge clk) begin if(start) issued<=1; '
            'else if(issued<=max_retries+1) issued<=issued+1; state<=d; end '
            'always @* state=d; assign q=state; endmodule')
        results = [('mixed', check_mixed_output_drivers(source, 'TopModule')),
                   ('retry', check_retry_attempt_bound(source, prompt, ['retry_controller']))]
        self.assertTrue(all(result.status == 'failed' for _, result in results))
        for observation, content in self.bundles(source, prompt, results):
            self.assertEqual(observation['status'], 'failed')
            for _, result in results:
                self.assertIn(result.evidence['diagnostic_code'], content)
            self.assertIn('state', content)
            self.assertIn('issued', content)
            self.assertIn('Additional independently proven static failures', content)
            self.assertIn('Return ONLY one complete verilog code fence', content)

    def test_advisory_does_not_become_a_repair_alongside_real_failure(self):
        prompt = 'Allow 1 + max_retries attempts.'
        source = (
            'module TopModule(input logic clk,start,d,input logic [2:0] max_retries,'
            'output logic [2:0] retry_count,output logic q); logic state;'
            'always @(posedge clk) begin if(start) retry_count<=0; '
            'else if(retry_count<max_retries) retry_count<=retry_count+1; state<=d; end '
            'always @* state=d; assign q=state; endmodule')
        hint = check_retry_attempt_bound(source, prompt, ['retry_controller'])
        failure = check_mixed_output_drivers(source, 'TopModule')
        self.assertEqual(hint.status, 'passed')
        self.assertTrue(hint.evidence['advisory'])
        for observation, content in self.bundles(
                source, prompt, [('retry_hint', hint), ('mixed', failure)]):
            self.assertEqual(observation['status'], 'failed')
            self.assertIn(failure.evidence['diagnostic_code'], content)
            self.assertNotIn(hint.evidence['diagnostic_code'], content)
            self.assertNotIn(hint.summary, content)

    def test_advisory_alone_keeps_candidate_eligible(self):
        source = ('module TopModule(input logic clk,start,input logic [2:0] max_retries,'
                  'output logic [2:0] retry_count); always @(posedge clk) begin '
                  'if(start) retry_count<=0; else if(retry_count<max_retries) '
                  'retry_count<=retry_count+1; end endmodule')
        hint = check_retry_attempt_bound(source, 'Allow 1 + max_retries attempts.',
                                         ['retry_controller'])
        observation = static_observation(
            'attempt_001', hashlib.sha256(source.encode()).hexdigest(),
            ToolResult('passed', 'Source supported'), None,
            semantic_results=[('retry_hint', hint)], source=source)
        self.assertEqual(observation['status'], 'passed')
        self.assertTrue(observation['eligible_for_vivado'])
        self.assertFalse(observation['cause']['actionable'])


if __name__ == '__main__':
    unittest.main()
