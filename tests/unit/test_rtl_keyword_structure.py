"""Offline structural diagnosis and model-feedback regression."""

import hashlib
import unittest
from pathlib import Path

from agent.context.observation import model_observation_view
from agent.context.prompts import messages
from agent.solver.routing import next_stage
from agent.solver.stages import static_observation
from agent.tools.rtl_structure import check_source_structure
from agent.verification.rtl import review_semantics, review_text


HEADER = "module TopModule(input logic clk, input logic a, output logic q);"
BAD = HEADER + "\nalways @(posedge clk) begin\n  if (a) begin\n    q <= 1;\n  end\nendmodule\n"
GOOD = BAD.replace("endmodule", "end\nendmodule")


class StructureTests(unittest.TestCase):
    def test_archived_prob079_missing_process_end(self):
        source = (Path(__file__).parents[1] / "fixtures/rtl_structure/set5_on_prob079.sv").read_text(encoding="utf-8")
        result = check_source_structure(source)
        self.assertEqual(result.status, "failed")
        self.assertTrue(any("always @(posedge clk) begin" in excerpt
                            for excerpt in result.evidence["excerpts"]))
        self.assertTrue(any("endmodule" in excerpt for excerpt in result.evidence["excerpts"]))
        repaired = source.replace("endmodule", "end\nendmodule")
        self.assertEqual(check_source_structure(repaired).status, "passed")

    def test_missing_end_has_source_evidence_without_invented_edit_location(self):
        result = check_source_structure(BAD)
        self.assertEqual(result.status, "failed")
        self.assertEqual(result.evidence["opening"], "begin")
        self.assertEqual(result.evidence["closing"], "endmodule")
        self.assertIn("always @(posedge clk) begin", result.summary)
        self.assertNotIn("line ", result.summary)
        self.assertNotIn("Insert", result.summary)
        self.assertEqual(result.evidence["required_change"],
                         "Close `always @(posedge clk) begin` with `end`. "
                         "Keep every assignment in the process and conditional branch required by "
                         "Original specification, including its clock/reset controls. Do not move "
                         "an assignment outside its process merely to balance the keywords.")
        self.assertNotIn("Correct the nesting", result.summary)
        self.assertIn("Error: " + result.evidence["error_message"], result.summary)
        self.assertIn("Required change: " + result.evidence["required_change"], result.summary)
        self.assertEqual(result.evidence["source_sha256"], hashlib.sha256(BAD.encode()).hexdigest())
        self.assertEqual(check_source_structure(GOOD).status, "passed")

    def test_wrong_extra_missing_and_equal_count_wrong_order(self):
        for body in ("begin endcase", "end", "case(a) 0: q=0; end",
                     "begin case(a) 0: q=0; end endcase"):
            with self.subTest(body=body):
                self.assertEqual(check_source_structure(HEADER + body + " endmodule").status, "failed")
        self.assertEqual(check_source_structure("module x; begin").status, "failed")
        self.assertEqual(check_source_structure("end").status, "failed")

    def test_valid_structures_and_opaque_text(self):
        bodies = [
            "always_comb if(a) q=1; else q=0;",
            "always_comb begin : comb casez(a) 0: begin q=0; end default: q=1; endcase end : comb",
            "generate if(1) begin : g always_comb begin q=a; end end endgenerate",
            "function automatic logic f(input logic a); begin f=a; end endfunction assign q=f(a);",
            "task t; begin q=0; end endtask",
            '// begin case endmodule\nassign q=a; /* end endcase */',
            'initial $display("begin endcase \\\" endmodule");',
            'wire \\begin ; wire \\endcase ; wire my$end; assign q=a;',
            "always_comb begin case(a) 0: case(a) 0:q=0; endcase default:q=1; endcase end",
        ]
        for body in bodies:
            with self.subTest(body=body):
                self.assertEqual(check_source_structure(HEADER + "\n" + body + "\nendmodule").status, "passed")
        self.assertEqual(check_source_structure(GOOD + "\nmodule helper; endmodule").status, "passed")
        self.assertEqual(check_source_structure("`timescale 1ns/1ps\n`default_nettype none\n" + GOOD).status, "passed")

    def test_unsupported_syntax_is_deferred(self):
        for text in ("`ifdef X\nbegin\n`endif", "`BODY", "extern task t;",
                     "initial begin wait fork; end", "assert property (a);",
                     'import "DPI-C" function int f();', "class c; pure virtual task t(); endclass"):
            with self.subTest(text=text):
                self.assertIsNone(check_source_structure(HEADER + text + " endmodule"))

    def test_repair_route_and_actual_prompt_receive_exact_current_evidence(self):
        standalone, interface, _, _ = review_text(BAD, "", HEADER, "TopModule")
        observation = static_observation(
            "attempt_001", hashlib.sha256(BAD.encode()).hexdigest(), standalone, interface,
            semantic_results=review_semantics(BAD, "", "TopModule"), source=BAD)
        view = model_observation_view(observation)
        self.assertEqual(view["diagnostic_codes"], ["FODEX-STATIC-STRUCTURE-001"])
        self.assertIsNone(view["location"])
        self.assertEqual(next_stage("static_check", observation, round_number=1,
                                   round_limit=3, remaining_s=100), "error_memory_retrieval")
        prompt = messages("Implement TopModule.", HEADER, BAD, "", 30000,
                          observation=observation)
        text = "\n".join(item["content"] for item in prompt)
        self.assertIn(BAD.strip(), text)
        self.assertIn("Required change:", text)
        self.assertIn("always @(posedge clk) begin", text)

    def test_bounded_excerpts_and_repeated_blocks(self):
        source = HEADER + "\n" + "always_comb begin q=a; end\n" * 4 + "always_comb begin q=0;\nendmodule"
        result = check_source_structure(source)
        self.assertIn("always_comb begin q=0;", result.summary)
        for excerpt in result.evidence["excerpts"]:
            self.assertIn(excerpt, source)
            self.assertLessEqual(len(excerpt), 600)
        opening = result.evidence["opening_span"]
        self.assertEqual(opening["start"], source.index("always_comb begin q=0;") + len("always_comb "))
        self.assertEqual(source[opening["start"]:opening["end"]], "begin")

    def test_source_spans_are_exact_with_unicode_comments_and_crlf(self):
        source = (HEADER + "\r\n// 开始 begin endmodule\r\n"
                  'initial $display("begin endcase");\r\n'
                  "always @(posedge clk) begin\r\n  q <= a;\r\nendmodule\r\n")
        result = check_source_structure(source)
        self.assertEqual(result.status, "failed")
        evidence = result.evidence
        for name in ("opening", "closing"):
            span = evidence[name + "_span"]
            self.assertEqual(source[span["start"]:span["end"]], evidence[name])
        self.assertEqual(evidence["source_sha256"], hashlib.sha256(source.encode("utf-8")).hexdigest())
        self.assertEqual(len(evidence["source_spans"]), len(evidence["excerpts"]))
        for span, excerpt in zip(evidence["source_spans"], evidence["excerpts"]):
            self.assertEqual(excerpt, source[span["start"]:span["end"]])
        self.assertTrue(any("q <= a;" in excerpt for excerpt in evidence["excerpts"]))

    def test_missing_pair_does_not_choose_between_different_assignment_scopes(self):
        source = (HEADER + "\nalways @(posedge clk) begin\n"
                  "  if (a) begin\n    if (q) begin\n      q <= 1;\n    end\n"
                  "    q <= 0;\n  end\nendmodule\n")
        result = check_source_structure(source)
        self.assertEqual(result.status, "failed")
        # Both repairs balance keywords, but they place q <= 0 in different branches.
        # The source alone cannot establish which behavior the task requires.
        for repaired in (source.replace("endmodule", "end\nendmodule"),
                         source.replace("    q <= 0;", "  end\n    q <= 0;")):
            self.assertEqual(check_source_structure(repaired).status, "passed")
        for instruction in ("Insert", "before `endmodule`", "after `q <= 0;`"):
            self.assertNotIn(instruction, result.summary)
        self.assertIn("Close `always @(posedge clk) begin` with `end`.", result.summary)
        self.assertIn("in the current source", result.summary)

    def test_prob092_names_unclosed_process_and_existing_branch_closures(self):
        source = (Path(__file__).parents[1] / "fixtures/rtl_structure/set5_on_prob092.sv").read_text(encoding="utf-8")
        result = check_source_structure(source)
        self.assertIn("`always @(posedge clk) begin` remains unclosed", result.summary)
        self.assertIn("`endcase` pairs with `case (cmd)`", result.summary)
        self.assertIn("`end` pairs with `else begin`", result.summary)
        self.assertEqual(result.evidence["required_change"],
                         "Close `always @(posedge clk) begin` with `end`. "
                         "Keep every assignment in the process and conditional branch required by "
                         "Original specification, including its clock/reset controls. Do not move "
                         "an assignment outside its process merely to balance the keywords.")
        self.assertNotIn("before `endmodule`", result.summary)

    def test_nested_unclosed_constructs_name_conditions_without_selecting_a_repair_position(self):
        source = HEADER + "\nalways @(posedge clk) begin\nif ((a && q)) begin\nq <= 1;\nendmodule"
        result = check_source_structure(source)
        self.assertIn("`always @(posedge clk) begin` needs `end`; `if ((a && q)) begin` needs `end`", result.summary)
        self.assertEqual(result.evidence["required_change"],
                         "Close `if ((a && q)) begin` with `end`. "
                         "Keep every assignment in the process and conditional branch required by "
                         "Original specification, including its clock/reset controls. Do not move "
                         "an assignment outside its process merely to balance the keywords.")
        self.assertNotIn("before", result.evidence["required_change"])

    def test_header_labels_do_not_extract_keywords_from_dollar_identifiers(self):
        for prefix in ("foo$if(a)", "foo$else", "foo$always", "$if(a)"):
            source = HEADER + "\n" + prefix + " begin\nq <= 1;\nendmodule"
            result = check_source_structure(source)
            with self.subTest(prefix=prefix):
                self.assertIn("`begin` remains unclosed", result.summary)
                self.assertNotIn("`if(a) begin`", result.summary)
                self.assertNotIn("`else begin`", result.summary)
                self.assertNotIn("`always begin`", result.summary)

    def test_deep_unclosed_chain_labels_its_bounded_list(self):
        source = HEADER + "\nalways_comb begin\n" + "if(a) begin\n" * 5 + "q <= 1;"
        result = check_source_structure(source)
        self.assertIn("Innermost 4 open constructs", result.summary)
        self.assertNotIn("close the remaining listed", result.evidence["required_change"])

    def test_long_lines_keep_the_reported_tokens_inside_bounded_exact_excerpts(self):
        source = HEADER + "\n" + " " * 2000 + "begin" + " " * 2000 + "\nendmodule"
        result = check_source_structure(source)
        self.assertEqual(result.status, "failed")
        for token_name in ("opening", "closing"):
            token = result.evidence[token_name + "_span"]
            self.assertTrue(any(span["start"] <= token["start"] < token["end"] <= span["end"]
                                for span in result.evidence["source_spans"]))
        for span, excerpt in zip(result.evidence["source_spans"], result.evidence["excerpts"]):
            self.assertEqual(source[span["start"]:span["end"]], excerpt)
            self.assertLessEqual(len(excerpt), 600)

    def test_extra_closer_and_eof_do_not_invent_a_missing_source_token(self):
        extra = check_source_structure("end")
        self.assertIsNone(extra.evidence["opening_span"])
        self.assertEqual(extra.evidence["closing_span"], {"start": 0, "end": 3})
        unfinished = check_source_structure("module x; begin")
        self.assertEqual(unfinished.evidence["opening_span"], {"start": 10, "end": 15})
        self.assertIsNone(unfinished.evidence["closing_span"])
        self.assertIn("Close the open `begin` with `end`", unfinished.summary)


if __name__ == "__main__":
    unittest.main()
