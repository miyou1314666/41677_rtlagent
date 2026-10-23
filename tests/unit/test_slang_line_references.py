"""Slang locations refer to the unchanged candidate's physical source lines."""

from copy import deepcopy
import hashlib
import unittest

from agent.context.observation import (
    WARNING_REVIEW_GUIDANCE, slang_feedback_groups, slang_feedback_sections,
)


class SlangLineReferenceTests(unittest.TestCase):
    def record(self, source, statement, *, severity="error", code="AssignToNet"):
        return {
            "source_sha256": hashlib.sha256(source.encode()).hexdigest(),
            "severity": severity, "code": f"DiagCode({code})",
            "offset": source.index(statement), "message": "reported diagnostic",
            "compiler_diagnostic": f"{severity}: reported diagnostic\n{statement}\n^\n",
        }

    def render(self, source, errors=(), warnings=(), **kwargs):
        return slang_feedback_sections(
            list(errors), list(warnings), source=source,
            error_groups=slang_feedback_groups(list(errors), source=source),
            include_declarations=kwargs.pop("include_declarations", True),
            warning_review=bool(warnings), line_references=kwargs.pop("line_references", True),
            **kwargs,
        )

    def test_bound_code_is_replaced_by_location_without_losing_instruction(self):
        source = "module m;\nwire y;\ninitial y = 1;\nendmodule\n"
        record = self.record(source, "initial y = 1;")
        record.update(declaration_offset=source.index("y;"),
                      required_change="Correct the declaration without changing the assignment.")
        before = deepcopy(record)
        for include_declarations in (True, False):
            text, _ = self.render(source, [record], include_declarations=include_declarations)
            self.assertIn("reported diagnostic", text)
            self.assertIn("Current source: line 3, column 1.", text)
            self.assertIn("Declaration: line 2, column 6.", text)
            self.assertIn(record["required_change"], text)
            self.assertNotIn("initial y = 1;", text)
            self.assertNotIn("```", text)
        self.assertEqual(record, before)

    def test_default_display_keeps_native_source(self):
        source = "module m;\nwire y;\ninitial y = 1;\nendmodule\n"
        record = self.record(source, "initial y = 1;")
        text, _ = self.render(source, [record], line_references=False)
        self.assertIn("initial y = 1;", text)
        self.assertNotIn("Current source: line", text)

    def test_warning_guidance_and_distinct_locations_survive_grouping(self):
        source = "module m;\nassign y = 2'd8;\n\nassign z = 2'd8;\nendmodule\n"
        warnings = [self.record(source, line, severity="warning", code="VectorLiteralOverflow")
                    for line in ("assign y = 2'd8;", "assign z = 2'd8;")]
        _, text = self.render(source, warnings=warnings)
        self.assertIn("### Warning 1, 2", text)
        self.assertEqual(text.count("reported diagnostic"), 1)
        self.assertIn("Warning 1: Current source: line 2, column 1.", text)
        self.assertIn("Warning 2: Current source: line 4, column 1.", text)
        guide = WARNING_REVIEW_GUIDANCE["DiagCode(VectorLiteralOverflow)"]
        self.assertEqual(text.count(guide), 1)
        self.assertNotIn("assign y", text)
        self.assertNotIn("assign z", text)

    def test_unbound_or_invalid_offsets_retain_native_output(self):
        source = "module m;\ninitial y = 1;\nendmodule\n"
        for changes in ({"source_sha256": "stale"}, {"offset": True},
                        {"offset": -1}, {"offset": len(source)}, {"offset": None}):
            with self.subTest(changes=changes):
                record = self.record(source, "initial y = 1;")
                record.update(changes)
                text, _ = self.render(source, [record])
                self.assertIn(record["compiler_diagnostic"].rstrip(), text)
                self.assertNotIn("Current source: line", text)

    def test_notes_and_fixits_stay_complete_with_only_proven_main_location(self):
        source = "module m;\ninitial y = 1;\nendmodule\n"
        for extra in ("note: previous declaration is in include.sv:8\nwire y;\n     ^\n",
                      "fix-it: insert a declaration here\n"):
            record = self.record(source, "initial y = 1;")
            record["compiler_diagnostic"] += extra
            text, _ = self.render(source, [record])
            self.assertIn(record["compiler_diagnostic"].rstrip(), text)
            self.assertIn("Current source: line 2, column 1.", text)
            self.assertNotIn("Declaration:", text)

    def test_physical_lines_preserve_blank_lines_and_non_newline_whitespace(self):
        for newline in ("\n", "\r\n", "\r"):
            with self.subTest(newline=repr(newline)):
                statement = "initial\fy = 1;"
                source = newline.join(["module m;", "", "// whitespace\v\f\u2028", statement, "endmodule", ""])
                record = self.record(source, statement)
                text, _ = self.render(source, [record])
                self.assertIn("Current source: line 4, column 1.", text)
                self.assertNotIn(statement, text)

    def test_bound_ranges_refer_to_complete_physical_span(self):
        source = "module m;\ninitial y =\n  value;\nendmodule\n"
        record = self.record(source, "initial y =")
        record["ranges"] = [
            {"start": source.index("y ="), "end": source.index("value;") + len("value;")},
            {"start": True, "end": 20}, {"start": 10, "end": len(source) + 1},
        ]
        text, _ = self.render(source, [record])
        self.assertIn("Current source: line 2, column 1; lines 2-3.", text)
        self.assertNotIn("initial y", text)


if __name__ == "__main__":
    unittest.main()
