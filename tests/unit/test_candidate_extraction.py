"""Candidate recovery contracts, without a model or an RTL compiler."""

import unittest

from agent.solver.candidates import CandidateExtraction, extract_candidate
from agent.tools.rtl import check_interface


INTERFACE = "module TopModule(input a, output y);"
TOP = INTERFACE + "\nassign y = a;\nendmodule\n"
HELPER = "module Helper(input a, output y); assign y = a; endmodule\n"


class CandidateExtractionTests(unittest.TestCase):
    def assert_complete(self, response):
        extracted = extract_candidate(response)
        self.assertEqual(extracted.status, "complete")
        self.assertTrue(extracted.source)
        self.assertEqual(extracted.draft, "")
        return extracted.source

    def assert_partial(self, response):
        extracted = extract_candidate(response)
        self.assertEqual(extracted.status, "partial")
        self.assertEqual(extracted.source, "")
        self.assertTrue(extracted.draft)
        self.assertTrue(extracted.reason)
        return extracted.draft

    def test_tool_repair_constructor_remains_complete(self):
        extracted = CandidateExtraction(TOP, "tool_repair")
        self.assertEqual(extracted.status, "complete")
        self.assertEqual(extracted.source, TOP)
        self.assertEqual(extracted.draft, "")

    def test_complete_module_survives_missing_or_extra_fences(self):
        responses = (
            TOP,
            "```verilog\n" + TOP + "```",
            "```systemverilog\n" + TOP,
            "```\n```sv\n" + TOP + "```\n```",
            TOP + "```",
        )
        for response in responses:
            with self.subTest(response=response):
                source = self.assert_complete(response)
                self.assertIn(TOP.strip(), source)
                self.assertNotIn("```", source)

    def test_bare_module_is_recovered_from_explanatory_text(self):
        source = self.assert_complete(
            "Here is the implementation: " + TOP + "This implements the requested behavior.")
        self.assertIn(TOP.strip(), source)
        self.assertNotIn("Here is the implementation", source)
        self.assertNotIn("This implements", source)

    def test_prose_module_word_cannot_create_an_unclosed_unit(self):
        for code in (TOP, "```verilog\n" + TOP + "```"):
            response = "Here is the module implementation:\n" + code + "\nThis module connects a to y."
            with self.subTest(code=code):
                source = self.assert_complete(response)
                self.assertIn(TOP.strip(), source)
                self.assertNotIn("module implementation", source)
                self.assertNotIn("This module", source)

    def test_distinct_modules_across_fences_are_preserved(self):
        top = TOP.replace("assign y = a;", "Helper h(a, y);")
        source = self.assert_complete(
            "```verilog\n" + top + "```\nHelper implementation:\n```sv\n" + HELPER + "```")
        self.assertIn(top.strip(), source)
        self.assertIn(HELPER.strip(), source)
        self.assertNotIn("Helper implementation", source)

    def test_split_module_preserves_all_statements(self):
        for nested in ("", "module Child; endmodule\n"):
            with self.subTest(nested=nested):
                body = nested + "assign y = a;"
                response = ("```verilog\n" + INTERFACE + "\n```\n"
                            "```verilog\n" + body + "\n```\n"
                            "```verilog\nendmodule\n```")
                source = self.assert_complete(response)
                self.assertIn(INTERFACE, source)
                self.assertIn(body, source)
                self.assertEqual(source.count("endmodule"), 2 if nested else 1)

    def test_compilation_unit_context_and_labels_are_preserved(self):
        parts = (
            "`timescale 1ns/1ps",
            "`default_nettype none",
            "package Values; parameter W = 1; endpackage : Values",
            "import Values::*;",
            "interface Bus; wire value; endinterface : Bus",
            '(* keep_hierarchy = "yes" *)',
            HELPER.strip() + " : Helper",
            TOP.strip() + " : TopModule",
            "`default_nettype wire",
        )
        code = "\n".join(parts)
        for response in (code, "```systemverilog\n" + code + "\n```"):
            with self.subTest(fenced=response.startswith("```")):
                source = self.assert_complete(response)
                for part in parts:
                    self.assertIn(part, source)

    def test_explicit_thinking_end_selects_only_the_final_answer(self):
        response = (
            "An unfinished draft follows.\n```verilog\nmodule Draft;\n```\n"
            "</think>\n```verilog\n" + TOP + "```"
        )
        source = self.assert_complete(response)
        self.assertIn(TOP.strip(), source)
        self.assertNotIn("Draft", source)
        self.assertNotIn("think", source)

    def test_thinking_draft_diff_cannot_reject_complete_final_answer(self):
        response = (
            "```diff\n--- previous.sv\n+++ proposed.sv\n@@ -1 +1 @@\n-old\n+new\n```\n"
            "</think>\n```verilog\n" + TOP + "```"
        )
        source = self.assert_complete(response)
        self.assertIn(TOP.strip(), source)
        self.assertNotIn("previous.sv", source)

    def test_explicit_reasoning_is_not_lexed_as_rtl(self):
        code = TOP.replace("assign y = a;", 'localparam NOTE = "</think>";\nassign y = a;')
        for prose in ('We need a "module', 'The comment /* can appear in RTL.'):
            with self.subTest(prose=prose):
                response = "<think>" + prose + "</think>\n```verilog\n" + code + "```"
                self.assertEqual(self.assert_complete(response), code)

    def test_thinking_marker_in_string_or_comment_does_not_cut_source(self):
        notes = (
            'localparam NOTE = "</think>";',
            "// </think>",
            "/* </think> */",
        )
        for note in notes:
            with self.subTest(note=note):
                code = INTERFACE + "\n" + note + "\nassign y = a;\nendmodule\n"
                source = self.assert_complete("```verilog\n" + code + "```")
                self.assertIn(code.strip(), source)

    def test_complete_top_with_unclosed_helper_is_entirely_a_draft(self):
        partial_helper = "module Helper(input a, output y);\nassign y ="
        response = "```verilog\n" + TOP + "```\n```sv\n" + partial_helper
        draft = self.assert_partial(response)
        self.assertIn(TOP.strip(), draft)
        self.assertIn(partial_helper, draft)
        self.assertEqual(draft.count("endmodule"), 1)

    def test_complete_helper_with_unclosed_top_is_preserved_for_completion(self):
        partial_top = INTERFACE + "\nHelper h(a, y);"
        draft = self.assert_partial(HELPER + partial_top)
        self.assertIn(HELPER.strip(), draft)
        self.assertIn(partial_top, draft)
        self.assertEqual(draft.count("endmodule"), 1)

    def test_unclosed_module_is_not_completed_by_the_extractor(self):
        partial = INTERFACE + "\nassign y ="
        draft = self.assert_partial("```verilog\n" + partial + "\n```")
        self.assertIn(partial, draft)
        self.assertNotIn("endmodule", draft)
        self.assertNotIn("```", draft)

    def test_comments_strings_and_escaped_names_cannot_close_a_module(self):
        false_closures = (
            '// endmodule',
            '/* endmodule */',
            'localparam NOTE = "endmodule";',
            'wire \\endmodule ;',
        )
        for false_closure in false_closures:
            with self.subTest(false_closure=false_closure):
                draft = self.assert_partial(INTERFACE + "\n" + false_closure)
                self.assertIn(false_closure, draft)

    def test_unclosed_comment_or_string_cannot_supply_module_end(self):
        for tail in ('/* unfinished comment: endmodule', 'localparam NOTE = "endmodule'):
            with self.subTest(tail=tail):
                draft = self.assert_partial(INTERFACE + "\n" + tail)
                self.assertIn(tail, draft)

    def test_noncode_module_words_do_not_add_units(self):
        code = (INTERFACE + '\nlocalparam NOTE = "module Phantom; endmodule";\n'
                '// module Ghost; endmodule\n'
                '/* module Missing; */\n'
                'wire \\module ; wire \\endmodule ;\n'
                'assign y = a;\nendmodule\n')
        self.assertIn(code.strip(), self.assert_complete(code))

    def test_continued_macro_body_cannot_create_an_unclosed_unit(self):
        macro = "`define UNUSED_DECLARATION \\\nmodule Phantom;\n"
        source = self.assert_complete(macro + TOP)
        self.assertIn(macro.strip(), source)
        self.assertIn(TOP.strip(), source)

    def test_empty_response_has_no_candidate_or_draft(self):
        for response in ("", "No RTL was produced.", "// module Ghost; endmodule",
                         '"module Ghost; endmodule"'):
            with self.subTest(response=response):
                extracted = extract_candidate(response)
                self.assertEqual(extracted.status, "empty")
                self.assertEqual(extracted.source, "")
                self.assertEqual(extracted.draft, "")
                self.assertTrue(extracted.reason)

    def test_unknown_language_fence_cannot_supply_a_candidate(self):
        extracted = extract_candidate("```python\n" + TOP + "```")
        self.assertEqual(extracted.status, "empty")
        self.assertEqual(extracted.source, "")
        self.assertEqual(extracted.draft, "")

    def test_diff_is_format_feedback_without_applying_patch(self):
        diff = "--- previous.sv\n+++ revised.sv\n@@ -1 +1 @@\n-old\n+new\n"
        for response in (diff, "```diff\n" + diff + "```",
                         "```verilog\n" + TOP + "```\n```diff\n" + diff + "```"):
            with self.subTest(response=response):
                extracted = extract_candidate(response)
                self.assertEqual(extracted.status, "empty")
                self.assertEqual(extracted.source, "")
                self.assertEqual(extracted.draft, "")
                self.assertIn("Return the complete corrected RTL", extracted.reason)

    def test_duplicate_tops_reach_existing_structure_check(self):
        alternative = TOP.replace("assign y = a;", "assign y = ~a;")
        source = self.assert_complete("```verilog\n" + TOP + "```\n```sv\n" + alternative + "```")
        self.assertIn(TOP.strip(), source)
        self.assertIn(alternative.strip(), source)
        checked = check_interface(source, "", INTERFACE, "TopModule")
        self.assertEqual(checked.status, "failed")
        self.assertEqual(checked.evidence["module"], "TopModule")


if __name__ == "__main__":
    unittest.main()
