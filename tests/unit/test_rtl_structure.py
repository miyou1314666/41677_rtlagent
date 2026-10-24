"""Conservative duplicate-module checks without an RTL compiler or model."""

import unittest

from agent.solver.candidates import extract_candidate
from agent.tools.rtl import check_interface


TOP = "module TopModule(input a, output y); assign y = a; endmodule\n"
INTERFACE = "module TopModule(input a, output y);"


class ModuleStructureTests(unittest.TestCase):
    def check(self, source):
        return check_interface(source, "", INTERFACE, "TopModule")

    def test_two_alternative_answers_are_rejected_with_source_lines(self):
        source = extract_candidate(f"```verilog\n{TOP}```\n```sv\n{TOP}```").source
        result = self.check(source)
        self.assertEqual(result.status, "failed")
        self.assertTrue(result.retryable)
        self.assertEqual(result.evidence,
                         {"module": "TopModule", "declaration_lines": [1, 4]})
        self.assertIn("preserving distinct helper modules", result.summary)

    def test_duplicate_helper_is_also_rejected(self):
        source = (TOP + "module automatic Helper #(parameter W=1) (); endmodule\n"
                  "module static Helper(); endmodule\n")
        result = self.check(source)
        self.assertEqual(result.status, "failed")
        self.assertEqual(result.evidence["module"], "Helper")

    def test_distinct_helpers_across_fences_are_preserved(self):
        helper = "module Helper #(parameter W=1) (); endmodule\n"
        source = extract_candidate(f"```sv\n{helper}```\n```verilog\n{TOP}```").source
        self.assertIn(helper, source)
        self.assertIn(TOP, source)
        self.assertEqual(self.check(source).status, "passed")

    def test_comments_strings_attributes_and_escaped_names_are_not_definitions(self):
        source = (TOP + '// module TopModule(); endmodule\n'
                  '/* module TopModule(); endmodule */\n'
                  '(* note = "module TopModule(); endmodule" *)\n'
                  'module Helper; wire \\module ; wire \\endmodule ; endmodule\n')
        self.assertEqual(self.check(source).status, "passed")

    def test_nonstructural_directives_do_not_hide_duplicates(self):
        source = '`timescale 1ns/1ps\n`default_nettype none\n' + TOP + TOP
        self.assertEqual(self.check(source).status, "failed")

    def test_preprocessing_and_nested_scopes_are_deferred_to_compiler(self):
        sources = (
            TOP + '`ifdef A\nmodule Helper; endmodule\n`else\n'
            'module Helper; endmodule\n`endif\n',
            TOP + '`define DECL module Helper; endmodule\n`DECL\n',
            TOP + 'module Outer1; module Helper; endmodule endmodule\n'
            'module Outer2; module Helper; endmodule endmodule\n',
            TOP + 'extern module Helper();\nmodule Helper(); endmodule\n',
            TOP + 'module \\Helper.name (); endmodule\n',
        )
        for source in sources:
            with self.subTest(source=source):
                self.assertNotEqual(self.check(source).status, "failed")


class AnsiRedeclarationTests(unittest.TestCase):
    def check(self, source):
        return check_interface(source, "", INTERFACE, "TopModule")

    def test_ansi_port_redeclaration_reports_both_original_source_lines(self):
        source = "module TopModule(\ninput a,\noutput y\n);\nreg y;\nendmodule\n"
        result = self.check(source)
        self.assertEqual(result.status, "failed")
        self.assertTrue(result.retryable)
        self.assertEqual(result.evidence, {"module": "TopModule", "port": "y",
                                          "declaration_lines": [3, 5]})
        self.assertIn("ANSI port 'y'", result.summary)

    def test_multiple_names_and_prior_declarations_are_checked(self):
        for kind in ("reg", "wire", "logic"):
            source = INTERFACE + f"\nwire internal;\n{kind} signed [7:0] scratch, y;\nendmodule"
            with self.subTest(kind=kind):
                self.assertEqual(self.check(source).status, "failed")

    def test_redeclaration_after_simple_enum_typedef_is_checked(self):
        source = (
            INTERFACE + "\ntypedef enum logic [1:0] {IDLE, BUSY} state_t;\n"
            "state_t state;\nlogic [2:0] count;\nlogic y;\nendmodule")
        result = self.check(source)
        self.assertEqual(result.status, "failed")
        self.assertEqual(result.evidence["port"], "y")

    def test_procedural_output_repairs_preserve_both_interface_choices(self):
        broken = INTERFACE + "\nreg y;\nalways @* y = a; endmodule"
        result = self.check(broken)
        self.assertEqual(result.status, "failed")
        self.assertIn("if allowed", result.summary)
        self.assertIn("if the port must remain a net", result.summary)
        repairs = (
            "module TopModule(input a, output reg y); always @* y = a; endmodule",
            INTERFACE + "\nreg y_r; assign y = y_r; always @* y_r = a; endmodule",
        )
        for source in repairs:
            with self.subTest(source=source):
                self.assertEqual(self.check(source).status, "passed")

    def test_dollar_identifiers_keep_exact_name_and_source_location(self):
        source = "module TopModule(output y$);\nreg y$;\nendmodule"
        result = check_interface(source, "", "module TopModule(output y$);", "TopModule")
        self.assertEqual(result.status, "failed")
        self.assertEqual(result.evidence["port"], "y$")
        self.assertEqual(result.evidence["declaration_lines"], [1, 2])

    def test_valid_header_types_and_unrelated_locals_are_preserved(self):
        for port in ("output y", "output reg y", "output logic y", "output wire logic y"):
            source = f"module TopModule(input a, {port});\nreg scratch;\nendmodule"
            with self.subTest(port=port):
                self.assertEqual(self.check(source).status, "passed")

    def test_non_ansi_declaration_is_not_rejected(self):
        source = "module TopModule(a,y); input a; output y; reg y; endmodule"
        # A complete non-ANSI interface and its compatible split storage
        # declaration are now supported; neither is an ANSI redeclaration.
        self.assertEqual(self.check(source).status, "passed")

    def test_nested_scopes_and_helpers_do_not_redeclare_top_ports(self):
        bodies = (
            "function f; input y; reg a; begin f=y; end endfunction",
            "task t; reg y; begin y=0; end endtask",
            "generate if (1) begin: g reg y; end endgenerate",
            "initial begin: b reg y; y=0; end",
            "always @* begin: b reg y; y=a; end",
        )
        for body in bodies:
            with self.subTest(body=body):
                self.assertEqual(self.check(INTERFACE + body + " endmodule").status, "passed")
        self.assertEqual(self.check(TOP + "module Helper; reg y; endmodule").status, "passed")

    def test_comments_and_strings_cannot_supply_redeclarations(self):
        source = (INTERFACE + '\n/* reg y; */\n// wire a;\n'
                  'reg scratch; localparam NOTE="reg y;"; endmodule')
        self.assertEqual(self.check(source).status, "passed")

    def test_unsupported_declaration_prefix_and_macros_are_deferred(self):
        bodies = ("`ifdef X\nreg y;\n`endif", "localparam W=1; reg y;",
                  "(* keep = 1 *) reg y;", "wire \\odd.name ; reg y;")
        for body in bodies:
            with self.subTest(body=body):
                self.assertNotEqual(self.check(INTERFACE + body + "\nendmodule").status, "failed")
        source = "module TopModule #(parameter W=1)(input a,output y); reg y; endmodule"
        self.assertEqual(self.check(source).status, "unknown")


if __name__ == "__main__":
    unittest.main()
