"""Sequential budget behavior with a controlled clock and token counter."""
import json
import hashlib
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from agent.models.base import ModelError
from agent.run.events import Events
from agent.solver.runtime import Limits
from agent.verification.base import ToolResult
from tests.unit import test_runtime as fixture


class DynamicBudgetTests(unittest.TestCase):
    def solve(self, replies, outcomes, *, input_tokens=1000, code_tokens=2000,
              spent=0, usage=None, verify_spent=0, static_spent=0, warning=False,
              enable_thinking=True, diagnostic_outcomes=None, diagnostic_calls=None,
              diagnostic_spent=0, diagnostic_timeouts=None,
              log_spent=0,
              **limit_overrides):
        clock, requests = [100.0], []
        counter = SimpleNamespace(count=(Mock(side_effect=lambda _: input_tokens[min(len(requests), len(input_tokens) - 1)]) if isinstance(input_tokens, list)
                                         else Mock(return_value=input_tokens)),
                                  count_text=Mock(return_value=code_tokens),
                                  metadata={'safety_margin_tokens': 128})
        runtime, complete = fixture.Runtime, fixture.SequenceModel.complete

        def build(model, verifier, limits, **kwargs):
            model.enable_thinking = enable_thinking
            diagnose = kwargs.get('interface_diagnoser')
            if diagnose is not None:
                def timed_diagnose(*args, **options):
                    if diagnostic_timeouts is not None:
                        diagnostic_timeouts.append(options['timeout'])
                    self.assertGreaterEqual(options['timeout'], diagnostic_spent)
                    clock[0] += diagnostic_spent
                    return diagnose(*args, **options)
                kwargs['interface_diagnoser'] = timed_diagnose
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
        emit = Events.emit

        def timed_emit(events, tool, event, **fields):
            result = emit(events, tool, event, **fields)
            if tool == 'llm' and event == 'started':
                clock[0] += log_spent
            return result

        def check(path, **kwargs):
            clock[0] += static_spent
            return ToolResult('passed', 'compiler passed', False, {
                'tool': 'pyslang',
                'source_sha256': hashlib.sha256(path.read_bytes()).hexdigest(),
                'diagnostics': ([{'severity': 'warning', 'code': 'DiagCode(ConstantConversion)',
                                 'offset': 0, 'message': 'review this expression',
                                 'compiler_diagnostic': 'warning: review this expression\nassign y = a;'}]
                                if warning else [])})
        self.addCleanup(runner.doCleanups)
        limits = Limits(**{**dict(dynamic_budget=True, decode_tokens_per_s=35,
                                  model_context_tokens=32768, verification_reserve_s=71,
                                  verification_timeout_s=0, max_tokens=1), **limit_overrides})
        with patch.object(fixture, 'Runtime', side_effect=build), \
                patch.object(Events, 'emit', timed_emit), \
                patch.object(fixture.SequenceModel, 'complete', call), \
                patch('agent.solver.runtime.time.monotonic', side_effect=lambda: clock[0]):
            result, root, _, _, trace = runner.run_solve(
                replies, outcomes, limits=limits, allow_unverified=True,
                diagnostic_outcomes=diagnostic_outcomes, diagnostic_calls=diagnostic_calls,
                source_checker=check if static_spent or warning else None)
        return result, root, requests, trace, counter

    def test_first_call_uses_time_not_legacy_fixed_caps(self):
        result, _, requests, _, _ = self.solve(
            [fixture.GOOD], [ToolResult('passed', 'checked')],
            initial_thinking_budget=1, initial_timeout_s=1)
        self.assertEqual(requests, [dict(timeout=895, max_tokens=31640, thinking_budget=16384)])
        record = json.loads((Path(result['archive']) / 'calls/001.json').read_text())
        self.assertEqual(record['context_manifest']['generation_budget']['output_reserved_tokens'], 8192)
        state = json.loads((Path(result['archive']) / 'state/solve-state.json').read_text())
        self.assertIsNone(state['limits']['generation_budget']['max_output_tokens'])

    def test_call_timeout_deducts_logging_time(self):
        _, _, requests, _, _ = self.solve(
            [fixture.GOOD], [ToolResult('passed', 'checked')], log_spent=2)
        self.assertEqual(requests[0]['timeout'], 893)

    def test_no_call_when_logging_reaches_work_deadline(self):
        result, _, requests, trace, _ = self.solve([], [], log_spent=895)
        self.assertEqual(requests, [])
        self.assertEqual(result['stop_reason'], 'deadline')
        self.assertTrue(any(r.get('tool') == 'llm' and r.get('event') == 'skipped'
                            and r.get('reason') == 'deadline' for r in trace))

    def test_initial_context_budget_below_minimum_skips_call(self):
        for available in (0, 511, 1023):
            with self.subTest(available=available):
                result, _, requests, trace, _ = self.solve(
                    [], [], input_tokens=32768 - 128 - 8192 - available)
                self.assertEqual(requests, [])
                self.assertEqual(result['stop_reason'], 'thinking_budget_insufficient')
                self.assertFalse(any(r.get('tool') == 'llm' and r.get('event') == 'started'
                                     for r in trace))

    def test_initial_thinking_minimum_and_cap(self):
        for available, expected in ((1024, 1024), (1025, 1025), (16385, 16384)):
            with self.subTest(available=available):
                result, root, requests, _, _ = self.solve(
                    [fixture.GOOD], [ToolResult('passed', 'checked')],
                    input_tokens=32768 - 128 - 8192 - available)
                self.assertEqual(requests[0]['thinking_budget'], expected)
                self.assertEqual(requests[0]['max_tokens'], 8192 + available)
                self.assertEqual(root.read('solution.v'), fixture.GOOD)

    def test_repair_context_minimum_retains_candidate(self):
        for available in (1023, 1024):
            with self.subTest(available=available):
                result, root, requests, _, _ = self.solve(
                    [fixture.BAD, fixture.GOOD], [ToolResult('passed', 'checked')],
                    input_tokens=[1000, 32768 - 128 - 3012 - available])
                self.assertEqual(len(requests), 1 if available < 1024 else 2)
                if available < 1024:
                    self.assertEqual(result['stop_reason'], 'thinking_budget_insufficient')
                    self.assertEqual(result['selected_attempt'], 1)
                    self.assertEqual(root.read('solution.v'), fixture.BAD)
                else:
                    self.assertEqual(requests[1]['thinking_budget'], 1024)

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

    def test_low_time_skips_repair_and_keeps_complete_candidate(self):
        repaired = fixture.GOOD.replace('assign y = a', 'assign y = (a)')
        result, root, requests, _, _ = self.solve(
            [fixture.GOOD, repaired],
            [ToolResult('failed', 'ERROR: [Synth 8-1] invalid RTL', True),
             ToolResult('passed', 'checked')], spent=800)
        self.assertEqual(len(requests), 1)
        self.assertEqual(result['stop_reason'], 'repair_budget_exhausted')
        self.assertEqual(result['selected_attempt'], 1)
        self.assertEqual(root.read('solution.v'), fixture.GOOD)

    def test_format_retry_also_requires_time_for_answer_and_checks(self):
        result, _, requests, trace, _ = self.solve(['invalid response'], [], spent=800)
        self.assertEqual(len(requests), 1)
        self.assertEqual(result['stop_reason'], 'repair_budget_exhausted')
        self.assertEqual(sum(row.get('tool') == 'llm' and row.get('event') == 'started'
                             for row in trace), 1)

    def test_diagnostics_require_time_for_later_repair_and_checks(self):
        unsupported = fixture.GOOD.replace('input a', 'input bit a')
        for spent, expected in ((638, 1), (639, 0)):
            with self.subTest(spent=spent):
                diagnostics = []
                result, root, requests, _, _ = self.solve(
                    [unsupported], [], spent=spent,
                    diagnostic_outcomes=[ToolResult('unknown', 'interface unresolved')],
                    diagnostic_calls=diagnostics)
                # 70 diagnostic + (3012 + 1024) / 35 generation + 71 checks = 256.31.
                self.assertEqual(len(diagnostics), expected)
                self.assertEqual(len(requests), 1)
                self.assertEqual(root.read('solution.v'), unsupported)
                if not expected:
                    self.assertEqual(result['stop_reason'], 'repair_budget_exhausted')

    def test_diagnostic_can_exceed_estimate_and_reserves_followup(self):
        unsupported = fixture.GOOD.replace('input a', 'input bit a')
        for thinking in (True, False):
            with self.subTest(thinking=thinking):
                timeouts = []
                result, root, requests, _, _ = self.solve(
                    [unsupported, fixture.GOOD], [ToolResult('passed', 'checked')],
                    spent=500, diagnostic_spent=80, diagnostic_timeouts=timeouts,
                    enable_thinking=thinking,
                    diagnostic_outcomes=[ToolResult('failed', 'ERROR: [VRFC 10-1] invalid RTL', True)])
                reserve = (3012 + (1024 if thinking else 0)) / 35 + 71
                self.assertAlmostEqual(timeouts[0], 395 - reserve)
                self.assertEqual(len(requests), 2)
                self.assertEqual(requests[1]['timeout'], 315)
                if thinking:
                    # The 80-second observed check replaces the initial 71 seconds.
                    self.assertEqual(requests[1]['thinking_budget'], (315 - 80) * 35 - 3012)
                self.assertEqual(root.read('solution.v'), fixture.GOOD)
                self.assertEqual(result['stop_reason'], 'checks_passed')

    def test_repair_start_boundary_counts_submission_reserve_once(self):
        for spent, count in ((760, 2), (761, 1)):
            with self.subTest(spent=spent):
                result, _, requests, _, _ = self.solve(
                    [fixture.BAD, fixture.GOOD], [ToolResult('passed', 'checked')],
                    spent=spent, decode_tokens_per_s=50, code_tokens=1990,
                    prefill_allowance_s=4, enable_thinking=False)
                # 3000 tokens / 50 + 71 checks + 4 prefill = 135 seconds.
                self.assertEqual(len(requests), count)
                self.assertEqual(result['stop_reason'],
                                 'checks_passed' if count == 2 else 'repair_budget_exhausted')

    def test_repair_reserves_measured_verification_time(self):
        result, _, requests, _, _ = self.solve(
            [fixture.GOOD],
            [ToolResult('failed', 'ERROR: [Synth 8-1] invalid RTL', True)],
            spent=600, verify_spent=110)
        # 185 seconds remain: 3012 / 35 + 110 no longer fits.
        self.assertEqual(len(requests), 1)
        self.assertEqual(result['stop_reason'], 'repair_budget_exhausted')

    def test_repair_requires_time_for_minimum_thinking(self):
        result, root, requests, _, _ = self.solve(
            [fixture.BAD], [], spent=730)
        self.assertEqual(len(requests), 1)
        self.assertEqual(result['stop_reason'], 'repair_budget_exhausted')
        self.assertEqual(root.read('solution.v'), fixture.BAD)

    def test_measured_checks_include_static_time(self):
        result, _, requests, _, _ = self.solve(
            [fixture.GOOD],
            [ToolResult('failed', 'ERROR: [Synth 8-1] invalid RTL', True)],
            spent=618, verify_spent=90, static_spent=8)
        # 179 seconds remain: 3012 / 35 + (8 + 90) does not fit.
        self.assertEqual(len(requests), 1)
        self.assertEqual(result['stop_reason'], 'repair_budget_exhausted')

    def test_warning_review_skips_regeneration_and_retains_verified_parent(self):
        result, root, requests, _, _ = self.solve(
            [fixture.GOOD], [ToolResult('passed', 'checked')], spent=800, warning=True)
        self.assertEqual(len(requests), 1)
        self.assertEqual(result['stop_reason'], 'repair_budget_exhausted')
        self.assertEqual(result['selected_attempt'], 1)
        self.assertEqual(root.read('solution.v'), fixture.GOOD)

    def test_repair_model_failure_keeps_complete_candidate(self):
        result, root, requests, _, _ = self.solve(
            [fixture.GOOD, ModelError('timeout')],
            [ToolResult('failed', 'ERROR: [Synth 8-1] invalid RTL', True)])
        self.assertEqual(len(requests), 2)
        self.assertEqual(result['selected_attempt'], 1)
        self.assertEqual(root.read('solution.v'), fixture.GOOD)

    def test_initial_insufficient_time_does_not_send_zero_budget(self):
        result, _, requests, _, _ = self.solve([], [], deadline_s=60)
        self.assertEqual(requests, [])
        self.assertEqual(result['stop_reason'], 'thinking_budget_insufficient')

    def test_custom_minimum_controls_admission(self):
        result, _, requests, _, _ = self.solve(
            [], [], input_tokens=32768 - 128 - 8192 - 2047,
            min_thinking_budget_tokens=2048)
        self.assertEqual(requests, [])
        self.assertEqual(result['stop_reason'], 'thinking_budget_insufficient')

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
