"""Bounded draft completion uses model turns without checking unready RTL."""

import hashlib
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from agent.models.base import Completion, ModelError
from agent.solver.runtime import Limits
from agent.verification.base import ToolResult
from agent.verification.repair import repair_candidate_declarations
from tests.unit import test_runtime as fixture


DRAFT = "module TopModule(input a, output y);\nassign y ="
LATER_DRAFT = "module TopModule(input a, output y);\nassign y = a;"


class RTLCompletionRuntimeTests(unittest.TestCase):
    run_solve = fixture.RuntimeTests.run_solve

    @staticmethod
    def record(result, name):
        return json.loads((Path(result["archive"]) / name).read_text(encoding="utf-8"))

    def test_each_round_completes_latest_draft_before_checking_with_skills_on_and_off(self):
        raw = "<think>discarded reasoning</think>\n```verilog\n" + DRAFT
        for enabled in (False, True):
            with self.subTest(skills_enabled=enabled):
                checked = []

                def check(path, **kwargs):
                    source = path.read_bytes().decode("utf-8")
                    checked.append(source)
                    return ToolResult("passed", "compiler passed", False, {
                        "source_sha256": hashlib.sha256(source.encode()).hexdigest()})

                result, output, model, calls, trace = self.run_solve(
                    [raw, LATER_DRAFT, fixture.GOOD],
                    [ToolResult("passed", "checked")], skills_enabled=enabled,
                    source_checker=check)
                self.assertEqual(checked, [fixture.GOOD])
                self.assertEqual(calls, [fixture.GOOD])
                self.assertEqual(result["selected_attempt"], 1)
                self.assertEqual(output.read("solution.v"), fixture.GOOD)
                self.assertEqual(len(model.contexts), 3)
                self.assertIn(fixture.PROMPT, model.contexts[1][-1]["content"])
                self.assertIn(fixture.INTERFACE, model.contexts[1][-1]["content"])
                self.assertIn("<rtl_draft>\n" + DRAFT + "\n</rtl_draft>",
                              model.contexts[1][-1]["content"])
                self.assertIn("<rtl_draft>\n" + LATER_DRAFT + "\n</rtl_draft>",
                              model.contexts[2][-1]["content"])
                self.assertNotIn("discarded reasoning", model.contexts[1][-1]["content"])
                self.assertEqual(self.record(result, "calls/001.json")["response"]["content"], raw)
                extraction = self.record(result, "extractions/001.json")
                self.assertEqual(extraction["status"], "partial")
                self.assertEqual(extraction["source"], "")
                self.assertEqual(extraction["draft"], DRAFT + "\n")
                self.assertEqual(self.record(result, "extractions/003.json")["source"],
                                 fixture.GOOD)
                events = [event for event in trace if event["tool"] == "extract_rtl"]
                self.assertEqual([event["extraction_status"] for event in events],
                                 ["partial", "partial", "complete"])
                self.assertEqual([event["extraction_ref"] for event in events],
                                 [f"extractions/{number:03d}.json" for number in (1, 2, 3)])
                self.assertEqual(events[0]["draft_chars"], len(DRAFT) + 1)
                self.assertIsNone(events[0]["candidate_chars"])
                attempts = self.record(result, "result.json")["attempts"]
                self.assertEqual(len(attempts), 1)
                history = self.record(result, result["history_record"])
                extraction_events = [event for row in history["rounds"] for event in row["events"]
                                     if event["tool"] == "extract_rtl"]
                self.assertEqual([event["extraction_status"] for event in extraction_events],
                                 ["partial", "partial", "complete"])
                self.assertEqual(extraction_events[0]["extraction_ref"], "extractions/001.json")

    def test_partial_repair_keeps_parent_provenance_and_skips_declaration_tool_on_completion(self):
        bad = fixture.GOOD.replace("assign y = a", "assign y = ;")
        for enabled in (False, True):
            with self.subTest(skills_enabled=enabled):
                checked = []

                def check(path, **kwargs):
                    source = path.read_bytes().decode("utf-8")
                    checked.append(source)
                    return (fixture.source_error(source, "expected expression") if source == bad
                            else ToolResult("passed", "compiler passed"))

                with patch("agent.solver.runtime.repair_candidate_declarations",
                           wraps=repair_candidate_declarations) as tool:
                    result, _, model, calls, _ = self.run_solve(
                        [bad, DRAFT, fixture.GOOD], [ToolResult("passed", "checked")],
                        source_checker=check, skills_enabled=enabled)
                self.assertEqual(tool.call_count, 1)
                self.assertEqual(checked, [bad, fixture.GOOD])
                self.assertEqual(calls, [fixture.GOOD])
                self.assertEqual(result["selected_attempt"], 2)
                self.assertEqual(len(model.contexts), 3)
                self.assertIn("expected expression", model.contexts[2][-1]["content"])
                self.assertIn("<rtl_draft>\n" + DRAFT + "\n</rtl_draft>",
                              model.contexts[2][-1]["content"])
                attempts = self.record(result, "result.json")["attempts"]
                self.assertEqual(len(attempts), 2)
                self.assertEqual(attempts[1]["parent_attempt_id"], "attempt_001")
                self.assertEqual((Path(result["archive"]) / attempts[0]["inputs"][0]["path"]
                                  ).read_bytes().decode("utf-8"), bad)

    def test_round_exhaustion_never_publishes_or_checks_a_draft(self):
        result, output, model, calls, trace = self.run_solve(
            [DRAFT, LATER_DRAFT], [], limits=Limits(rounds=2),
            source_checker=lambda *a, **k: self.fail("Draft reached source checker"),
            allow_unverified=True)
        self.assertEqual(result["stop_reason"], "round_limit")
        self.assertIsNone(result["selected_attempt"])
        self.assertEqual(len(model.contexts), 2)
        self.assertEqual(calls, [])
        self.assertEqual(output.read("solution.v"), "")
        self.assertEqual(self.record(result, "result.json")["attempts"], [])
        self.assertEqual([event["round"] for event in trace if event["tool"] == "extract_rtl"],
                         [1, 2])

    def test_exhausted_completion_retains_existing_parent_without_substituting_draft(self):
        result, output, model, calls, _ = self.run_solve(
            [fixture.GOOD, DRAFT, LATER_DRAFT],
            [ToolResult("failed", "synthesis rejected", True)], allow_unverified=True)
        self.assertEqual(result["stop_reason"], "round_limit")
        self.assertEqual(result["selected_attempt"], 1)
        self.assertEqual(len(model.contexts), 3)
        self.assertEqual(calls, [fixture.GOOD])
        self.assertEqual(output.read("solution.v"), fixture.GOOD)
        self.assertEqual(len(self.record(result, "result.json")["attempts"]), 1)

    def test_provider_length_keeps_even_closed_code_as_unchecked_draft(self):
        for source in (DRAFT, fixture.GOOD):
            with self.subTest(source=source):
                result, _, model, calls, trace = self.run_solve(
                    [Completion(source, "test-model", "length"), fixture.GOOD],
                    [ToolResult("passed", "checked")])
                self.assertEqual(len(model.contexts), 2)
                self.assertEqual(calls, [fixture.GOOD])
                self.assertEqual(result["selected_attempt"], 1)
                extraction = self.record(result, "extractions/001.json")
                self.assertEqual(extraction["status"], "partial")
                self.assertIn("finish_reason=length", extraction["reason"])
                self.assertEqual(extraction["source"], "")
                self.assertEqual(extraction["draft"], source.rstrip() + "\n")
                self.assertEqual(self.record(result, "calls/001.json")["response"]["content"], source)
                self.assertFalse(any(event["tool"] == "llm" and event["event"] == "started"
                                     and event["round"] > 2 for event in trace))

    def test_length_without_rtl_and_other_nonstop_finish_do_not_retry(self):
        for content, reason in (("No RTL was emitted", "length"),
                                (DRAFT, "content_filter")):
            with self.subTest(finish_reason=reason):
                result, output, model, calls, _ = self.run_solve(
                    [Completion(content, "test-model", reason)], [])
                self.assertEqual(result["stop_reason"], "incomplete_generation")
                self.assertEqual(len(model.contexts), 1)
                self.assertEqual(calls, [])
                self.assertEqual(output.read("solution.v"), "")

    def test_empty_response_clears_draft_before_existing_format_retry(self):
        empty = "I did not provide RTL."
        result, _, model, calls, _ = self.run_solve(
            [DRAFT, empty, fixture.GOOD], [ToolResult("passed", "checked")])
        self.assertEqual(calls, [fixture.GOOD])
        third = model.contexts[2][-1]["content"]
        self.assertNotIn("<rtl_draft>", third)
        self.assertIn(empty, third)
        self.assertEqual(self.record(result, "extractions/002.json")["status"], "empty")

    def test_complete_result_clears_draft_before_normal_diagnostic_repair(self):
        bad = fixture.GOOD.replace("assign y = a", "assign y = ;")

        def check(path, **kwargs):
            source = path.read_bytes().decode("utf-8")
            return (fixture.source_error(source, "expected expression") if source == bad
                    else ToolResult("passed", "compiler passed"))

        result, _, model, calls, _ = self.run_solve(
            [DRAFT, bad, fixture.GOOD], [ToolResult("passed", "checked")], source_checker=check)
        self.assertEqual(calls, [fixture.GOOD])
        self.assertEqual(result["selected_attempt"], 2)
        self.assertNotIn("<rtl_draft>", model.contexts[2][-1]["content"])
        self.assertIn("expected expression", model.contexts[2][-1]["content"])

    def test_model_error_during_completion_remains_terminal(self):
        result, output, model, calls, _ = self.run_solve(
            [DRAFT, ModelError("transport unavailable")], [])
        self.assertEqual(result["stop_reason"], "model_error")
        self.assertEqual(len(model.contexts), 2)
        self.assertEqual(calls, [])
        self.assertEqual(output.read("solution.v"), "")


if __name__ == "__main__":
    unittest.main()
