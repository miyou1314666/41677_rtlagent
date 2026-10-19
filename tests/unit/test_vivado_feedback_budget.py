"""Vivado feedback preserves distinct evidence and makes budget omissions visible."""

import json
import unittest

from agent.context.prompts import build_messages
from agent.solver.stages import verification_observation
from agent.tools.types import ToolResult
from agent.tools.vivado.candidate import diagnostic_record


class VivadoFeedbackBudgetTests(unittest.TestCase):
    source = 'module TopModule; endmodule\n'

    def bundle(self, messages, max_chars=10000, **kwargs):
        primary = 'ERROR: [VRFC 10-1] primary failure'
        diagnostic = diagnostic_record(primary, stage='compile')
        diagnostic['classification'] = {
            'category': 'rtl', 'execution_state': 'completed',
            'issues': [{'owner': 'candidate', 'kind': 'rtl_diagnostic',
                        **diagnostic_record(message, stage='compile')['primary']}
                       for message in messages]}
        result = ToolResult('failed', primary, True, evidence={'report': {
            'diagnostic': diagnostic, 'stages': [{'name': 'compile', 'success': False}]}})
        observation = verification_observation('attempt_001', 'a' * 64, result)
        return build_messages('Implement TopModule.', '', self.source, primary, max_chars,
                              repair_response=True, observation=observation, **kwargs)

    def payload(self, bundle):
        content = bundle.messages[-1]['content']
        return json.JSONDecoder().raw_decode(content.split(
            '(data; may include consequences of the primary error):\n', 1)[1])[0]

    def test_unknown_codes_and_distinct_objects_survive_exact_deduplication(self):
        first = 'ERROR: [VRFC 99-98765] unfamiliar issue at net_A'
        second = first.replace('net_A', 'net_a')
        bundle = self.bundle([first, first, second])
        payload = self.payload(bundle)
        self.assertEqual(len(payload['diagnostics']), 2)
        self.assertEqual(payload['omitted'], 0)
        content = bundle.messages[-1]['content']
        self.assertEqual(content.count('unfamiliar issue at net_A'), 1)
        self.assertEqual(content.count('unfamiliar issue at net_a'), 1)

    def test_all_supplements_dropped_still_reports_omissions_with_output_reserve(self):
        messages = ['ERROR: [VRFC 99-98765] secondary_' + str(i) + ' ' + 'detail ' * 50
                    for i in range(10)]
        base = self.bundle([])
        budget = sum(len(message['content']) for message in base.messages) + 220
        bundle = self.bundle(messages, budget, model_context_tokens=12000,
                             reserved_output_tokens=2000)
        self.assertEqual(self.payload(bundle), {'diagnostics': [], 'omitted': 10})
        self.assertIn(self.source, bundle.messages[-1]['content'])
        self.assertIn('primary failure', bundle.messages[-1]['content'])
        self.assertLessEqual(sum(len(message['content']) for message in bundle.messages), budget)
        self.assertEqual(bundle.manifest['packing']['additional_diagnostics_omitted'], 10)
        self.assertEqual(bundle.manifest['reserved_output_tokens'], 2000)
        self.assertLessEqual(bundle.manifest['estimated_input_tokens'] + 2000, 12000)


if __name__ == '__main__':
    unittest.main()
