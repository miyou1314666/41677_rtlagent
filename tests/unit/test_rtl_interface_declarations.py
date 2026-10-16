"""Literal declaration contracts; no model, simulator or synthesis dependency."""

import unittest

from agent.solver.routing import next_stage
from agent.solver.stages import static_observation
from agent.tools.rtl import check_interface, check_standalone, interface_ports, module_ports


class NonAnsiInterfaceTests(unittest.TestCase):
    EXPECTED = "module TopModule(input signed [0:7] a,b, output [7:0] y);"
    SOURCE = ("module TopModule(y,b,a);\n"
              "input signed [0:7] a,b;\noutput [7:0] y;\nreg [7:0] y;\n"
              "always @* y = a ^ b;\nendmodule")

    def test_literal_interface_and_matching_split_storage(self):
        self.assertEqual(check_interface(
            self.SOURCE, "", self.EXPECTED, "TopModule").status, "passed")
        ports = interface_ports(self.SOURCE, "TopModule")
        self.assertEqual(list(ports), ["y", "b", "a"])
        self.assertEqual(ports["a"].packed_range, (0, 7))
        self.assertTrue(ports["a"].signed)
        # Automatic declaration repair keeps its existing ANSI-only input scope.
        self.assertIsNone(module_ports(self.SOURCE, "TopModule"))

    def test_matching_storage_can_precede_direction_declarations(self):
        source = ("module TopModule(a,y); reg [7:0] y; wire [7:0] a; "
                  "output [7:0] y; input [7:0] a; always @* y=a; endmodule")
        expected = "module TopModule(input [7:0] a, output [7:0] y);"
        self.assertEqual(check_interface(source, "", expected, "TopModule").status, "passed")

    def test_non_ansi_specification_and_ansi_candidate_share_contract(self):
        candidate = self.EXPECTED + " assign y=a^b; endmodule"
        self.assertEqual(check_interface(
            candidate, "", self.SOURCE, "TopModule").status, "passed")

    def test_direction_width_range_and_sign_differences_remain_errors(self):
        for before, after, field, value in (
                ("input signed [0:7] a,b", "input [0:7] a,b", "signed", False),
                ("input signed [0:7] a,b", "input signed [7:0] a,b", "packed_range", [7, 0]),
                ("input signed [0:7] a,b", "input signed [0:3] a,b", "width", 4),
                ("input signed [0:7] a,b", "inout signed [0:7] a,b", "direction", "inout")):
            with self.subTest(field=field):
                result = check_interface(
                    self.SOURCE.replace(before, after), "", self.EXPECTED, "TopModule")
                self.assertEqual(result.status, "failed")
                self.assertTrue(result.retryable)
                changed = {port["name"]: port for port in result.evidence["changed_ports"]}
                self.assertEqual(changed["a"]["actual"][field], value)

    def test_complete_extra_and_missing_ports_are_actionable(self):
        for source, missing, extra in (
                ("module TopModule(a); input a; endmodule", ["y"], []),
                ("module TopModule(a,y,state); input a; output y,state; endmodule", [], ["state"])):
            with self.subTest(source=source):
                result = check_interface(source, "", "module TopModule(input a, output y);", "TopModule")
                self.assertEqual(result.status, "failed")
                self.assertEqual(result.evidence["missing_ports"], missing)
                self.assertEqual(result.evidence["extra_ports"], extra)

    def test_incomplete_and_unsupported_body_declarations_stay_unknown(self):
        bodies = (
            "input a;",                              # y direction absent
            "input a; output y; output y;",          # duplicate direction
            "input a; output y,extra;",              # unlisted public name
            "input a; output y; reg [7:0] y;",        # split type unresolved
            "input a; output signed y; reg y;",      # split signedness unresolved
            "input a; output y; reg y; reg y;",       # duplicate storage
            "input [W-1:0] a; output y;",             # symbolic dimension
            "input [7:0] a [0:1]; output y;",         # unpacked array
            "input a; output integer y;",            # unsupported type
            "input a; output y; reg y=0;",           # initializer unsupported
            "input a; assign y=a; output y;",        # interleaved declaration
            "input a; output y; assign y=a; reg y;",  # late type information
            "input a; output y; function f; input x; f=x; endfunction",
            "input a; output y; generate if (1) begin reg q; end endgenerate",
            "input a; output y; typedef logic t; t q;",
            "input a; output y; tri signed y;",      # unhandled net type
            "input a; output y; var logic y;",
            "input a; output y; enum {A,B} q;",
            "input a; output y; type(a) y;",
            "input a; output y; interconnect y;",
        )
        expected = "module TopModule(input a, output y);"
        for body in bodies:
            with self.subTest(body=body):
                source = f"module TopModule(a,y); {body} endmodule"
                result = check_interface(source, "", expected, "TopModule")
                self.assertEqual(result.status, "unknown")
                self.assertFalse(result.retryable)
                self.assertTrue(result.evidence["requires_candidate_diagnostics"])

    def test_alias_empty_duplicate_and_conditional_headers_are_not_inferred(self):
        for header in (".a(a),.y(y)", "{a},y", "a,,y", "a,a,y"):
            with self.subTest(header=header):
                self.assertIsNone(interface_ports(
                    f"module TopModule({header}); input a; output y; endmodule", "TopModule"))
        self.assertIsNone(interface_ports("`ifdef USE\n" + self.SOURCE + "\n`endif", "TopModule"))
        self.assertIsNone(interface_ports("module Outer; " + self.SOURCE + " endmodule", "TopModule"))

    def test_compilation_unit_type_alias_is_not_ignored(self):
        source = ("typedef logic signed [7:0] word_t; "
                  "module TopModule(a); input [7:0] a; word_t a; endmodule")
        self.assertIsNone(interface_ports(source, "TopModule"))

    def test_helpers_do_not_supply_or_override_top_declarations(self):
        helper = "module Helper(a,y); input [2:0] a; output [2:0] y; endmodule\n"
        for source in (helper + self.SOURCE, self.SOURCE + "\n" + helper):
            self.assertEqual(check_interface(source, "", self.EXPECTED, "TopModule").status, "passed")
        incomplete = "module TopModule(a,y); input a; endmodule\n" + helper
        self.assertIsNone(interface_ports(incomplete, "TopModule"))


class DiagnosticEligibilityTests(unittest.TestCase):
    def test_closed_helpers_with_nonliteral_names_do_not_obscure_top(self):
        expected = "module TopModule(input a, output y);"
        top = expected + " assign y=a; endmodule"
        for helper in (
                "module \\helper (); endmodule\n",
                "module automatic \\helper (); endmodule\n",
                "`define HELPER Helper\nmodule `HELPER(); endmodule\n",
                "module Helper import p::*; (); endmodule\n"):
            with self.subTest(helper=helper):
                result = check_interface(helper + top, "", expected, "TopModule")
                self.assertEqual(result.status, "passed")
                self.assertEqual(interface_ports(helper + top, "TopModule"),
                                 interface_ports(top, "TopModule"))

    def test_unknown_outer_module_name_does_not_make_nested_top_public(self):
        expected = "module TopModule(input a, output y);"
        top = expected + " endmodule"
        for outer in ("module \\outer ();", "module `OUTER();",
                      "module automatic \\outer ();", "module Outer import p::*; ();"):
            with self.subTest(outer=outer):
                source = outer + "\n" + top + "\nendmodule"
                result = check_interface(source, "", expected, "TopModule")
                self.assertEqual(result.status, "unknown")
                self.assertFalse(result.retryable)
                self.assertIsNone(interface_ports(source, "TopModule"))

    def test_preprocessing_uncertainty_retains_diagnostic_route(self):
        expected = "module TopModule(input a, output y);"
        candidates = (
            "`define TOP TopModule\nmodule `TOP(input a, output y); endmodule",
            "`define UNUSED 1\nmodule TopModule(input a); endmodule",
        )
        for source in candidates:
            with self.subTest(source=source):
                result = check_interface(source, "", expected, "TopModule")
                self.assertEqual(result.status, "unknown")
                self.assertFalse(result.retryable)
                self.assertTrue(result.evidence["expected_supported"])
                observation = static_observation(
                    "attempt_001", "0" * 64, check_standalone(source), result, source=source)
                self.assertTrue(observation["eligible_for_diagnostics"])
                self.assertFalse(observation["eligible_for_vivado"])
                self.assertEqual(next_stage(
                    "static_check", observation, round_number=1, round_limit=3,
                    remaining_s=60, skills_enabled=False), "vivado_verification")

    def test_unparsed_competing_specification_does_not_become_authoritative(self):
        prompt = ("Implement a module named TopModule with the following interface.\n"
                  "All input and output ports are one bit unless otherwise specified.\n"
                  " - input a\n - output y\n\n"
                  "module TopModule #(parameter W=8)(input [W-1:0] a, output y);\n")
        result = check_interface("module TopModule(input a, output y); endmodule", prompt, "", "TopModule")
        self.assertEqual(result.status, "unknown")
        self.assertFalse(result.evidence["expected_supported"])
        self.assertFalse(result.evidence["requires_candidate_diagnostics"])


if __name__ == "__main__":
    unittest.main()
