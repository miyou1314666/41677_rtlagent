"""Sequential budget behavior with a controlled clock and token counter."""
import json
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from agent.models.base import ModelError
from agent.solver.runtime import Limits
from agent.verification.base import ToolResult
from tests.unit import test_runtime as fixture


class DynamicBudgetTests(unittest.TestCase):
    def solve(self, replies, outcomes, *, input_tokens=1000, code_tokens=2000,
              spent=0, usage=None, verify_spent=0, enable_thinking=True, **limit_overrides):
        clock, requests = [100.0], []
        counter = SimpleNamespace(count=Mock(return_value=input_tokens),
                                  count_text=Mock(return_value=code_tokens),
                                  metadata={'safety_margin_tokens': 128})
        runtime, complete = fixture.Runtime, fixture.SequenceModel.complete

        def build(model, verifier, limits, **kwargs):
            model.enable_thinking = enable_thinking
            def verify(*vargs, **vkwargs):
                self.assertGreaterEqual(vkwargs['timeout'], verify_spent)
                self.assertLessEqual(vkwargs['timeout'], 995 - clock[0])
                clock[0] += verify_spent
                return verifier(*vargs, **vkwargs)
            return runtime(model, verify, limits, **kwargs, token_counter=counter)

        def call(model, messages, **kwargs):
            requests.append(kwargs)
            index = len(requests) - 1
            elapsed = spent[index] if isinstance(spent, list) else spent if index == 0 else 0
            self.assertLessEqual(elapsed, kwargs['timeout'])
            self.assertLessEqual(kwargs['timeout'], 995 - clock[0])
            clock[0] += elapsed
            return replace(complete(model, messages, **kwargs),
                           tokens_out=usage[index] if isinstance(usage, list) else usage)

        runner = fixture.RuntimeTests()
        self.addCleanup(runner.doCleanups)
        limits = Limits(**{**dict(dynamic_budget=True, decode_tokens_per_s=35,
                                  model_context_tokens=32768, verification_reserve_s=71,
                                  verification_timeout_s=0, max_tokens=1), **limit_overrides})
        with patch.object(fixture, 'Runtime', side_effect=build), \
                patch.object(fixture.SequenceModel, 'complete', call), \
                patch('agent.solver.runtime.time.monotonic', side_effect=lambda: clock[0]):
            result, root, _, _, trace = runner.run_solve(
                replies, outcomes, limits=limits, allow_unverified=True)
        return result, root, requests, trace, counter

    def test_first_call_uses_time_not_legacy_fixed_caps(self):
        result, _, requests, _, _ = self.solve(
            [fixture.GOOD], [ToolResult('passed', 'checked')],
            initial_thinking_budget=1, initial_timeout_s=1)
        self.assertEqual(requests, [dict(timeout=895, max_tokens=31640, thinking_budget=16384)])
        record = json.loads((Path(result['archive']) / 'calls/001.json').read_text())
        self.assertEqual(record['context_manifest']['generation_budget']['output_reserved_tokens'], 8192)

    def test_context_can_limit_thinking_to_zero_without_cutting_answer(self):
        _, _, requests, _, _ = self.solve(
            [fixture.GOOD], [ToolResult('passed', 'checked')], input_tokens=24448)
        self.assertEqual(requests[0]['max_tokens'], 8192)
        self.assertEqual(requests[0]['thinking_budget'], 0)

    def test_thinking_threshold_preserves_generation_and_submission(self):
        for available, expected in ((0, 0), (1, 0), (511, 0), (512, 512),
                                    (513, 513), (16384, 16384), (16385, 16384)):
            with self.subTest(available=available):
                result, root, requests, _, _ = self.solve(
                    [fixture.GOOD], [ToolResult('passed', 'checked')],
                    input_tokens=32768 - 128 - 8192 - available)
                self.assertEqual(requests[0]['thinking_budget'], expected)
                self.assertEqual(requests[0]['max_tokens'], 8192 + available)
                self.assertEqual(requests[0]['timeout'], 895)
                self.assertEqual(root.read('solution.v'), fixture.GOOD)
                self.assertEqual(result['stop_reason'], 'checks_passed')

    def test_repair_thinking_cap_and_threshold(self):
        for available, expected in ((511, 0), (512, 512), (16385, 16384)):
            with self.subTest(available=available):
                result, root, requests, _, _ = self.solve(
                    [fixture.BAD, fixture.GOOD], [ToolResult('passed', 'checked')],
                    input_tokens=32768 - 128 - 3012 - available)
                self.assertEqual(requests[1]['thinking_budget'], expected)
                self.assertEqual(requests[1]['max_tokens'], 3012 + available)
                self.assertEqual(root.read('solution.v'), fixture.GOOD)
                self.assertEqual(result['stop_reason'], 'checks_passed')

    def test_thinking_off_omits_budget_in_initial_and_repair_calls(self):
        result, _, requests, _, _ = self.solve(
            [fixture.BAD, fixture.GOOD], [ToolResult('passed', 'checked')],
            enable_thinking=False, spent=500)
        self.assertEqual(requests, [dict(timeout=895, max_tokens=31640),
                                    dict(timeout=395, max_tokens=31640)])
        self.assertEqual(result['stop_reason'], 'checks_passed')
        for number in (1, 2):
            record = json.loads((Path(result['archive']) / f'calls/{number:03d}.json').read_text())
            self.assertIsNone(record['context_manifest']['generation_budget']['thinking_budget'])

    def test_thinking_off_keeps_low_time_call_and_context_limit(self):
        result, _, requests, _, _ = self.solve(
            [fixture.GOOD], [ToolResult('passed', 'checked')],
            enable_thinking=False, input_tokens=30000, deadline_s=60)
        self.assertEqual(requests, [dict(timeout=55, max_tokens=2640)])
        self.assertEqual(result['stop_reason'], 'checks_passed')

    def test_context_below_answer_estimate_still_calls_without_thinking(self):
        result, _, requests, _, _ = self.solve(
            [fixture.GOOD], [ToolResult('passed', 'checked')], input_tokens=30000)
        self.assertEqual(requests[0]['max_tokens'], 2640)
        self.assertEqual(requests[0]['thinking_budget'], 0)
        self.assertEqual(result['stop_reason'], 'checks_passed')

    def test_no_context_space_does_not_call_model(self):
        result, _, requests, _, _ = self.solve([], [], input_tokens=32768)
        self.assertEqual(requests, [])
        self.assertEqual(result['stop_reason'], 'context_limit')

    def test_repair_uses_current_source_and_remaining_time(self):
        result, _, requests, _, counter = self.solve(
            [fixture.BAD, fixture.GOOD], [ToolResult('passed', 'checked')], spent=500)
        self.assertEqual(result['stop_reason'], 'checks_passed')
        self.assertEqual(requests[1], dict(timeout=395, max_tokens=31640, thinking_budget=8328))
        counter.count_text.assert_called_once_with(fixture.BAD)

    def test_low_time_estimate_allows_repair_without_thinking(self):
        repaired = fixture.GOOD.replace('assign y = a', 'assign y = (a)')
        result, root, requests, _, _ = self.solve(
            [fixture.GOOD, repaired],
            [ToolResult('failed', 'ERROR: [Synth 8-1] invalid RTL', True),
             ToolResult('passed', 'checked')], spent=800)
        self.assertEqual(len(requests), 2)
        self.assertEqual(requests[1], dict(timeout=95, max_tokens=31640, thinking_budget=0))
        self.assertEqual(result['selected_attempt'], 2)
        self.assertEqual(root.read('solution.v'), repaired)

    def test_repair_model_failure_keeps_complete_candidate(self):
        result, root, requests, _, _ = self.solve(
            [fixture.GOOD, ModelError('timeout')],
            [ToolResult('failed', 'ERROR: [Synth 8-1] invalid RTL', True)])
        self.assertEqual(len(requests), 2)
        self.assertEqual(result['selected_attempt'], 1)
        self.assertEqual(root.read('solution.v'), fixture.GOOD)

    def test_less_time_than_check_estimate_still_calls_without_thinking(self):
        result, _, requests, _, _ = self.solve(
            [fixture.GOOD], [ToolResult('passed', 'checked')], deadline_s=60)
        self.assertEqual(requests[0], dict(timeout=55, max_tokens=31640, thinking_budget=0))
        self.assertEqual(result['stop_reason'], 'checks_passed')

    def test_repair_budget_uses_reported_total_tokens_and_call_time(self):
        for usage, expected in ((10000, 6480), (20000, 12960)):
            with self.subTest(usage=usage):
                result, _, requests, _, _ = self.solve(
                    [fixture.BAD, fixture.GOOD], [ToolResult('passed', 'checked')],
                    spent=500, usage=usage)
                self.assertEqual(requests[1]['max_tokens'], 31640)
                self.assertEqual(requests[1]['thinking_budget'], expected - 3012)
                record = json.loads((Path(result['archive']) / 'calls/002.json').read_text())
                self.assertEqual(record['context_manifest']['generation_budget']['decode_tokens_per_s'],
                                 usage / 500)

    def test_verification_can_exceed_estimate_within_remaining_time(self):
        result, _, _, _, _ = self.solve(
            [fixture.GOOD], [ToolResult('passed', 'checked')], spent=500, verify_spent=90)
        self.assertEqual(result['stop_reason'], 'checks_passed')

    def test_truncated_repair_keeps_previous_complete_candidate(self):
        result, root, _, _, _ = self.solve(
            [fixture.GOOD, fixture.Completion('module TopModule(', 'test-model', 'length')],
            [ToolResult('failed', 'ERROR: [Synth 8-1] invalid RTL', True)])
        self.assertEqual(result['stop_reason'], 'incomplete_generation')
        self.assertEqual(result['selected_attempt'], 1)
        self.assertEqual(root.read('solution.v'), fixture.GOOD)

    def test_third_call_uses_cumulative_usage_and_time(self):
        result, _, requests, _, _ = self.solve(
            ['invalid response', fixture.BAD, fixture.GOOD],
            [ToolResult('passed', 'checked')], spent=[200, 100, 10],
            usage=[8000, 1000, None])
        # (8000 + 1000) / (200 + 100) = 30 tokens/s, 524 seconds left for generation.
        self.assertEqual(requests[2]['max_tokens'], 31640)
        self.assertEqual(requests[2]['thinking_budget'], 15720 - 3012)
        record = json.loads((Path(result['archive']) / 'calls/003.json').read_text())
        self.assertEqual(record['context_manifest']['generation_budget']['decode_tokens_per_s'], 30)

    def test_generation_can_cross_check_reserve_without_increasing_token_budget(self):
        result, root, requests, _, _ = self.solve(
            [fixture.GOOD], [ToolResult('passed', 'checked')], spent=850, verify_spent=40)
        self.assertEqual(requests[0], dict(timeout=895, max_tokens=31640, thinking_budget=16384))
        self.assertEqual(result['stop_reason'], 'checks_passed')
        self.assertEqual(root.read('solution.v'), fixture.GOOD)
        record = json.loads((Path(result['archive']) / 'calls/001.json').read_text())
        self.assertEqual(record['context_manifest']['generation_budget']['estimated_generation_s'], 824)

    def test_repair_can_cross_its_estimate_and_keep_submission_reserve(self):
        result, _, requests, _, _ = self.solve(
            [fixture.BAD, fixture.GOOD], [ToolResult('passed', 'checked')],
            spent=[500, 350], verify_spent=40)
        self.assertEqual(requests[1], dict(timeout=395, max_tokens=31640, thinking_budget=8328))
        self.assertEqual(result['stop_reason'], 'checks_passed')
