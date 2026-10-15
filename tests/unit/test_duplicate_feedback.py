"""Offline contracts for source-bound feedback after a repeated repair reply."""

from copy import deepcopy
import unittest

from agent.context.observation import model_observation_view, model_repair_focus
from agent.context.prompts import build_messages
from agent.run.context_metrics import ContextBudgetExceeded
from tests.unit.test_repair_feedback import FIXTURES, SPEC, compiler, digest, structural


class DuplicateFeedbackTests(unittest.TestCase):
    def setUp(self):
        self.source = (FIXTURES / "set5_on_prob092.sv").read_text(encoding="utf-8")
        self.observation = structural(self.source)
        self.observation["archive_ref"] = "attempts/attempt_002/observations/static.json"
        self.feedback = {
            "parent_attempt_id": "attempt_002",
            "parent_candidate_hash": "sha256:" + digest(self.source),
            "repeated_attempt_id": "attempt_002",
            "repeated_candidate_hash": "sha256:" + digest(self.source),
            "observation_ref": self.observation["archive_ref"],
        }

    def request(self, **overrides):
        options = {
            "repair_response": True,
            "observation": self.observation,
            "duplicate_feedback": self.feedback,
        }
        options.update(overrides)
        source = options.pop("candidate", self.source)
        max_chars = options.pop("max_chars", 30_000)
        return build_messages(SPEC, "", source, "", max_chars, **options)

    def test_repeated_current_source_keeps_specific_error_and_required_change(self):
        before = deepcopy((self.observation, self.feedback))
        focus = model_repair_focus(
            self.observation, model_observation_view(self.observation), self.source)
        user = self.request().messages[-1]["content"]
        self.assertIn(self.source, user)
        self.assertIn("exactly repeats Current source", user)
        self.assertRegex(user, r"[Nn]o (?:RTL |source )?edit")
        self.assertRegex(user, r"Current check.{0,70}(?:unresolved|not resolved)")
        self.assertEqual(user.count(focus["message"]), 1)
        self.assertEqual(user.count(focus["required_change"]), 1)
        self.assertIn("`begin` / `end`", user)
        self.assertGreater(user.index("exactly repeats Current source"),
                           user.index("## Current check"))
        self.assertLess(user.index("exactly repeats Current source"),
                        user.index(focus["required_change"]))
        self.assertNotIn("Previous model response was rejected before candidate creation", user)
        self.assertEqual((self.observation, self.feedback), before)

    def test_returning_earlier_candidate_does_not_assign_it_the_current_error(self):
        feedback = {**self.feedback, "repeated_attempt_id": "attempt_001",
                    "repeated_candidate_hash": "sha256:" + digest("earlier source")}
        user = self.request(duplicate_feedback=feedback).messages[-1]["content"]
        self.assertRegex(user, r"earlier.{0,40}attempt_001")
        self.assertRegex(user, r"rejected|not applied")
        self.assertIn("Current source", user)
        self.assertNotIn("exactly repeats Current source", user)
        self.assertNotRegex(user, r"(?:attempt_001|earlier candidate).{0,70}(?:same error|same diagnostic)")
        self.assertIn(self.source, user)
        self.assertIn("- Candidate: attempt_002", user)
        self.assertIn("`begin` / `end`", user)

    def test_feedback_must_match_current_candidate_and_archived_observation(self):
        changes = [
            ("parent_attempt_id", "attempt_001"),
            ("parent_candidate_hash", "sha256:" + digest("old source")),
            ("observation_ref", "attempts/attempt_001/observations/static.json"),
        ]
        for field, stale in changes:
            with self.subTest(field=field):
                with self.assertRaises(ValueError):
                    self.request(duplicate_feedback={**self.feedback, field: stale})
        with self.assertRaises(ValueError):
            self.request(candidate=self.source + "\n")
        for field in ("attempt_id", "candidate_hash", "archive_ref"):
            with self.subTest(observation_field=field):
                with self.assertRaises(ValueError):
                    self.request(observation={**self.observation, field: "stale"})

    def test_missing_identity_or_inconsistent_repeated_candidate_is_rejected(self):
        for field in self.feedback:
            incomplete = {key: value for key, value in self.feedback.items() if key != field}
            with self.subTest(missing_field=field):
                with self.assertRaises(ValueError):
                    self.request(duplicate_feedback=incomplete)
        with self.assertRaises(ValueError):
            self.request(duplicate_feedback={
                **self.feedback, "repeated_candidate_hash": "sha256:" + digest("other")})
        with self.assertRaises(ValueError):
            self.request(duplicate_feedback={**self.feedback, "repeated_attempt_id": "attempt_003"})
        with self.assertRaises(ValueError):
            self.request(duplicate_feedback={**self.feedback, "repeated_attempt_id": "attempt_001"})

    def test_non_candidate_non_actionable_or_non_failed_check_cannot_drive_feedback(self):
        for owner, actionable, outcome in (
                ("environment", True, "failed"),
                ("tool", True, "failed"),
                ("candidate", False, "failed"),
                ("candidate", True, "unavailable"),
                ("candidate", True, "passed")):
            observation = deepcopy(self.observation)
            observation["cause"].update(owner=owner, actionable=actionable)
            observation.update(outcome=outcome, status=outcome)
            with self.subTest(owner=owner, actionable=actionable, outcome=outcome):
                with self.assertRaises(ValueError):
                    self.request(observation=observation)
        with self.assertRaises(ValueError):
            self.request(repair_response=False)
        with self.assertRaises(ValueError):
            self.request(observation=None)
        observation = deepcopy(self.observation)
        observation["cause"]["retryable"] = False
        with self.assertRaises(ValueError):
            self.request(observation=observation)

    def test_format_rejection_feedback_and_duplicate_feedback_are_exclusive(self):
        for extra in ({"response_feedback": "The patch context did not match."},
                      {"response_feedback": "Invalid patch.", "rejected_response": "```diff\nbad\n```"}):
            with self.subTest(extra=extra):
                with self.assertRaises(ValueError):
                    self.request(**extra)

    def test_budget_preserves_duplicate_evidence_current_diagnostic_and_specific_task(self):
        full = self.request()
        excerpt_chars = next(section["chars"] for section in full.manifest["sections"]
                             if section["name"] == "repair_source_excerpt")
        minimum = full.manifest["total_chars"] - excerpt_chars
        compact = self.request(max_chars=minimum)
        focus = model_repair_focus(
            self.observation, model_observation_view(self.observation), self.source)
        for bundle in (compact, self.request(
                max_context_tokens=compact.manifest["estimated_input_tokens"])):
            user = bundle.messages[-1]["content"]
            self.assertIn(SPEC, user)
            self.assertIn(self.source, user)
            self.assertIn("exactly repeats Current source", user)
            self.assertEqual(user.count(focus["message"]), 1)
            self.assertEqual(user.count(focus["required_change"]), 1)
            self.assertNotIn("## Source excerpts", user)
        self.assertEqual(compact.manifest["total_chars"], minimum)
        with self.assertRaises(ContextBudgetExceeded):
            self.request(max_chars=minimum - 1)

    def test_duplicate_compiler_repair_preserves_the_actual_primary_diagnostic(self):
        source = "module x;\nq <= 1;\nendmodule\n"
        observation = compiler(source, 2)
        observation["archive_ref"] = "attempts/attempt_002/observations/vivado.json"
        feedback = {**self.feedback,
                    "parent_candidate_hash": "sha256:" + digest(source),
                    "repeated_candidate_hash": "sha256:" + digest(source),
                    "observation_ref": observation["archive_ref"]}
        user = self.request(candidate=source, observation=observation,
                            duplicate_feedback=feedback).messages[-1]["content"]
        self.assertIn("exactly repeats Current source", user)
        self.assertIn("syntax error near '<='", user)
        self.assertIn("q <= 1;", user)
        self.assertIn("resolve the primary error in Current check", user)
        self.assertNotIn("`begin` / `end`", user)

    def test_omitting_duplicate_feedback_leaves_generation_and_regular_repair_unchanged(self):
        for source, options in (
                ("", {}),
                (self.source, {"repair_response": True, "observation": self.observation})):
            with self.subTest(repair=bool(source)):
                old = build_messages(SPEC, "", source, "", 30_000, **options)
                explicit_none = build_messages(
                    SPEC, "", source, "", 30_000, duplicate_feedback=None, **options)
                self.assertEqual(old, explicit_none)
                self.assertNotIn("exactly repeats Current source", old.messages[-1]["content"])


if __name__ == "__main__":
    unittest.main()
