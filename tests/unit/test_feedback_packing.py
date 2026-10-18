"""Feedback compression and whole-request budgets, without live dependencies."""

import copy
import hashlib
import unittest

from agent.context.observation import (slang_feedback_excerpts, slang_feedback_groups,
                                       slang_feedback_text)
from agent.context.prompts import build_messages
from agent.run.context_metrics import ContextBudgetExceeded
from agent.solver.runtime import Limits
from agent.solver.stages import static_observation
from agent.tools.types import ToolResult


class FeedbackPackingTests(unittest.TestCase):
    def test_shared_declaration_uses_displayed_error_id(self):
        source = "wire q;\nwire r;\n"
        errors = [self.error(declaration_offset=0,
                            source_spans=[{"start": 0, "end": 8}]) for _ in range(111)]
        before = copy.deepcopy(errors)
        self.assertEqual(slang_feedback_excerpts(errors, source, slang_feedback_groups(errors)),
                         [([1], "wire q;\n")])
        self.assertEqual(errors, before)

    def test_selected_groups_do_not_pull_in_omitted_adjacent_code(self):
        source = "wire q;\nwire r;\n"
        errors = [self.error(code="FutureDiagnostic", declaration_offset=start,
                            source_spans=[{"start": start, "end": start + 8}])
                  for start in (0, 8)]
        self.assertEqual(slang_feedback_excerpts(errors, source, [[0]]),
                         [([1], "wire q;\n")])
        self.assertEqual(slang_feedback_excerpts(errors, source, [[1]]),
                         [([2], "wire r;\n")])
        self.assertEqual(slang_feedback_excerpts(errors, source, []), [])

    def test_different_diagnostics_share_only_exact_source_evidence(self):
        source = "wire q;\n" + " " * 610 + "wire q;\n"
        errors = [self.error(code=code, declaration_offset=start,
                            source_spans=[{"start": start, "end": start + 8}])
                  for code, start in (("UnknownA", 0), ("UnknownB", 0), ("UnknownA", 618))]
        self.assertEqual(slang_feedback_excerpts(errors, source, slang_feedback_groups(errors)),
                         [([1, 2], "wire q;\n"), ([3], "wire q;\n")])
        self.assertEqual(slang_feedback_text(errors).count("compiler output:"), 3)

    def test_prompt_references_group_representatives_without_changing_native_notes(self):
        source = "module TopModule;\nwire q;\nendmodule\n"
        start = source.index("wire")
        digest = hashlib.sha256(source.encode()).hexdigest()
        common = dict(source_sha256=digest, declaration_offset=start,
                      source_spans=[{"start": start, "end": start + 8}], excerpts=["wire q;\n"])
        errors = [self.error(**common) for _ in range(12)]
        native = "error: another problem\nq\n^\nnote: preserve this context"
        errors.append(self.error(**common, code="FutureDiagnostic", compiler_diagnostic=native))
        tool = ToolResult("failed", "compiler errors", True, {
            "diagnostic_code": "FODEX-STATIC-SLANG-001", "source_sha256": digest,
            "repair_errors": errors})
        observation = static_observation("attempt_001", digest,
            ToolResult("passed", "supported"), None, semantic_results=[("slang", tool)], source=source)
        bundle = build_messages("task", "", source, "", 60000,
                                repair_response=True, observation=observation)
        content = bundle.messages[-1]["content"]
        self.assertIn("Errors 1, 13:\n", content)
        self.assertNotIn("Errors 1, 2,", content)
        self.assertEqual(content.count(native.replace("\n", "\n  ")), 1)
        self.assertEqual(content.count("compiler output:"), 2)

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

    def test_multiple_groups_share_only_display_guidance(self):
        errors = [self.error() for _ in range(2)] + [
            self.error(identifier="r", declaration_offset=40,
                       compiler_diagnostic="error: cannot assign to a net\nr = 2;\n^")
            for _ in range(3)]
        native = "error: different failure\nr\n^\nnote: related declaration"
        errors.append(self.error(code="FutureDiagnostic", compiler_diagnostic=native))
        before = copy.deepcopy(errors)
        groups = slang_feedback_groups(errors)
        text = slang_feedback_text(errors, groups)
        separate = "\n\n".join(slang_feedback_text(errors, [group]) for group in groups)
        self.assertLess(len(text), len(separate))
        self.assertIn("2 occurrences refer to the same declared net 'q'", text)
        self.assertIn("3 occurrences refer to the same declared net 'r'", text)
        for group in groups:
            self.assertIn(errors[group[0]]["compiler_diagnostic"], text)
        self.assertEqual(text.count("inspect all assignments"), 1)
        self.assertIn("For each group with an occurrence count", text)
        self.assertEqual(errors, before)
        # Budget selection must choose the single-group wording again; no stale
        # shared note or reference to an omitted group may survive.
        selected = slang_feedback_text(errors, groups[:1])
        self.assertNotIn("For each group", selected)
        self.assertNotIn("'r'", selected)
        self.assertEqual(selected,
            "Error 1 [DiagCode(AssignToNet)], compiler output:\n"
            "error: cannot assign to a net\nq = 1;\n^\n\n"
            "2 occurrences refer to the same declared net 'q' with this diagnostic. "
            "One representative is shown; inspect all assignments to this net in Current source. "
            "This grouping does not establish a common root cause.")
        self.assertEqual(slang_feedback_text(errors, []), "")

    def test_large_repair_keeps_all_diagnostics_source_and_positive_output(self):
        source = ("module TopModule(input a, output y);\nwire q;\nalways @* begin\n"
                  + "\n".join(f"q = a; // assignment {i}" for i in range(111))
                  + "\nend\nassign y=q;\nendmodule\n")
        digest = hashlib.sha256(source.encode()).hexdigest()
        errors = [self.error(source_sha256=digest, source_spans=[], excerpts=[], offset=i)
                  for i in range(111)]
        tool = ToolResult("failed", "111 compiler errors", True, {
            "diagnostic_code": "FODEX-STATIC-SLANG-001", "source_sha256": digest,
            "repair_errors": errors})
        observation = static_observation("attempt_001", digest,
            ToolResult("passed", "supported"), None, semantic_results=[("slang", tool)], source=source)
        bundle = build_messages("Required behavior", "", source, "", 60000,
            repair_response=True, observation=observation, model_context_tokens=32768,
            reserved_output_tokens=20480, max_context_tokens=60000)
        content = "\n".join(m["content"] for m in bundle.messages)
        self.assertIn(source, content)
        self.assertIn("Required behavior", content)
        self.assertEqual(bundle.manifest["packing"]["slang_errors_included"], 111)
        self.assertEqual(bundle.manifest["packing"]["slang_groups_included"], 1)
        self.assertLessEqual(bundle.manifest["estimated_input_tokens"] +
                             bundle.manifest["reserved_output_tokens"], 32768)
        self.assertGreater(Limits(model_context_tokens=32768).output_tokens_for(
            600, bundle.manifest["estimated_input_tokens"]), 0)

    def test_output_reserve_yields_to_complete_mandatory_input(self):
        prompt = "Required behavior. " * 900
        bundle = build_messages(prompt, "", "", "", 60000,
                                model_context_tokens=32768, reserved_output_tokens=20480)
        self.assertIn(prompt, bundle.messages[-1]["content"])
        reserve = bundle.manifest["reserved_output_tokens"]
        self.assertGreater(reserve, 0)
        self.assertLess(reserve, 20480)
        self.assertLessEqual(bundle.manifest["estimated_input_tokens"] + reserve, 32768)

    def test_overflowing_unknown_diagnostics_leave_output_and_explicit_inventory(self):
        source = "module TopModule; endmodule"
        digest = hashlib.sha256(source.encode()).hexdigest()
        errors = [self.error(code="FutureDiagnostic", source_sha256=digest,
                  declaration_offset=0,
                  source_spans=[{"start": 0, "end": len(source)}], excerpts=[source],
                  compiler_diagnostic=f"error: problem {i}\n" + "x" * 400 + "\nnote: related object")
                  for i in range(100)]
        tool = ToolResult("failed", "compiler errors", True, {
            "diagnostic_code": "FODEX-STATIC-SLANG-001", "source_sha256": digest,
            "repair_errors": errors})
        observation = static_observation("attempt_001", digest,
            ToolResult("passed", "supported"), None, semantic_results=[("slang", tool)], source=source)
        bundle = build_messages("task", "", source, "", 60000, repair_response=True,
            observation=observation, model_context_tokens=32768, reserved_output_tokens=20480)
        packing = bundle.manifest["packing"]
        content = bundle.messages[-1]["content"]
        self.assertGreater(packing["slang_errors_included"], 0)
        self.assertGreater(packing["slang_errors_omitted"], 0)
        self.assertEqual(packing["slang_errors_included"] + packing["slang_errors_omitted"], 100)
        self.assertEqual(content.count("note: related object"), packing["slang_errors_included"])
        self.assertIn("Omitted diagnostic counts", content)
        self.assertNotIn("## Source excerpts", content)
        self.assertEqual(bundle.manifest["reserved_output_tokens"], 20480)
        self.assertEqual(len(errors), 100)

    def test_mandatory_overflow_is_context_failure_not_truncation(self):
        with self.assertRaises(ContextBudgetExceeded) as raised:
            build_messages("x" * 32768, "", "", "", 60000,
                           model_context_tokens=32768, reserved_output_tokens=20480)
        self.assertTrue(raised.exception.manifest["over_token_budget"])
        self.assertEqual(raised.exception.manifest["model_context_tokens"], 32768)

    def test_mandatory_stage_instructions_are_not_silently_discarded(self):
        # Conditional packs have their own selection tests; arbitrary stage
        # instructions are mandatory and must never be silently discarded.
        with self.assertRaises(ContextBudgetExceeded):
            build_messages("task", "", "", "", 60000, stage_instructions="s" * 32768,
                           model_context_tokens=32768, reserved_output_tokens=20480)
