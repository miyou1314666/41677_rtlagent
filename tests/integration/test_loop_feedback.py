"""Compiler-bound loop context; requires the configured real slang worker."""

import hashlib
import os
from pathlib import Path
import tempfile
import unittest

from agent.context.observation import model_repair_focus
from agent.tools.slang import check_source


@unittest.skipUnless(os.environ.get("FODEX_TEST_STATIC_PYTHON"), "Real pyslang not configured")
class LoopFeedbackTests(unittest.TestCase):
    def check(self, source):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "candidate.sv"
            path.write_bytes(source.encode("utf-8"))
            result = check_source(path, top="TopModule", timeout=20,
                                  python=os.environ["FODEX_TEST_STATIC_PYTHON"])
        self.assertEqual(result.status, "passed", result.summary)
        return result.evidence

    def focus(self, source, evidence, line):
        digest = hashlib.sha256(source.encode()).hexdigest()
        observation = {
            "candidate_hash": "sha256:" + digest, "outcome": "failed",
            "cause": {"actionable": True},
            "diagnostic": {"source_sha256": digest},
            "source_diagnostics": [{"status": "passed", "evidence": evidence}],
        }
        view = {"owner": "candidate", "failed_stage": "synthesize",
                "location": {"file": "solution.sv", "line": line},
                "causal_message": "loop limit exceeded", "diagnostic_codes": []}
        return model_repair_focus(observation, view, source)

    def test_distant_declaration_and_complete_multiline_loop_header(self):
        source = ("module TopModule(output reg [6:0] q);\nreg [6:0] i;\n"
                  + "\n" * 10 + "always @* begin\nq=0;\n"
                  "for (i=0;\ni<=127;\ni=i+1) q=i;\nend\nendmodule\n")
        evidence = self.check(source)
        focus = self.focus(source, evidence, source[:source.index("for (")].count("\n") + 1)
        self.assertEqual(focus["excerpts"], ["reg [6:0] i;", "for (i=0;\ni<=127;\ni=i+1)"])
        self.assertEqual(focus["message"], "loop limit exceeded")
        self.assertIn("0..127", focus["required_change"])
        self.assertIn("wrapping 127 to 0", focus["required_change"])
        self.assertIn("condition can become false", focus["required_change"])
        # Stale semantic evidence cannot supply a declaration.
        evidence["source_sha256"] = "stale"
        self.assertNotIn("reg [6:0] i;", self.focus(
            source, evidence, source[:source.index("for (")].count("\n") + 1)["excerpts"])

    def test_shadowed_variable_uses_local_declaration(self):
        source = ("module TopModule(output reg [6:0] q);\nreg [6:0] i;\n"
                  "always @* begin : local_scope\ninteger i;\nq=0;\n"
                  "for(i=0;i<10;i=i+1) q=i;\nend\nendmodule\n")
        evidence = self.check(source)
        self.assertEqual(self.focus(source, evidence, 6)["excerpts"],
                         ["integer i;", "for(i=0;i<10;i=i+1)"])

    def test_inline_declaration_and_macro_do_not_borrow_module_variable(self):
        for header in ("for(integer i=0;i<10;i=i+1)",
                       "`LOOP"):
            source = ("`define LOOP for(i=0;i<10;i=i+1)\n"
                      "module TopModule(output reg [6:0] q);\ninteger i;\n"
                      "always @* begin\nq=0;\n" + header + " q=i;\nend\nendmodule\n")
            with self.subTest(header=header):
                self.assertEqual(self.check(source)["loop_contexts"], [])

    def test_two_headers_on_same_line_keep_original_excerpt(self):
        source = ("module TopModule(output reg [6:0] q);\ninteger i,j;\n"
                  "always @* begin\nq=0;\n"
                  "for(i=0;i<10;i=i+1) q=i; for(j=0;j<10;j=j+1) q=j;\n"
                  "end\nendmodule\n")
        evidence = self.check(source)
        self.assertEqual(len(evidence["loop_contexts"]), 2)
        self.assertEqual(len(self.focus(source, evidence, 5)["excerpts"]), 1)

    def test_proven_conditions_across_widths_and_directions(self):
        for declaration, header, expected in [
            ("reg [3:0] i;", "for(i=0;i<=15;i=i+1)", "increment from wrapping 15 to 0"),
            ("reg [6:0] i;", "for(i=6;i>=0;i=i-1)", "decrement from wrapping 0 to 127"),
            ("integer i;", "for(i=0;i<=2147483647;i=i+1)", "32-bit signed range"),
        ]:
            with self.subTest(header=header):
                source = (f"module TopModule(output reg [6:0] q);\n{declaration}\n"
                          f"always @* begin\nq=0;\n{header} q=i;\nend\nendmodule\n")
                feedback = self.focus(source, self.check(source), 5)
                self.assertIn(expected, feedback["required_change"])

    def test_terminating_or_unsupported_conditions_get_no_claim(self):
        for header in [
            "for(i=0;i<127;i=i+1)",
            "for(i=6;i>0;i=i-1)",
            "for(i=0;i<=q;i=i+1)",
            "for(i=0;int'(i)<=127;i=i+1)",
            "for(i=0;i+1<=127;i=i+1)",
        ]:
            with self.subTest(header=header):
                source = ("module TopModule(output reg [6:0] q);\nreg [6:0] i;\n"
                          f"always @* begin\nq=0;\n{header} q=i;\nend\nendmodule\n")
                feedback = self.focus(source, self.check(source), 5)
                self.assertEqual(feedback["message"], "loop limit exceeded")
                self.assertIsNone(feedback["required_change"])

    def test_body_exit_is_not_called_an_infinite_loop(self):
        source = ("module TopModule(output reg [6:0] q);\nreg [6:0] i;\n"
                  "always @* begin\nq=0;\n"
                  "for(i=0;i<=127;i=i+1) begin q=i; if(i==3) break; end\nend\nendmodule\n")
        feedback = self.focus(source, self.check(source), 5)
        self.assertEqual(feedback["message"], "loop limit exceeded")
        self.assertIsNone(feedback["required_change"])


if __name__ == "__main__":
    unittest.main()
