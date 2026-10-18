"""Feedback compression and whole-request budgets, without live dependencies."""

import copy
import hashlib
import unittest

from agent.context.observation import slang_feedback_groups, slang_feedback_text
from agent.context.prompts import build_messages
from agent.run.context_metrics import ContextBudgetExceeded
from agent.solver.runtime import Limits
from agent.solver.stages import static_observation
from agent.tools.types import ToolResult


class FeedbackPackingTests(unittest.TestCase):
    def error(self, **changes):
        return {"code": "DiagCode(AssignToNet)", "message": "cannot assign to a net",
                "source_sha256": "a" * 64, "identifier": "q", "declaration_offset": 30,
                "compiler_diagnostic": "error: cannot assign to a net\nq = 1;\n^",
                **changes}

    def test_grouping_covers_every_occurrence_without_mutating_evidence(self):
        errors = [self.error(offset=i, compiler_diagnostic=
                            f"error: cannot assign to a net\nq = {i};\n^") for i in range(111)]
        before = copy.deepcopy(errors)
        groups = slang_feedback_groups(errors)
        self.assertEqual(groups, [list(range(111))])
        text = slang_feedback_text(errors)
        self.assertIn("111 occurrences", text)
        self.assertEqual(text.count("compiler output:"), 1)
        self.assertEqual(errors, before)

    def test_unknown_scope_notes_message_and_candidate_never_coalesce(self):
        variants = [
            {"code": "FutureDiagnostic"}, {"declaration_offset": None},
            {"identifier": None}, {"compiler_diagnostic": ""},
            {"compiler_diagnostic": "error: cannot assign to a net\nq = 1;\n^\nnote: declaration"},
        ]
        for changes in variants:
            errors = [self.error(**changes), self.error(**changes)]
            with self.subTest(changes=changes):
                self.assertEqual(slang_feedback_groups(errors), [[0], [1]])
                if "note:" in changes.get("compiler_diagnostic", ""):
                    self.assertEqual(slang_feedback_text(errors).count("note: declaration"), 2)
        for changes in ({"source_sha256": "b" * 64}, {"declaration_offset": 40},
                        {"identifier": "r"}, {"message": "different diagnostic"},
                        {"required_change": "different evidence-backed action"}):
            with self.subTest(changes=changes):
                self.assertEqual(slang_feedback_groups([self.error(), self.error(**changes)]), [[0], [1]])

