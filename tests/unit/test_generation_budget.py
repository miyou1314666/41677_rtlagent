"""Deterministic generation budget tests; no provider or real tool calls."""

import os
from dataclasses import replace
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from agent.config import limits_from_env
from agent.models.base import Completion
from agent.run.context_metrics import ContextBudgetExceeded
from agent.run.events import Events
from agent.context.prompts import build_messages
from agent.solver.runtime import Limits
from agent.verification.base import ToolResult
from tests.unit import test_runtime as fixture


def fixture_context_headroom(messages):
    """Independent byte-fallback oracle for this tokenizer-free fixture."""
    return 32768 - sum(len(message['content'].encode('utf-8')) + 128
                       for message in messages)


class GenerationBudgetTests(unittest.TestCase):
    def test_context_assembly_time_does_not_extend_model_phase(self):
        clock, requests = [100.0], []
        complete = fixture.SequenceModel.complete

        def assemble(*args, **kwargs):
            bundle = build_messages(*args, **kwargs)
            clock[0] += 10
            return bundle

        def call(model, messages, **kwargs):
            requests.append(kwargs['timeout'])
            return replace(complete(model, messages, **kwargs), tokens_out=None)

        runner = fixture.RuntimeTests()
        self.addCleanup(runner.doCleanups)
        with patch('agent.solver.runtime.time.monotonic', side_effect=lambda: clock[0]), \
                patch('agent.solver.runtime.build_messages', side_effect=assemble), \
                patch.object(fixture.SequenceModel, 'complete', call):
            runner.run_solve([fixture.GOOD], [ToolResult('passed', 'checked')],
                             limits=Limits(initial_timeout_s=100))
        self.assertEqual(requests, [90])

    def test_default_first_generation_can_finish_after_540_without_restarting(self):
        clock, requests = [100.0], []
        complete = fixture.SequenceModel.complete

        def call(model, messages, **kwargs):
            requests.append(kwargs)
            clock[0] += 600
            return replace(complete(model, messages, **kwargs), tokens_out=None)

        runner = fixture.RuntimeTests()
        self.addCleanup(runner.doCleanups)
        with patch.dict(os.environ, {}, clear=True), \
                patch('agent.solver.runtime.time.monotonic', side_effect=lambda: clock[0]), \
                patch.object(fixture.SequenceModel, 'complete', call):
            result, _, model, checks, _ = runner.run_solve(
                [fixture.GOOD], [ToolResult('passed', 'checked')], limits=limits_from_env())
        self.assertEqual(len(requests), 1)
        self.assertEqual(requests[0]['timeout'], 895)
        self.assertEqual(requests[0]['max_tokens'], fixture_context_headroom(model.contexts[0]))
        self.assertEqual(requests[0]['thinking_budget'], 16384)
        self.assertEqual(checks, [fixture.GOOD])
        self.assertEqual(result['stop_reason'], 'checks_passed')

    def test_model_context_is_enforced_before_call_with_output_headroom(self):
        runner = fixture.RuntimeTests()
        self.addCleanup(runner.doCleanups)
        requests = []
        complete = fixture.SequenceModel.complete

        def call(model, messages, **kwargs):
            estimated_input = sum(len(m['content'].encode('utf-8')) + 128 for m in messages)
            requests.append((estimated_input, kwargs['max_tokens']))
            return replace(complete(model, messages, **kwargs), tokens_out=None)

        with patch.object(fixture.SequenceModel, 'complete', call):
            result, _, _, _, _ = runner.run_solve(
                [fixture.GOOD], [ToolResult('passed', 'checked')],
                prompt=fixture.PROMPT + '\n' + 'Requirement context. ' * 800,
                limits=Limits(model_context_tokens=32768))
        self.assertEqual(result['stop_reason'], 'checks_passed')
        self.assertEqual(len(requests), 1)
        self.assertGreater(requests[0][1], 0)
        self.assertLessEqual(sum(requests[0]), 32768)

    def test_model_context_overflow_stops_before_api(self):
        runner = fixture.RuntimeTests()
        self.addCleanup(runner.doCleanups)
        result, _, model, _, trace = runner.run_solve(
            [], [], prompt=fixture.PROMPT + 'x' * 32768,
            limits=Limits(model_context_tokens=32768))
        self.assertEqual(result['stop_reason'], 'context_limit')
        self.assertEqual(model.contexts, [])
        self.assertTrue(any(row['tool'] == 'llm_context' and row['event'] == 'rejected'
                            for row in trace))

    def test_dynamic_profile_bounds_first_generation_repair_and_verification(self):
        clock = [100.0]
        requests = []
        complete = fixture.SequenceModel.complete

        def call(model, messages, **kwargs):
            requests.append(kwargs)
            clock[0] += 500 if len(requests) == 1 else 20
            return replace(complete(model, messages, **kwargs), tokens_out=None)

        runner = fixture.RuntimeTests()
        self.addCleanup(runner.doCleanups)
        with patch.dict(os.environ, {}, clear=True), \
                patch('agent.solver.runtime.time.monotonic', side_effect=lambda: clock[0]), \
                patch.object(fixture.SequenceModel, 'complete', call):
            limits = limits_from_env()
            result, root, model, _, trace = runner.run_solve(
                [fixture.BAD, fixture.GOOD], [ToolResult('passed', 'checked')], limits=limits)
        self.assertEqual([r['timeout'] for r in requests], [895, 395])
        for number, request in enumerate(requests, 1):
            record = json.loads((Path(result['archive']) / f'calls/{number:03d}.json').read_text())
            self.assertEqual(request['max_tokens'],
                             32768 - record['context_manifest']['estimated_input_tokens'])
        self.assertEqual(record['context_manifest']['generation_budget']['estimated_generation_tokens'], (395 - 71) * 50)
        self.assertEqual(result['stop_reason'], 'checks_passed')
        first = json.loads((Path(result['archive']) / 'calls/001.json').read_text())
        first_headroom = fixture_context_headroom(model.contexts[0])
        self.assertEqual(first['max_tokens'], first_headroom)
        plan = json.loads((Path(result['archive']) /
                           'attempts/attempt_002/verification-plan.json').read_text())
        self.assertEqual(plan['total_timeout'], 375)
        self.assertEqual(next(row['max_tokens'] for row in trace
                              if row['tool'] == 'llm' and row['event'] == 'result'), first_headroom)

    def test_initial_format_retries_share_the_same_phase_deadline(self):
        clock = [100.0]
        requests = []
        complete = fixture.SequenceModel.complete

        def call(model, messages, **kwargs):
            requests.append(kwargs)
            clock[0] += 500 if len(requests) == 1 else 1
            return replace(complete(model, messages, **kwargs), tokens_out=None)

        runner = fixture.RuntimeTests()
        self.addCleanup(runner.doCleanups)
        with patch.dict(os.environ, {}, clear=True), \
                patch('agent.solver.runtime.time.monotonic', side_effect=lambda: clock[0]), \
                patch.object(fixture.SequenceModel, 'complete', call):
            result, _, _, _, _ = runner.run_solve(
                ['not a candidate', fixture.GOOD], [ToolResult('passed', 'checked')],
                limits=limits_from_env())
        self.assertEqual([r['timeout'] for r in requests], [895, 395])
        for number, request in enumerate(requests, 1):
            record = json.loads((Path(result['archive']) / f'calls/{number:03d}.json').read_text())
            self.assertEqual(request['max_tokens'],
                             32768 - record['context_manifest']['estimated_input_tokens'])
        self.assertEqual(record['context_manifest']['generation_budget']['estimated_generation_tokens'], (395 - 71) * 50)
        self.assertEqual(result['stop_reason'], 'checks_passed')

    def test_verification_uses_remaining_time_and_repair_deducts_actual_cost(self):
        clock = [100.0]
        requests, checks = [], []
        complete, emit, runtime = fixture.SequenceModel.complete, Events.emit, fixture.Runtime

        def call(model, messages, **kwargs):
            requests.append(kwargs)
            clock[0] += 450 if len(requests) == 1 else 10
            return replace(complete(model, messages, **kwargs), tokens_out=None)

        def slow_start(events, tool, event, **fields):
            value = emit(events, tool, event, **fields)
            if tool == 'verify_candidate' and event == 'started':
                clock[0] += 3
            return value

        def build(model, verifier, limits, **kwargs):
            def checked(path, **options):
                checks.append(options['timeout'])
                clock[0] += 80
                return verifier(path, **options)
            return runtime(model, checked, limits, **kwargs)

        runner = fixture.RuntimeTests()
        self.addCleanup(runner.doCleanups)
        repaired = fixture.GOOD.replace('endmodule', '// repaired\nendmodule')
        with patch.dict(os.environ, {}, clear=True), \
                patch('agent.solver.runtime.time.monotonic', side_effect=lambda: clock[0]), \
                patch.object(Events, 'emit', slow_start), \
                patch.object(fixture, 'Runtime', side_effect=build), \
                patch.object(fixture.SequenceModel, 'complete', call):
            result, _, _, _, _ = runner.run_solve(
                [fixture.GOOD, repaired],
                [ToolResult('failed', 'ERROR: [Synth 8-1] invalid RTL', True),
                 ToolResult('passed', 'checked')], limits=limits_from_env())
        self.assertEqual(checks, [442, 349])
        self.assertEqual(requests[1]['timeout'], 362)
        record = json.loads((Path(result['archive']) / 'calls/002.json').read_text())
        self.assertEqual(requests[1]['max_tokens'],
                         32768 - record['context_manifest']['estimated_input_tokens'])
        self.assertEqual(record['context_manifest']['generation_budget']['estimated_generation_tokens'], (362 - 80) * 50)
        self.assertLess(clock[0], 995)
        self.assertEqual(result['stop_reason'], 'checks_passed')

    def test_inherited_deadline_clips_generation_without_spending_validation_reserve(self):
        requests = []
        complete = fixture.SequenceModel.complete

        def call(model, messages, **kwargs):
            requests.append(kwargs)
            return replace(complete(model, messages, **kwargs), tokens_out=None)

        runner = fixture.RuntimeTests()
        self.addCleanup(runner.doCleanups)
        with patch.dict(os.environ, {}, clear=True), \
                patch('agent.solver.runtime.time.monotonic', return_value=100), \
                patch.object(fixture.SequenceModel, 'complete', call):
            _, _, model, _, _ = runner.run_solve(
                [fixture.GOOD], [ToolResult('passed', 'checked')],
                limits=limits_from_env(), hard_deadline=550)
        self.assertEqual((requests[0]['timeout'], requests[0]['max_tokens']),
                         (445, fixture_context_headroom(model.contexts[0])))

    def test_output_allowance_obeys_time_context_and_explicit_maximum(self):
        limits = Limits(max_tokens=20480, decode_tokens_per_s=28,
                        prefill_allowance_s=30, model_context_tokens=32768)
        self.assertEqual(limits.output_tokens_for(650, 1000), 17360)
        self.assertEqual(limits.output_tokens_for(900, 1000), 20480)
        self.assertEqual(limits.output_tokens_for(650, 30000), 2768)
        self.assertEqual(limits.output_tokens_for(30, 1000), 0)
        self.assertEqual(limits.output_tokens_for(650, 40000), 0)

    def test_no_model_call_when_only_prefill_allowance_remains(self):
        runner = fixture.RuntimeTests()
        self.addCleanup(runner.doCleanups)
        with patch('agent.solver.runtime.time.monotonic', return_value=100):
            result, _, model, _, _ = runner.run_solve(
                [], [], limits=Limits(initial_timeout_s=20, decode_tokens_per_s=28,
                                      prefill_allowance_s=30))
        self.assertEqual(result['stop_reason'], 'generation_budget_exhausted')
        self.assertEqual(model.contexts, [])

    def test_new_phase_controls_reject_invalid_values(self):
        for field in ('initial_timeout_s', 'verification_timeout_s',
                      'decode_tokens_per_s', 'prefill_allowance_s'):
            for value in (-1, float('nan'), float('inf')):
                with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                    Limits(**{field: value})

    def test_diagnostic_check_does_not_double_subtract_reserved_time_from_phase_cap(self):
        runner = fixture.RuntimeTests()
        self.addCleanup(runner.doCleanups)
        unsupported = fixture.GOOD.replace('input a', 'input bit a')
        diagnostics = []
        with patch.dict(os.environ, {}, clear=True), \
                patch('agent.solver.runtime.time.monotonic', return_value=100):
            result, _, _, _, _ = runner.run_solve(
                [unsupported], [], limits=limits_from_env(), allow_unverified=True,
                diagnostic_outcomes=[ToolResult('unknown', 'compiled; interface unconfirmed')],
                diagnostic_calls=diagnostics)
        self.assertEqual(diagnostics, [unsupported])
        self.assertEqual(result['verification'], 'unknown')

    def test_initial_thinking_budget_is_not_forwarded_to_repair(self):
        observed = []
        complete = fixture.SequenceModel.complete
        def call(model, messages, **kwargs):
            observed.append(kwargs.pop('thinking_budget', None))
            return replace(complete(model, messages, **kwargs), tokens_out=None)
        runner = fixture.RuntimeTests()
        self.addCleanup(runner.doCleanups)
        with patch.object(fixture.SequenceModel, 'complete', call):
            result, _, _, _, _ = runner.run_solve(
                [fixture.BAD, fixture.GOOD], [ToolResult('passed', 'checked')],
                limits=Limits(initial_thinking_budget=2048))
        self.assertEqual(observed, [2048, None])
        self.assertEqual(result['stop_reason'], 'checks_passed')

    def test_initial_thinking_budget_config_and_invalid_values(self):
        with patch.dict(os.environ, {'AGENT_INITIAL_THINKING_BUDGET': '4096'}, clear=True):
            self.assertEqual(limits_from_env().initial_thinking_budget, 4096)
        with patch.dict(os.environ, {}, clear=True):
            self.assertIsNone(limits_from_env().initial_thinking_budget)
        for value in (0, -1, True, 1.5):
            with self.subTest(value=value), self.assertRaises(ValueError):
                Limits(initial_thinking_budget=value)

    def test_repair_thinking_budget_is_independent_of_initial_budget(self):
        observed = []
        complete = fixture.SequenceModel.complete

        def call(model, messages, **kwargs):
            observed.append(kwargs.pop('thinking_budget', None))
            return replace(complete(model, messages, **kwargs), tokens_out=None)

        runner = fixture.RuntimeTests()
        self.addCleanup(runner.doCleanups)
        with patch.object(fixture.SequenceModel, 'complete', call):
            result, _, _, _, _ = runner.run_solve(
                [fixture.BAD, fixture.GOOD], [ToolResult('passed', 'checked')],
                limits=Limits(initial_thinking_budget=4096, repair_thinking_budget=2048))
        self.assertEqual(observed, [4096, 2048])
        self.assertEqual(result['stop_reason'], 'checks_passed')

    def test_repair_thinking_budget_config_and_invalid_values(self):
        with patch.dict(os.environ, {'AGENT_REPAIR_THINKING_BUDGET': '2048'}, clear=True):
            self.assertEqual(limits_from_env().repair_thinking_budget, 2048)
        with patch.dict(os.environ, {}, clear=True):
            self.assertIsNone(limits_from_env().repair_thinking_budget)
        for value in (0, -1, True, 1.5):
            with self.subTest(value=value), self.assertRaises(ValueError):
                Limits(repair_thinking_budget=value)

    def test_repair_reserve_uses_measured_verification_cost(self):
        clock = [100.0]
        budgets = []
        complete = fixture.SequenceModel.complete
        retain = fixture.Runtime._retain_verification_result

        def call(model, messages, **kwargs):
            budgets.append(kwargs['timeout'])
            clock[0] += 10
            return replace(complete(model, messages, **kwargs), tokens_out=None)

        def slow_check(*args, **kwargs):
            clock[0] += 60
            return retain(*args, **kwargs)

        runner = fixture.RuntimeTests()
        self.addCleanup(runner.doCleanups)
        with patch('agent.solver.runtime.time.monotonic', side_effect=lambda: clock[0]), \
                patch.object(fixture.SequenceModel, 'complete', call), \
                patch.object(fixture.Runtime, '_retain_verification_result', side_effect=slow_check):
            result, _, _, _, _ = runner.run_solve(
                [fixture.GOOD, fixture.GOOD.replace('endmodule', '// repaired\nendmodule')],
                [ToolResult('failed', 'ERROR: [Synth 8-1] invalid RTL', True),
                 ToolResult('passed', 'checked')])
        self.assertEqual(budgets, [355, 225])
        self.assertEqual(result['stop_reason'], 'checks_passed')

    def test_recording_does_not_consume_verification_reserve(self):
        clock = [100.0]
        budgets = []
        emit = Events.emit
        complete = fixture.SequenceModel.complete

        def slow_start(events, tool, event, **fields):
            result = emit(events, tool, event, **fields)
            if tool == 'llm' and event == 'started':
                clock[0] += 2
            return result

        def call(model, messages, **kwargs):
            budgets.append(kwargs['timeout'])
            return replace(complete(model, messages, **kwargs), tokens_out=None)

        runner = fixture.RuntimeTests()
        self.addCleanup(runner.doCleanups)
        with patch('agent.solver.runtime.time.monotonic', side_effect=lambda: clock[0]), \
                patch.object(Events, 'emit', slow_start), \
                patch.object(fixture.SequenceModel, 'complete', call):
            runner.run_solve([fixture.GOOD], [ToolResult('passed', 'checked')],
                             limits=Limits(deadline_s=360, verification_reserve_s=100))
        self.assertEqual(budgets, [253])

    def test_repair_uses_remaining_budget_and_does_not_double_reserve(self):
        clock = [100.0]
        budgets = []
        complete = fixture.SequenceModel.complete
        def call(model, messages, **kwargs):
            budgets.append(kwargs['timeout'])
            clock[0] += 10
            return replace(complete(model, messages, **kwargs), tokens_out=None)
        runner = fixture.RuntimeTests()
        self.addCleanup(runner.doCleanups)
        with patch('agent.solver.runtime.time.monotonic', side_effect=lambda: clock[0]), \
                patch.object(fixture.SequenceModel, 'complete', call):
            result, _, _, _, _ = runner.run_solve(
                [fixture.BAD, fixture.GOOD], [ToolResult('passed', 'checked')],
                limits=Limits(deadline_s=360, verification_reserve_s=100))
        self.assertEqual(budgets, [255, 245])
        self.assertEqual(result['stop_reason'], 'checks_passed')

    def test_repair_configuration_is_explicit_and_validated(self):
        with patch.dict(os.environ, {'AGENT_REPAIR_COMPILE_TIMEOUT_S': '45',
                                     'AGENT_REPAIR_OTHER_TIMEOUT_S': '90',
                                     'AGENT_REPAIR_VERIFICATION_RESERVE_S': '20'}, clear=True):
            limits = limits_from_env()
        self.assertEqual((limits.repair_compile_timeout_s, limits.repair_other_timeout_s,
                          limits.repair_verification_reserve_s), (45, 90, 20))
        for value in (-1, float('nan'), float('inf')):
            with self.subTest(value=value), self.assertRaises(ValueError):
                Limits(repair_compile_timeout_s=value)

    def test_model_timeout_accounts_for_time_spent_recording_call_start(self):
        clock = [100.0]
        budgets = []
        emit = Events.emit
        complete = fixture.SequenceModel.complete

        def slow_start(events, tool, event, **fields):
            result = emit(events, tool, event, **fields)
            if tool == "llm" and event == "started":
                clock[0] += 2
            return result

        def call(model, messages, **kwargs):
            budgets.append(kwargs["timeout"])
            return replace(complete(model, messages, **kwargs), tokens_out=None)

        runner = fixture.RuntimeTests()
        self.addCleanup(runner.doCleanups)
        with patch("agent.solver.runtime.time.monotonic", side_effect=lambda: clock[0]), \
                patch.object(Events, "emit", slow_start), \
                patch.object(fixture.SequenceModel, "complete", call):
            result, _, _, _, _ = runner.run_solve(
                [fixture.GOOD], [ToolResult("passed", "checked")])
        self.assertEqual(budgets, [353])
        self.assertEqual(result["stop_reason"], "checks_passed")

    def test_repair_context_rejection_retains_parent_identity(self):
        def reject_repair(*args, **kwargs):
            if kwargs.get("repair_response"):
                raise ContextBudgetExceeded("repair context exceeds budget",
                                            {"over_token_budget": True})
            return build_messages(*args, **kwargs)

        runner = fixture.RuntimeTests()
        self.addCleanup(runner.doCleanups)
        with patch("agent.solver.runtime.build_messages", side_effect=reject_repair):
            result, _, model, _, trace = runner.run_solve([fixture.BAD], [])
        self.assertEqual(result["stop_reason"], "context_limit")
        self.assertEqual(len(model.contexts), 1)
        rejected = next(row for row in trace
                        if row["tool"] == "llm_context" and row["event"] == "rejected")
        self.assertEqual(rejected.get("parent_attempt_id"), "attempt_001")


    def test_reasoning_usage_survives_trace_and_call_archive(self):
        runner = fixture.RuntimeTests()
        self.addCleanup(runner.doCleanups)
        reply = Completion(fixture.GOOD, "fixture", "stop", reasoning_tokens=34094)
        result, _, _, _, trace = runner.run_solve(
            [reply], [ToolResult("passed", "checked")])
        events = [row for row in trace if row["tool"] == "llm" and row["event"] == "result"]
        self.assertEqual(events[0]["reasoning_tokens"], 34094)
        record = json.loads((fixture.Path(result["archive"]) / "calls/001.json").read_text())
        self.assertEqual(record["response"]["reasoning_tokens"], 34094)
        self.assertEqual(result["stop_reason"], "checks_passed")

    def test_model_budget_reserves_validation_and_publication_time(self):
        clock = [100.0]
        budgets = []
        complete = fixture.SequenceModel.complete
        def model_call(model, messages, **kwargs):
            budgets.append(kwargs["timeout"])
            clock[0] += 10
            return replace(complete(model, messages, **kwargs), tokens_out=None)
        runner = fixture.RuntimeTests()
        self.addCleanup(runner.doCleanups)
        with patch("agent.solver.runtime.time.monotonic", side_effect=lambda: clock[0]), \
                patch.object(fixture.SequenceModel, "complete", model_call):
            result, _, _, calls, _ = runner.run_solve(
                [fixture.GOOD], [ToolResult("passed", "checked")],
                limits=Limits(deadline_s=360, verification_reserve_s=100))
        self.assertEqual(budgets, [255])
        self.assertEqual(calls, [fixture.GOOD])
        self.assertEqual(result["stop_reason"], "checks_passed")

    def test_insufficient_budget_does_not_start_repair(self):
        clock = [100.0]
        complete = fixture.SequenceModel.complete
        def slow_call(model, messages, **kwargs):
            # Deliberately late backend response: cannot grant another model call.
            clock[0] += 260
            return replace(complete(model, messages, **kwargs), tokens_out=None)
        runner = fixture.RuntimeTests()
        self.addCleanup(runner.doCleanups)
        with patch("agent.solver.runtime.time.monotonic", side_effect=lambda: clock[0]), \
                patch.object(fixture.SequenceModel, "complete", slow_call):
            result, _, model, calls, trace = runner.run_solve(
                [fixture.BAD], [], limits=Limits(deadline_s=360, verification_reserve_s=100))
        self.assertEqual(len(model.contexts), 1)
        self.assertEqual(calls, [])
        self.assertEqual(result["stop_reason"], "verification_budget_reserved")
        self.assertTrue(any(row["tool"] == "llm" and row["event"] == "skipped" for row in trace))

    def test_reserve_configuration_rejects_impossible_and_nonfinite_values(self):
        for reserve in (-1, 355, float("nan"), float("inf")):
            with self.subTest(reserve=reserve), self.assertRaises(ValueError):
                Limits(deadline_s=360, verification_reserve_s=reserve)
        with patch.dict(os.environ, {"AGENT_VERIFICATION_RESERVE_S": "100"}, clear=True):
            self.assertEqual(limits_from_env().verification_reserve_s, 100)
