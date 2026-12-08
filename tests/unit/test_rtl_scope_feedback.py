"""Source-bound feedback for compiler-rejected module-scope assignments."""

import hashlib
from pathlib import Path
import unittest

from agent.tools.rtl_structure import assignment_scope_feedback


HEADER = "module TopModule(input logic clk, input logic a, output logic q);\n"
PROCESS = "always @(posedge clk) begin\n  q <= a;\nend\n"


class AssignmentScopeFeedbackTests(unittest.TestCase):
    def feedback(self, body, target="q <= 1;"):
        source = HEADER + body + "\nendmodule\n"
        position = source.rindex(target)
        line = source[:position].count("\n") + 1
        return source, assignment_scope_feedback(source, line)

    def test_archived_prob091_reports_whole_statement_and_closed_process(self):
        source = (Path(__file__).parents[1] / "fixtures/rtl_structure/set5_on_prob091_after_edit.sv").read_text(encoding="utf-8")
        result = assignment_scope_feedback(source, 43)
        self.assertIsNotNone(result)
        self.assertEqual(result["kind"], "module_scope_assignment")
        self.assertEqual(result["source_sha256"], hashlib.sha256(source.encode()).hexdigest())
        statement = result["statement_span"]
        text = source[statement["start"]:statement["end"]]
        self.assertTrue(text.startswith("q <= (history[7]"))
        self.assertTrue(text.endswith("(history[0] ? 4'h1 : 4'h0);"))
        self.assertIn("module scope", result["error_message"])
        self.assertIn("`always @(posedge clk) begin` is already closed", result["error_message"])
        self.assertIn("assignment to `q` into a procedural block", result["required_change"])
        self.assertNotIn("else", result["required_change"])
        self.assertTrue(any(area["start"] <= statement["start"] < statement["end"] <= area["end"]
                            for area in result["source_spans"]))
        for span, excerpt in zip(result["source_spans"], result["excerpts"]):
            self.assertEqual(excerpt, source[span["start"]:span["end"]])
            self.assertLessEqual(len(excerpt), 600)
        self.assertEqual(result, assignment_scope_feedback(source, 50))
        self.assertIsNone(assignment_scope_feedback(source, 40))

    def test_multiple_processes_only_name_the_immediately_preceding_process(self):
        source, result = self.feedback(PROCESS + "always_comb begin q = a; end\nq <= 1;")
        self.assertIn("preceding `always_comb begin`", result["error_message"])
        self.assertNotIn("posedge", result["error_message"])
        self.assertNotIn("always_comb", result["required_change"])
        _, result = self.feedback(PROCESS + "wire b;\nq <= 1;")
        self.assertNotIn("preceding", result["error_message"])

    def test_single_statement_processes_suppress_scope_inference(self):
        for process in (
            "always @(posedge clk) if(a) q <= 0; else q <= 1;",
            "always @(posedge clk) for(integer i=0;i<1;i=i+1) q <= 1;",
            "always_comb if(a) q = 1; else q = 0;",
            "initial q <= 0;", "final q = 0;", "always @a q <= 0;",
            "initial #10 begin q <= 0; end",
        ):
            with self.subTest(process=process):
                self.assertIsNone(self.feedback(process + "\nq <= 1;")[1])

    def test_comparisons_and_declaration_initializers_are_not_assignments(self):
        for body in (
            "wire f = a <= q;", "assign q = a <= 1;",
            "logic x = (a <= q);", "helper u(.q(a <= q));",
            "always_comb begin if(a <= q) q=1; else q=0; end",
            "always_comb begin case(a <= q) 0:q=0; 1:q=1; endcase end",
            "always @(posedge clk) begin q <= (a <= q); end",
        ):
            source = HEADER + body + "\nendmodule"
            with self.subTest(body=body):
                self.assertIsNone(assignment_scope_feedback(source, 2))

    def test_complex_or_implicit_scopes_do_not_get_a_scope_claim(self):
        for prefix in (
            "generate if(a) begin: g wire b; end endgenerate",
            "if(a) begin: g wire b; end", "for(genvar i=0;i<2;i++) begin: g wire b; end",
            "function f; f=a; endfunction", "task t; q<=0; endtask",
            "initial begin assert(a); end", "clocking cb @(posedge clk); output q; endclocking",
            "specify (a => q) = 1; endspecify", "`define X 1", "`timescale 1ns/1ps",
        ):
            with self.subTest(prefix=prefix):
                self.assertIsNone(self.feedback(prefix + "\n" + PROCESS + "q <= 1;")[1])

    def test_unbalanced_code_and_helper_modules_do_not_get_a_scope_claim(self):
        for body in ("always @(posedge clk) begin q<=0;\nq <= 1;",
                     "helper u(.a(a);\nq <= 1;\n);",
                     "end\nq <= 1;"):
            with self.subTest(body=body):
                self.assertIsNone(self.feedback(body)[1])
        source = HEADER + PROCESS + "q <= 1;\nendmodule\nmodule helper; endmodule"
        self.assertIsNone(assignment_scope_feedback(source, 5))

    def test_opaque_or_unfinished_tokens_and_embedded_semicolons_do_not_form_assignments(self):
        for body in ('\\opaque q <= 1;', '/* unfinished\nq <= 1;',
                     '"unfinished\nq <= 1;', 'q <= f(a; a);'):
            source = HEADER + body + "\nendmodule"
            line = source[:source.rindex("q <=")].count("\n") + 1
            with self.subTest(body=body):
                self.assertIsNone(assignment_scope_feedback(source, line))

    def test_unfinished_module_header_is_not_a_module_item_boundary(self):
        for header in ("module TopModule(input clk;", "module TopModule #(parameter X={1;",
                       "module TopModule #(parameter X=[1;"):
            source = header + "\nq <= 1;\nendmodule"
            with self.subTest(header=header):
                self.assertIsNone(assignment_scope_feedback(source, 2))

    def test_line_shared_with_other_items_does_not_choose_a_statement(self):
        for body in (
            "q <= 1; r <= 1;",
            "wire r; q <= 1;",
            "always_comb begin q = a; end q <= 1;",
            "q <= 1; always_comb begin q = a; end",
            "q <= 1; endmodule",
        ):
            source = HEADER + body + ("" if body.endswith("endmodule") else "\nendmodule")
            with self.subTest(body=body):
                self.assertIsNone(assignment_scope_feedback(source, 2))

    def test_comments_beside_the_only_statement_do_not_create_line_ambiguity(self):
        source = HEADER + "/* before */ q <= 1; // after\nendmodule"
        result = assignment_scope_feedback(source, 2)
        self.assertIsNotNone(result)
        span = result["statement_span"]
        self.assertEqual(source[span["start"]:span["end"]], "q <= 1;")

    def test_comments_strings_labels_and_crlf_keep_exact_source_spans(self):
        source = (HEADER + 'initial begin $display("end; q <= 2;"); end\n'
                  "always_ff @(posedge clk) begin: update\nq <= a;\nend: update\n"
                  "// 中文 begin end always_comb\nq <= (a <= q);\nendmodule\n").replace("\n", "\r\n")
        result = assignment_scope_feedback(source, 7)
        self.assertIsNotNone(result)
        self.assertIn("`always_ff @(posedge clk) begin`", result["error_message"])
        for span, excerpt in zip(result["source_spans"], result["excerpts"]):
            self.assertEqual(source[span["start"]:span["end"]], excerpt)

    def test_unrelated_lines_invalid_lines_and_overlong_assignments_have_no_feedback(self):
        source, _ = self.feedback(PROCESS + "q <= 1;")
        for line in (0, -1, True, 100, 1, 3):
            with self.subTest(line=line):
                self.assertIsNone(assignment_scope_feedback(source, line))
        long_statement = "q <= " + "a + " * 170 + "a;"
        self.assertIsNone(self.feedback(PROCESS + long_statement, long_statement)[1])


if __name__ == "__main__":
    unittest.main()
