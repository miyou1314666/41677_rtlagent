"""Feedback compression and whole-request budgets, without live dependencies."""

import copy
import hashlib
import unittest

from tests.prompt_assertions import assert_numbered_source

from agent.context.observation import (slang_feedback_excerpts, slang_feedback_groups,
                                       slang_feedback_text, slang_shared_excerpts, slang_feedback_sections)
from agent.context.prompts import build_messages
from agent.run.context_metrics import ContextBudgetExceeded
from agent.solver.runtime import Limits
from agent.solver.stages import static_observation
from agent.tools.types import ToolResult


class FeedbackPackingTests(unittest.TestCase):
    def test_group_evidence_and_edit_precede_next_diagnostic(self):
        source = "a = b;\nc = d;\n"
        records = [self.located_error(source, line, code=code, required_change=edit)
                   for line, code, edit in (("a = b;", "First", "Correct b."),
                                            ("c = d;", "Second", "Correct d."))]
        before = copy.deepcopy(records)
        errors, warnings = slang_feedback_sections(
            records, [], source=source, error_groups=[[0], [1]],
            include_declarations=True, warning_review=False)
        self.assertLess(errors.index("### Error 1: First"), errors.index("a = b;"))
        self.assertLess(errors.index("a = b;"), errors.index("Required edit: Correct b."))
        self.assertLess(errors.index("Correct b."), errors.index("### Error 2: Second"))
        self.assertLess(errors.index("### Error 2: Second"), errors.index("c = d;"))
        self.assertEqual(warnings, "")
        self.assertEqual(records, before)

    def test_cross_severity_shared_evidence_and_edits_are_not_repeated(self):
        source = "a = b;\n"
        first = self.located_error(source, "a = b;", required_change="Check b.")
        second = {**first, "code": "Second"}
        warning = {**first, "severity": "warning", "required_change": "",
                   "compiler_diagnostic": first["compiler_diagnostic"].replace("error:", "warning:")}
        errors, warnings = slang_feedback_sections(
            [first, second], [warning], source=source, error_groups=[[0], [1]],
            include_declarations=False, warning_review=False)
        self.assertEqual((errors + warnings).count("a = b;"), 1)
        self.assertIn("Error 1, Error 2, Warning 1:\n", errors)
        self.assertEqual(errors.count("Required edit: Check b."), 1)
        self.assertIn("Error 1, Error 2:\nRequired edit: Check b.", errors)
        self.assertIn("Warning 1", warnings)

    def test_long_overlapping_declarations_merge_without_repeating_code(self):
        source = "a" * 900
        records = [{"source_spans": [{"start": start, "end": end}]}
                   for start, end in ((0, 700), (0, 700), (600, 900))]
        self.assertEqual(slang_feedback_excerpts(records, source, [[0], [1], [2]]),
                         [([1, 2, 3], source)])

    def test_range_ending_at_next_line_does_not_include_that_line(self):
        source = "a = b;\nc = d;\n"
        record = self.located_error(source, "a = b;", ranges=[{"start": 0, "end": 7}])
        regions = []
        text = slang_feedback_text([record], source=source, regions=regions)
        self.assertIn("cannot select range", text)
        self.assertEqual([(start, end) for start, end, *_ in regions], [(0, 6)])

    def located_error(self, source, line, **changes):
        return {"code": "DiagCode(RangeOOB)", "severity": "error",
                "message": "cannot select range", "arguments": ["6", "0"],
                "offset": source.index(line),
                "source_sha256": hashlib.sha256(source.encode()).hexdigest(),
                "compiler_diagnostic": f"error: cannot select range\n{line}\n^~~~",
                **changes}

    def test_shared_source_deduplicates_messages_and_cross_severity_code(self):
        source = "module TopModule;\nmem0 = din[6:0];\nmem1 = din[6:0];\nendmodule\n"
        lines = source.splitlines()[1:3]
        errors = [self.located_error(source, line) for line in lines]
        warning = self.located_error(source, lines[0], severity="warning",
            code="DiagCode(CannotIndexScalar)", message="scalar cannot be indexed",
            compiler_diagnostic="warning: scalar cannot be indexed\nmem0 = din[6:0];\n^~~~")
        before = copy.deepcopy(errors)
        regions = []
        text = slang_feedback_text(errors, source=source, regions=regions)
        text += slang_feedback_text([warning], source=source, regions=regions)
        excerpts = slang_shared_excerpts(regions, source)
        self.assertEqual(text.count("cannot select range"), 1)
        for label in ("Error 1", "Error 2", "Warning 1"):
            self.assertIn(label, text)
            self.assertIn(label, excerpts)
        for line in lines:
            self.assertEqual(excerpts.count(line), 1)
        self.assertEqual(errors, before)

    def test_compact_groups_preserve_arguments_and_specific_actions(self):
        source = "a = b;\n"
        base = self.located_error(source, "a = b;")
        for change in ({"arguments": ["8", "0"]},
                       {"required_change": "Preserve the declared width."},
                       {"code": "OtherError"}, {"message": "different error"}):
            with self.subTest(change=change):
                self.assertEqual(slang_feedback_groups([base, {**base, **change}], source=source),
                                 [[0], [1]])
        records = [{**base, "required_change": "Preserve the declared width."}] * 2
        text = slang_feedback_text(records, source=source, regions=[])
        self.assertEqual(text.count("Preserve the declared width."), 1)
        self.assertIn("Required edit for errors 1, 2", text)

    def test_native_notes_unknown_positions_and_fixits_keep_original_output(self):
        source = "a = b;\n"
        base = self.located_error(source, "a = b;")
        for change in ({"offset": None}, {"source_sha256": "other"},
                       {"compiler_diagnostic": base["compiler_diagnostic"] + "\nnote: declaration\na = b;"},
                       {"compiler_diagnostic": base["compiler_diagnostic"] + "\ninsert missing token"}):
            with self.subTest(change=change):
                record = {**base, **change}
                regions = []
                text = slang_feedback_text([record], source=source, regions=regions)
                self.assertIn(record["compiler_diagnostic"], text)
                self.assertEqual(regions, [])

    def test_identical_code_at_distant_locations_is_not_lost(self):
        source = "a = b;\n" + "\n" * 650 + "a = b;\n"
        records = [self.located_error(source, "a = b;", offset=offset)
                   for offset in (0, source.rindex("a = b;"))]
        regions = []
        text = slang_feedback_text(records, source=source, regions=regions)
        excerpts = slang_shared_excerpts(regions, source)
        self.assertEqual(text.count("cannot select range"), 1)
        self.assertEqual(excerpts.count("a = b;"), 2)
        self.assertIn("Error 1:", excerpts)
        self.assertIn("Error 2:", excerpts)

    def test_shared_code_does_not_expand_optional_neighbor_context(self):
        source = "previous = value;\na = b;\nnext_value = other;\n"
        record = self.located_error(source, "a = b;",
            source_spans=[{"start": 0, "end": len(source)}])
        regions = []
        slang_feedback_text([record], source=source, regions=regions)
        excerpts = slang_shared_excerpts(regions, source)
        self.assertIn("a = b;", excerpts)
        self.assertNotIn("previous = value;", excerpts)
        self.assertNotIn("next_value = other;", excerpts)

    def test_multiline_native_code_needs_complete_location_coverage(self):
        source = "module TopModule;\na = b +\n    c;\nendmodule\n"
        native = "error: cannot select range\na = b +\n    c;\n    ^"
        base = self.located_error(source, "a = b +", compiler_diagnostic=native,
            source_spans=[{"start": 0, "end": len(source)}])
        for ranges in ([], [{"start": source.index("b +"), "end": source.index("c;") + 1}]):
            with self.subTest(ranges=ranges):
                regions = []
                text = slang_feedback_text([{**base, "ranges": ranges}], source=source, regions=regions)
                if ranges:
                    self.assertIn("a = b +\n    c;", slang_shared_excerpts(regions, source))
                else:
                    self.assertIn(native, text)
                    self.assertEqual(regions, [])

    def test_compact_feedback_keeps_multiline_related_declaration(self):
        source = "module TopModule;\nwire signed [7:0]\n    q;\n\nalways @* q = d;\nendmodule\n"
        start, end = source.index("wire"), source.index("q;") + 2
        error = self.located_error(source, "always @* q = d;", code="DiagCode(AssignToNet)",
            identifier="q", declaration_offset=source.index("q;"),
            source_spans=[{"start": start, "end": end}], excerpts=[source[start:end]])
        digest = error["source_sha256"]
        observation = static_observation("attempt_001", digest,
            ToolResult("passed", "supported"), None, semantic_results=[("slang", ToolResult(
                "failed", "compiler errors", True, {"diagnostic_code": "FODEX-STATIC-SLANG-001",
                    "tool": "pyslang", "source_sha256": digest, "repair_errors": [error],
                    "diagnostics": [error]}))], source=source)
        before = copy.deepcopy(observation)
        text = build_messages("task", "", source, "", 100000, repair_response=True,
                              observation=observation).messages[-1]["content"]
        feedback = text.split("## Slang errors", 1)[1]
        assert_numbered_source(self, text, source)
        self.assertIn("Declaration: line 3, column 5", feedback)
        self.assertIn("Current source: line 5, column 1", feedback)
        self.assertNotIn("always @* q = d;", feedback)
        self.assertEqual(observation, before)

    def test_compact_prompt_packing_rebuilds_warning_references(self):
        source = "module TopModule;\na = b;\nc = d;\nendmodule\n"
        digest = hashlib.sha256(source.encode()).hexdigest()
        error = self.located_error(source, "a = b;")
        warning = self.located_error(source, "c = d;", severity="warning", message="unused value",
                                    compiler_diagnostic="warning: unused value\nc = d;\n^~~~")
        observation = static_observation("attempt_001", digest,
            ToolResult("passed", "supported"), None, semantic_results=[("slang", ToolResult(
                "failed", "compiler errors", True, {"diagnostic_code": "FODEX-STATIC-SLANG-001",
                    "tool": "pyslang", "source_sha256": digest, "repair_errors": [error],
                    "diagnostics": [error, warning]}))], source=source)
        full = build_messages("task", "", source, "", 100000, repair_response=True, observation=observation)
        content = full.messages[-1]["content"]
        self.assertLess(content.index("## Current source"), content.index("## Slang compiler feedback"))
        self.assertLess(content.index("## Slang compiler feedback"), content.index("## Repair requirements"))
        self.assertLess(content.index("## Repair requirements"), content.index("## Slang errors"))
        self.assertLess(content.index("## Slang errors"), content.index("## Slang warnings"))
        self.assertEqual(content.count("Use them to correct Current source."), 1)
        self.assertNotIn("external lookup", content)
        self.assertEqual(content.count("Resolve every listed slang compiler error"), 1)
        for internal in ("FODEX-STATIC-SLANG-001", "attempt_001", "- Owner:", "- Stage:"):
            self.assertNotIn(internal, content)
        self.assertNotIn("\n\n\n", content.split("## Slang compiler feedback", 1)[1])
        size = sum(len(m["content"]) for m in full.messages)
        packed = build_messages("task", "", source, "", size - 1, repair_response=True, observation=observation)
        text = packed.messages[-1]["content"]
        self.assertEqual(packed.manifest["packing"]["slang_warnings_included"], 0)
        self.assertNotIn("Warning 1", text)
        self.assertIn("### Error 1:", text)
        self.assertIn("warnings omitted", text)
        self.assertIn("## Slang compiler feedback", text)
        self.assertEqual(text.count("Resolve every listed slang compiler error"), 1)
        self.assertNotIn("Fix the reported errors in Current source", text)

    def test_warning_review_retains_guidance_with_shared_code(self):
        source = "module TopModule;\nwire q = 2'd4;\nendmodule\n"
        digest = hashlib.sha256(source.encode()).hexdigest()
        codes = ["DiagCode(ConstantConversion)", "DiagCode(VectorLiteralOverflow)"]
        records = [self.located_error(source, "wire q = 2'd4;", severity="warning", code=code,
            message="value truncated", compiler_diagnostic="warning: value truncated\nwire q = 2'd4;\n         ^~~~")
            for code in codes]
        observation = {"candidate_hash": "sha256:" + digest, "outcome": "passed",
            "warning_review_codes": codes, "source_diagnostics": [{"evidence": {
                "tool": "pyslang", "source_sha256": digest, "diagnostics": records}}]}
        text = build_messages("task", "", source, "", 100000, repair_response=True,
                              observation=observation).messages[-1]["content"]
        assert_numbered_source(self, text, source)
        self.assertEqual(text.count("wire q = 2'd4;"), 1)
        for number in (1, 2):
            self.assertIn(f"Warning {number}: Current source: line 2, column 1", text)
        self.assertIn("return Current source unchanged", text)
        self.assertIn("destination width and signedness", text)
        self.assertIn("Correct the constant or width to match the specified value", text)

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

    def test_prompt_references_shared_declarations_without_changing_native_notes(self):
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
        assert_numbered_source(self, content, source)
        self.assertIn("Declaration: line 2, column 1", content)
        self.assertEqual(content.count(native), 1)
        self.assertEqual(content.count("### Error 13: FutureDiagnostic"), 1)
        for index in range(1, 13):
            block = content.split(f"Error {index}:\n", 1)[1].split("\n\n", 1)[0]
            self.assertIn("q = 1;\n^", block)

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
        self.assertEqual(text.count("cannot assign to a net"), 1)
        for index, error in enumerate(errors, 1):
            self.assertIn(f"Error {index}:\n" + error["compiler_diagnostic"].split("\n", 1)[1], text)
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

    def test_fallback_groups_keep_locations_and_share_required_edits(self):
        instruction = "Preserve the required output timing."
        errors = [self.error(offset=i, required_change=instruction,
                            compiler_diagnostic=f"error: cannot assign to a net\nq = {i};\n^")
                  for i in range(2)] + [
            self.error(identifier="r", declaration_offset=40, offset=i + 2,
                       required_change=instruction,
                       compiler_diagnostic=f"error: cannot assign to a net\nr = {i};\n^")
            for i in range(3)]
        native = "error: different failure\nr\n^\nnote: related declaration"
        errors.append(self.error(code="FutureDiagnostic", compiler_diagnostic=native))
        before = copy.deepcopy(errors)
        groups = slang_feedback_groups(errors)
        text = slang_feedback_text(errors, groups)
        separate = "\n\n".join(slang_feedback_text(errors, [group]) for group in groups)
        self.assertLess(len(text), len(separate))
        self.assertIn("2 occurrences refer to the same declared net 'q'", text)
        self.assertIn("3 occurrences refer to the same declared net 'r'", text)
        for index, error in enumerate(errors[:5], 1):
            self.assertIn(f"Error {index}:\n" + error["compiler_diagnostic"].split("\n", 1)[1], text)
        self.assertIn(native, text)
        self.assertEqual(text.count(instruction), 1)
        self.assertIn("Required edit for errors 1, 2, 3, 4, 5", text)
        self.assertNotIn("representative", text)
        self.assertEqual(errors, before)
        # Budget selection must leave no references to omitted groups.
        selected = slang_feedback_text(errors, groups[:1])
        self.assertNotIn("For each group", selected)
        self.assertNotIn("'r'", selected)
        self.assertIn("Error 1:\nq = 0;\n^", selected)
        self.assertIn("Error 2:\nq = 1;\n^", selected)
        self.assertIn("Required edit for errors 1, 2: " + instruction, selected)
        self.assertNotIn("Error 3", selected)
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
        assert_numbered_source(self, content, source)
        self.assertIn("Required behavior", content)
        self.assertEqual(bundle.manifest["packing"]["slang_errors_included"], 111)
        self.assertEqual(bundle.manifest["packing"]["slang_groups_included"], 111)
        self.assertLessEqual(bundle.manifest["estimated_input_tokens"] +
                             bundle.manifest["reserved_output_tokens"], 32768)
        self.assertGreater(Limits(model_context_tokens=32768).output_tokens_for(
            600, bundle.manifest["estimated_input_tokens"]), 0)

    def test_large_net_group_can_trim_individual_occurrences(self):
        instruction = "Preserve the required output timing."
        for indent in ("    ", "\t"):
            source = ("module TopModule(input a, output y);\nwire q;\nalways @* begin\n"
                      + "\n".join(indent + f"q = a; // assignment {i:03} " + "context " * 12
                                  for i in range(40))
                      + "\nend\nassign y=q;\nendmodule\n")
            digest = hashlib.sha256(source.encode()).hexdigest()
            lines = source.splitlines()[3:43]
            errors = [self.error(source_sha256=digest, offset=source.index(line),
                declaration_offset=source.index("q;"), required_change=instruction,
                compiler_diagnostic="error: cannot assign to a net\n"
                    + line.expandtabs(8) + "\n" + " " * len(indent.expandtabs(8)) + "^")
                for line in lines]
            observation = static_observation("attempt_001", digest,
                ToolResult("passed", "supported"), None, semantic_results=[("slang", ToolResult(
                    "failed", "compiler errors", True, {"diagnostic_code": "FODEX-STATIC-SLANG-001",
                        "tool": "pyslang", "source_sha256": digest, "repair_errors": errors,
                        "diagnostics": errors}))], source=source)
            before = copy.deepcopy(observation)
            full = build_messages("task", "", source, "", 100000,
                                  repair_response=True, observation=observation)
            for limits in ({"max_chars": full.manifest["total_chars"] - 2000},
                           {"max_chars": 100000,
                            "model_context_tokens": full.manifest["estimated_input_tokens"] - 1,
                            "reserved_output_tokens": 2048}):
                with self.subTest(indent=indent, limits=limits):
                    bundle = build_messages("task", "", source, "", repair_response=True,
                                            observation=observation, **limits)
                    packing = bundle.manifest["packing"]
                    kept = packing["slang_errors_included"]
                    self.assertGreater(kept, 0)
                    self.assertLess(kept, len(errors))
                    self.assertEqual(kept + packing["slang_errors_omitted"], len(errors))
                    self.assertFalse(bundle.manifest["over_budget"])
                    text = bundle.messages[-1]["content"]
                    assert_numbered_source(self, text, source)
                    feedback = text.split("## Slang errors", 1)[1]
                    self.assertEqual(feedback.count("cannot assign to a net"), 1)
                    self.assertEqual(feedback.count(instruction), 1)
                    self.assertIn("Required edit: " + instruction, feedback)
                    self.assertIn("### Error " + ", ".join(str(i + 1) for i in range(kept))
                                  + ": AssignToNet", feedback)
                    for i in range(len(errors)):
                        if i < kept:
                            self.assertIn(f"Error {i + 1}: Current source: line {i + 4}, column 1", feedback)
                        else:
                            self.assertNotIn(lines[i].expandtabs(8), feedback)
                            self.assertNotRegex(feedback, rf"\bError {i + 1}\b")
                    self.assertIn("Omitted diagnostic counts", feedback)
                    if "model_context_tokens" in limits:
                        self.assertEqual(bundle.manifest["reserved_output_tokens"], 2048)
                        self.assertLessEqual(bundle.manifest["estimated_input_tokens"] + 2048,
                                             limits["model_context_tokens"])
                    self.assertEqual(observation, before)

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

    def test_one_large_message_group_can_drop_occurrences_for_context_budget(self):
        source = "module TopModule;\n" + "".join(
            f"wire [7:0] v{i:03} = data[{i + 8}:{i}]; // " + "context " * 12 + "\n"
            for i in range(40)) + "endmodule\n"
        digest = hashlib.sha256(source.encode()).hexdigest()
        errors = [self.located_error(source, line, code="FutureDiagnostic")
                  for line in source.splitlines()[1:-1]]
        before = copy.deepcopy(errors)
        self.assertEqual(slang_feedback_groups(errors, source=source), [list(range(40))])
        tool = ToolResult("failed", "compiler errors", True, {
            "diagnostic_code": "FODEX-STATIC-SLANG-001", "tool": "pyslang",
            "source_sha256": digest, "repair_errors": errors, "diagnostics": errors})
        observation = static_observation("attempt_001", digest,
            ToolResult("passed", "supported"), None, semantic_results=[("slang", tool)], source=source)

        full = build_messages("task", "", source, "", 100000,
                              repair_response=True, observation=observation)
        limit = full.manifest["total_chars"] - 1000
        bundle = build_messages("task", "", source, "", limit,
                                repair_response=True, observation=observation)
        packing = bundle.manifest["packing"]
        text = bundle.messages[-1]["content"]
        kept = packing["slang_errors_included"]
        self.assertGreater(kept, 0)
        self.assertLess(kept, len(errors))
        self.assertEqual(kept + packing["slang_errors_omitted"], len(errors))
        self.assertLessEqual(sum(len(m["content"]) for m in bundle.messages), limit)
        assert_numbered_source(self, text, source)
        self.assertIn("Omitted diagnostic counts", text)
        for index in range(1, len(errors) + 1):
            pattern = rf"\bError {index}\b"
            if index <= kept:
                self.assertRegex(text, pattern)
            else:
                self.assertNotRegex(text, pattern)
        self.assertEqual(errors, before)
