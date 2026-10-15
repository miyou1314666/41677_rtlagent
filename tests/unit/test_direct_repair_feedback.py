"""Concrete, source-bound feedback without location directions or polite filler."""

from copy import deepcopy
import hashlib
from pathlib import Path
import unittest

from agent.context.observation import (model_diagnostic_message, model_observation_view,
                                       model_previous_repair_view, model_repair_focus)
from agent.context.prompts import build_messages
from agent.solver.stages import static_observation
from agent.tools.rtl import check_source_delimiters
from agent.tools.types import ToolResult


class DirectRepairFeedbackTests(unittest.TestCase):
    def observation(self, source):
        return static_observation(
            "attempt_001", hashlib.sha256(source.encode()).hexdigest(),
            ToolResult("passed", "supported"), None,
            semantic_results=(("source_delimiters", check_source_delimiters(source)),),
            source=source)

    def test_real_prob016_parenthesis_failure_names_the_pair_and_shows_actual_expression(self):
        source = (Path(__file__).parents[1] / "fixtures/rtl_structure/"
                  "set5_on_prob016_unclosed_expression.sv").read_bytes().decode("utf-8")
        observation = self.observation(source)
        before = deepcopy(observation)
        focus = model_repair_focus(observation, model_observation_view(observation), source)
        self.assertIsNotNone(focus)
        self.assertIn("Complete the `(` / `)` pair", focus["required_change"])
        self.assertIn("operator grouping", focus["required_change"])
        user = build_messages("Implement the specified priority encoder.", "", source, "", 30000,
                              repair_response=True, observation=observation).messages[-1]["content"]
        for excerpt in focus["excerpts"]:
            self.assertIn(excerpt, source)
            self.assertIn(excerpt, user)
        self.assertIn(focus["required_change"], user)
        self.assertNotRegex(user, r"(?:at|from) line \d+")
        self.assertNotIn("- Line:", user)
        self.assertNotIn("- File:", user)
        self.assertEqual(observation, before)

    def test_each_literal_pair_is_checked_without_removing_operand_or_operator_text(self):
        for opening, closing in (("(", ")"), ("[", "]"), ("{", "}")):
            with self.subTest(opening=opening):
                source = "module x;\nassign q = " + opening + "a + b;\nendmodule\n"
                result = check_source_delimiters(source)
                self.assertEqual(result.status, "failed")
                self.assertIn(f"`{opening}` / `{closing}`", result.evidence["required_change"])
                self.assertIn("a + b", "".join(result.evidence["excerpts"]))
                self.assertIsNotNone(model_repair_focus(
                    self.observation(source), model_observation_view(self.observation(source)), source))

    def test_stale_delimiter_evidence_does_not_produce_an_excerpt_for_another_candidate(self):
        source = "module x;\nassign q = (a;\nendmodule\n"
        observation = self.observation(source)
        observation["gates"][-1]["evidence"]["source_sha256"] = "stale"
        self.assertIsNone(model_repair_focus(observation, model_observation_view(observation), source))

    def test_location_rendering_keeps_error_codes_bit_ranges_and_quoted_literals(self):
        location = {"file": "/tmp/solution.sv", "line": 43}
        for message in (
            "ERROR: [VRFC 10-4982] syntax error near '<=' [/tmp/solution.sv:43]",
            'ERROR: [XSIM 43-3980] File "/tmp/solution.sv" Line 43 : invalid expression',
        ):
            view = {"causal_message": message, "location": location}
            before = deepcopy(view)
            rendered = model_diagnostic_message(view)
            self.assertNotIn("solution.sv", rendered)
            self.assertNotIn("Line 43", rendered)
            self.assertIn("ERROR:", rendered)
            self.assertEqual(view, before)
        literal = 'Unclosed `(` from line 43; retain `[7:0]`, `8\'h80` and "at line 43".'
        rendered = model_diagnostic_message({"message": literal, "location": location})
        self.assertNotIn("from line 43", rendered)
        self.assertIn('`[7:0]`, `8\'h80` and "at line 43"', rendered)

    def test_previous_repair_message_omits_location_without_changing_archived_observation(self):
        observation = {"attempt_id": "attempt_001", "archive_ref": "old.json",
                       "outcome": "failed", "cause": {"owner": "candidate", "actionable": True},
                       "stages": [{"name": "compile", "outcome": "failed"}],
                       "diagnostic": {"summary": "syntax error near '<=' [/tmp/solution.sv:43]",
                                      "location": {"file": "/tmp/solution.sv", "line": 43}}}
        attempt = {"attempt_id": "attempt_002", "parent_attempt_id": "attempt_001",
                   "repair": {"observation_ref": "old.json", "change_summary": "-old\n+new"}}
        before = deepcopy(observation)
        history = model_previous_repair_view(attempt, observation)
        self.assertEqual(history["previous_diagnostic"], "syntax error near '<='")
        self.assertEqual(observation, before)


if __name__ == "__main__":
    unittest.main()
