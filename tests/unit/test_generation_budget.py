"""Deterministic generation budget tests; no provider or real tool calls."""

import os
import json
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
from tests.unit import test_selftest as selftest_fixture


class GenerationBudgetTests(unittest.TestCase):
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
            return complete(model, messages, **kwargs)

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

    def test_selftest_and_rtl_share_the_reduced_model_budget(self):
        for mode in ("generate", "auto"):
            with self.subTest(mode=mode):
                clock = [100.0]
                budgets = []
                complete = selftest_fixture.QueueModel.complete
                def call(model, messages, **kwargs):
                    budgets.append(kwargs["timeout"])
                    clock[0] += 20
                    return complete(model, messages, **kwargs)
                runner = selftest_fixture.RuntimeSelftestTests()
                self.addCleanup(runner.doCleanups)
                replies = [selftest_fixture.response(), selftest_fixture.RTL_A]
                if mode == "auto":
                    replies.reverse()
                with patch("agent.solver.runtime.time.monotonic", side_effect=lambda: clock[0]), \
                        patch.object(selftest_fixture, "Limits", return_value=Limits(verification_reserve_s=100)), \
                        patch.object(selftest_fixture.QueueModel, "complete", call):
                    result, _, _, _, _, sim = runner.run_runtime(
                        replies, mode=mode, simulation=[ToolResult("passed", "checked")])
                self.assertEqual(budgets, [255, 235])
                self.assertEqual(sim[0][1]["timeout"], 315)
                self.assertEqual(result["stop_reason"], "checks_passed")

    def test_auto_selftest_does_not_consume_reserved_time_after_late_rtl(self):
        clock = [100.0]
        complete = selftest_fixture.QueueModel.complete
        def late(model, messages, **kwargs):
            clock[0] += 260
            return complete(model, messages, **kwargs)
        runner = selftest_fixture.RuntimeSelftestTests()
        self.addCleanup(runner.doCleanups)
        with patch("agent.solver.runtime.time.monotonic", side_effect=lambda: clock[0]), \
                patch.object(selftest_fixture, "Limits", return_value=Limits(verification_reserve_s=100)), \
                patch.object(selftest_fixture.QueueModel, "complete", late):
            result, _, model, _, calls, sim = runner.run_runtime(
                [selftest_fixture.RTL_A], mode="auto", simulation=[])
        self.assertEqual(len(model.calls), 1)
        self.assertEqual(calls, [])
        self.assertEqual(sim, [])
        self.assertEqual(result["stop_reason"], "verification_budget_reserved")
        self.assertEqual(result["selftest"], "budget_reserved")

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
            return complete(model, messages, **kwargs)
        runner = fixture.RuntimeTests()
        self.addCleanup(runner.doCleanups)
        with patch("agent.solver.runtime.time.monotonic", side_effect=lambda: clock[0]), \
                patch.object(fixture.SequenceModel, "complete", model_call):
            result, _, _, calls, _ = runner.run_solve(
                [fixture.GOOD], [ToolResult("passed", "checked")],
                limits=Limits(verification_reserve_s=100))
        self.assertEqual(budgets, [255])
        self.assertEqual(calls, [fixture.GOOD])
        self.assertEqual(result["stop_reason"], "checks_passed")

    def test_insufficient_budget_does_not_start_repair(self):
        clock = [100.0]
        complete = fixture.SequenceModel.complete
        def slow_call(model, messages, **kwargs):
            # Deliberately late backend response: cannot grant another model call.
            clock[0] += 260
            return complete(model, messages, **kwargs)
        runner = fixture.RuntimeTests()
        self.addCleanup(runner.doCleanups)
        with patch("agent.solver.runtime.time.monotonic", side_effect=lambda: clock[0]), \
                patch.object(fixture.SequenceModel, "complete", slow_call):
            result, _, model, calls, trace = runner.run_solve(
                [fixture.BAD], [], limits=Limits(verification_reserve_s=100))
        self.assertEqual(len(model.contexts), 1)
        self.assertEqual(calls, [])
        self.assertEqual(result["stop_reason"], "verification_budget_reserved")
        self.assertTrue(any(row["tool"] == "llm" and row["event"] == "skipped" for row in trace))

    def test_reserve_configuration_rejects_impossible_and_nonfinite_values(self):
        for reserve in (-1, 355, float("nan"), float("inf")):
            with self.subTest(reserve=reserve), self.assertRaises(ValueError):
                Limits(verification_reserve_s=reserve)
        with patch.dict(os.environ, {"AGENT_VERIFICATION_RESERVE_S": "100"}, clear=True):
            self.assertEqual(limits_from_env().verification_reserve_s, 100)
