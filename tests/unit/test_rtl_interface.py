"""Conservative public-interface checks without a model or an HDL tool."""

import unittest

from agent.solver.routing import next_stage
from agent.solver.stages import static_observation
from agent.tools.rtl import check_interface, check_standalone
from agent.tools.types import ToolResult


class InterfaceContractTests(unittest.TestCase):
    def test_explicit_prompt_interface_mismatch_can_be_repaired(self):
        prompt = ("I would like you to implement a module named TopModule with the following\n"
                  "interface. All input and output ports are one bit unless otherwise\n"
                  "specified.\n\n - input a (8 bits)\n - output y (8 bits)\n")
        for ports, field in (("input a, output [7:0] y", "changed_ports"),
                             ("input [7:0] a", "missing_ports"),
                             ("input [7:0] a, output [7:0] y, internal_q", "extra_ports"),
                             ("input [7:0] a, output [7:0] y, output reg internal_q", "extra_ports"),
                             ("input [7:0] a, output [7:0] y, reg internal_q, reg internal_r", "extra_ports")):
            with self.subTest(ports=ports):
                source = f"module TopModule({ports}); endmodule"
                result = check_interface(source, prompt, "", "TopModule")
                self.assertEqual(result.status, "failed")
                self.assertTrue(result.retryable)
                self.assertTrue(result.evidence[field])
                if field == "extra_ports":
                    self.assertEqual(result.evidence[field],
                                     ["internal_q", "internal_r"] if "internal_r" in ports
                                     else ["internal_q"])
                observation = static_observation(
                    "attempt_001", "0" * 64, check_standalone(source), result, source=source)
                self.assertFalse(observation["eligible_for_vivado"])
                self.assertEqual(next_stage(
                    "static_check", observation, round_number=1, round_limit=3,
                    remaining_s=10, skills_enabled=False), "candidate_repair")
                self.assertEqual(next_stage(
                    "static_check", observation, round_number=1, round_limit=3,
                    remaining_s=10, skills_enabled=True), "error_memory_retrieval")
                self.assertEqual(next_stage(
                    "static_check", observation, round_number=3, round_limit=3,
                    remaining_s=10), "candidate_selection")
        for source in ("module TopModule(input [7:0] a, output [7:0] y); endmodule",
                       "module TopModule(output signed [0:7] y, input [7:0] a); endmodule"):
            self.assertEqual(check_interface(source, prompt, "", "TopModule").status, "passed")
        for uncertain in ("Example: " + prompt,
                          prompt + " - output extra (WIDTH bits)\n",
                          prompt + " - output y (8 bits)\n"):
            self.assertEqual(check_interface(
                "module TopModule(input a, output y); endmodule",
                uncertain, "", "TopModule").status, "unknown")
        # Explicit interface files retain precedence; unknown grammar stays unknown.
        self.assertEqual(check_interface(
            "module TopModule(input a); endmodule", prompt,
            "module TopModule(input a);", "TopModule").status, "passed")
        self.assertEqual(check_interface(
            "module TopModule(input [WIDTH-1:0] a, output [7:0] y); endmodule",
            prompt, "", "TopModule").status, "unknown")

    def check(self, ports, expected):
        return check_interface(
            f"module TopModule({ports}); endmodule", "",
            f"module TopModule({expected});", "TopModule")

    def test_signedness_mismatch_is_a_candidate_error(self):
        for actual, expected in (
                ("input [7:0] a", "input signed [7:0] a"),
                ("output signed [7:0] y", "output unsigned [7:0] y"),
                ("input a", "input signed a")):
            with self.subTest(actual=actual, expected=expected):
                self.assertEqual(self.check(actual, expected).status, "failed")

    def test_range_direction_and_indices_are_contract_fields(self):
        for actual, expected in (
                ("input [7:0] a", "input [0:7] a"),
                ("output [7:0] y", "output [8:1] y"),
                ("input [0:0] a", "input a"),
                ("input a", "input [0:0] a"),
                ("output [0:0] y", "output [1:1] y")):
            with self.subTest(actual=actual, expected=expected):
                self.assertEqual(self.check(actual, expected).status, "failed")

    def test_grouped_names_inherit_range_and_signedness(self):
        self.assertEqual(self.check(
            "input wire signed [0:7] a,b, output logic [3:0] y,z",
            "input signed [0:7] a, input signed [0:7] b, "
            "output [3:0] y, output [3:0] z").status, "passed")
        self.assertEqual(self.check(
            "input signed [7:0] a,b", "input signed [7:0] a, input [7:0] b"
        ).status, "failed")

    def test_new_direction_resets_inherited_type(self):
        self.assertEqual(self.check(
            "input signed [7:0] a,b, output y,z",
            "input signed [7:0] a, input signed [7:0] b, output y, output z"
        ).status, "passed")
        self.assertEqual(self.check(
            "input signed [7:0] a, input b",
            "input signed [7:0] a, input unsigned b"
        ).status, "passed")

    def test_net_or_variable_storage_does_not_change_public_type(self):
        for actual in ("output reg signed [7:0] y",
                       "output logic signed [7:0] y",
                       "output wire logic signed [7:0] y"):
            with self.subTest(actual=actual):
                self.assertEqual(self.check(
                    actual, "output wire signed [7:0] y").status, "passed")
        self.assertEqual(self.check(
            "output unsigned [7:0] y", "output [7:0] y").status, "passed")

    def test_new_type_without_direction_does_not_inherit_old_range_or_sign(self):
        # IEEE 1800-2017 23.2.2.3 distinguishes a bare name from a new type.
        for actual, expected in (
                ("input signed [7:0] a, wire b", "input signed [7:0] a, input b"),
                ("output signed [7:0] a, logic b", "output signed [7:0] a, output b"),
                ("input signed [7:0] a, [3:0] b",
                 "input signed [7:0] a, input [3:0] b"),
                ("input [7:0] a, signed b", "input [7:0] a, input signed b"),
                ("input signed [7:0] a, wire logic unsigned [3:0] b,c",
                 "input signed [7:0] a, input [3:0] b,c")):
            with self.subTest(actual=actual):
                self.assertEqual(self.check(actual, expected).status, "passed")
        self.assertEqual(self.check(
            "input signed [7:0] a, wire b", "input signed [7:0] a,b"
        ).status, "failed")

    def test_existing_named_port_order_policy_is_preserved(self):
        self.assertEqual(self.check(
            "output [7:0] y, input signed [0:7] b,a",
            "input signed [0:7] a,b, output [7:0] y"
        ).status, "passed")

    def test_unsupported_declarations_remain_unknown(self):
        for ports in (
                "input [WIDTH-1:0] a", "input [-1:-8] a",
                "input [2*4-1:0] a", "input [1:0][3:0] a",
                "input integer a", "input int signed a", "input bit a",
                "input custom_type a", "input logic unsigned signed [7:0] a",
                "input wire reg a", "input wire wire a",
                "input signed wire [7:0] a", "input [7:0] a [0:1]",
                "input logic [7:0] unsigned a"):
            with self.subTest(ports=ports):
                self.assertEqual(self.check(ports, ports).status, "unknown")
        for code in (
                "module TopModule #(parameter WIDTH=8)(input [WIDTH-1:0] a); endmodule",
                "module TopModule(a); input [WIDTH-1:0] a; endmodule"):
            with self.subTest(code=code):
                self.assertEqual(check_interface(
                    code, "", code, "TopModule").status, "unknown")

    def test_advisory_prompt_does_not_invent_missing_type_fields(self):
        prompt = " - input a (8 bits)\n - output y (1 bit)"
        for ports in ("input signed [0:7] a, output [0:0] y",
                      "input [15:8] a, output signed y"):
            with self.subTest(ports=ports):
                result = check_interface(
                    f"module TopModule({ports}); endmodule", prompt, "", "TopModule")
                self.assertEqual(result.status, "passed")
                self.assertEqual(result.evidence["source"], "prompt_advisory")
        result = check_interface(
            "module TopModule(input [3:0] a, output y); endmodule",
            prompt, "", "TopModule")
        self.assertEqual(result.status, "unknown")
        self.assertIn("Advisory", result.summary)

    def test_known_type_mismatch_enters_existing_bounded_repair_route(self):
        source = "module TopModule(input [7:0] a); endmodule"
        interface = "module TopModule(input signed [7:0] a);"
        observation = static_observation(
            "attempt_001", "0" * 64, check_standalone(source),
            check_interface(source, "", interface, "TopModule"), source=source)
        self.assertEqual(observation["cause"]["owner"], "candidate")
        self.assertEqual(next_stage(
            "static_check", observation, round_number=1, round_limit=3,
            remaining_s=10), "error_memory_retrieval")
        self.assertEqual(next_stage(
            "static_check", observation, round_number=3, round_limit=3,
            remaining_s=10), "candidate_selection")


class PromptSpecificationBoundaryTests(unittest.TestCase):
    """Acceptance cases for a bounded specification, independent of model output."""

    INTRODUCTION = (
        "Implement a module named TopModule with the following interface.\n"
        "All input and output ports are one bit unless otherwise specified.\n")
    SOURCE = "module TopModule(input [7:0] a, output y); endmodule"

    def observe(self, source, prompt, interface="", *, arithmetic_result=None):
        result = check_interface(source, prompt, interface, "TopModule")
        observation = static_observation(
            "attempt_001", "0" * 64, check_standalone(source), result,
            source=source, arithmetic_result=arithmetic_result)
        return result, observation

    def test_supported_introductions_require_explicit_width_without_default(self):
        for verb in ("Implement", "Design", "Write"):
            for label in ("the following", "this"):
                with self.subTest(verb=verb, label=label):
                    prompt = (f"{verb} a module named TopModule with {label} interface:\n"
                              " - input a (8 bits)\n - output y (1 bit)\n")
                    result, observation = self.observe(self.SOURCE, prompt)
                    self.assertEqual(result.status, "passed")
                    self.assertEqual(result.evidence["source"], "prompt_specification")
                    self.assertTrue(observation["eligible_for_vivado"])
                    self.assertFalse(observation["eligible_for_diagnostics"])

        prompt = ("Design a module named TopModule with this interface:\n"
                  " - input a (8 bits)\n - output y\n")
        result, observation = self.observe(self.SOURCE, prompt)
        self.assertEqual(result.status, "unknown")
        self.assertEqual(result.evidence["diagnostic_code"], "unspecified_prompt_width")
        self.assertFalse(result.evidence["expected_supported"])
        self.assertTrue(result.evidence["actual_supported"])
        self.assertEqual(observation["cause"]["owner"], "input")
        self.assertFalse(observation["eligible_for_diagnostics"])

    def test_blank_lines_preserve_specification_but_later_example_is_separate(self):
        prompt = (self.INTRODUCTION + "\n - input a (8 bits)\n\n - output y\n\n"
                  "Example of a different helper interface:\n"
                  " - input sample (16 bits)\n - output done\n")
        result, observation = self.observe(self.SOURCE, prompt)
        self.assertEqual(result.status, "passed")
        self.assertEqual(result.evidence["specification_lines"], [4, 6])
        gate = next(gate for gate in observation["gates"] if gate["name"] == "interface")
        self.assertEqual(gate["evidence"], result.evidence)

    def test_incomplete_specification_does_not_fall_back_to_later_complete_list(self):
        for invalid_row in (" - output y (WIDTH bits)", " - output y (0 bits)",
                            " - output y\n - output y", " - output y with an enable"):
            with self.subTest(invalid_row=invalid_row):
                prompt = (self.INTRODUCTION + " - input a (8 bits)\n" + invalid_row
                          + "\n\nExample:\n - input a (8 bits)\n - output y\n")
                result, observation = self.observe(self.SOURCE, prompt)
                self.assertEqual(result.status, "unknown")
                self.assertFalse(result.retryable)
                self.assertEqual(result.evidence["diagnostic_code"], "incomplete_prompt_interface")
                self.assertFalse(result.evidence["expected_supported"])
                self.assertEqual(observation["cause"]["owner"], "input")
                self.assertFalse(observation["eligible_for_vivado"])
                self.assertFalse(observation["eligible_for_diagnostics"])

    def test_conflicting_same_top_declaration_remains_input_uncertainty(self):
        prompt = self.INTRODUCTION + " - input a (8 bits)\n - output y\n\n"
        for declaration in ("module TopModule(input a, output y); endmodule",
                            "module TopModule(input [7:0] a, input y); endmodule"):
            with self.subTest(declaration=declaration):
                result, observation = self.observe(self.SOURCE, prompt + declaration)
                self.assertEqual(result.status, "unknown")
                self.assertEqual(result.evidence["diagnostic_code"], "conflicting_prompt_interface")
                self.assertEqual(observation["cause"]["owner"], "input")
                self.assertFalse(observation["eligible_for_diagnostics"])
        for declaration in (self.SOURCE,
                            "module Helper(input a, output y); endmodule"):
            with self.subTest(compatible_declaration=declaration):
                self.assertEqual(self.observe(self.SOURCE, prompt + declaration)[0].status, "passed")
        plain = prompt.replace("module named TopModule", "module TopModule")
        self.assertEqual(self.observe(self.SOURCE, plain + self.SOURCE)[0].status, "passed")
        conflicting = prompt + self.SOURCE + "\nmodule TopModule(input wrong); endmodule"
        self.assertEqual(self.observe(self.SOURCE, conflicting)[0].status, "unknown")

    def test_conditional_and_nested_top_cannot_pass_from_one_matching_header(self):
        interface = "module TopModule(input a, output y);"
        good = interface + " endmodule\n"
        for source in ("`ifdef PICK\n" + good + "`else\n"
                       "module TopModule(input wrong); endmodule\n`endif\n",
                       "module Outer;\n" + good + "endmodule\n"):
            with self.subTest(source=source):
                result = check_interface(source, "", interface, "TopModule")
                self.assertEqual(result.status, "unknown")
                self.assertFalse(result.retryable)
                self.assertTrue(result.evidence["requires_candidate_diagnostics"])
        # An unrelated helper's preprocessor branch does not obscure the top header.
        source = good + "`ifdef PICK\nmodule Helper; endmodule\n`endif\n"
        self.assertEqual(check_interface(source, "", interface, "TopModule").status, "passed")

    def test_authoritative_differences_retain_direction_width_and_port_sets(self):
        prompt = self.INTRODUCTION + " - input a (8 bits)\n - output y\n"
        source = "module TopModule(output [3:0] a, input extra); endmodule"
        for interface in ("", "module TopModule(input [7:0] a, output y);"):
            with self.subTest(interface=interface):
                result, observation = self.observe(source, prompt, interface)
                self.assertEqual(result.status, "failed")
                self.assertTrue(result.retryable)
                self.assertEqual(result.evidence["missing_ports"], ["y"])
                self.assertEqual(result.evidence["extra_ports"], ["extra"])
                changed = result.evidence["changed_ports"]
                self.assertEqual(len(changed), 1)
                self.assertEqual(changed[0]["name"], "a")
                self.assertEqual(changed[0]["expected"]["direction"], "input")
                self.assertEqual(changed[0]["expected"]["width"], 8)
                self.assertEqual(changed[0]["actual"]["direction"], "output")
                self.assertEqual(changed[0]["actual"]["width"], 4)
                self.assertEqual(observation["cause"]["owner"], "candidate")
                self.assertFalse(observation["eligible_for_vivado"])
                self.assertFalse(observation["eligible_for_diagnostics"])
                gate = next(gate for gate in observation["gates"] if gate["name"] == "interface")
                self.assertEqual(gate["evidence"], result.evidence)

    def test_advisory_mismatch_never_becomes_an_actionable_candidate_failure(self):
        for prompt in (" - input a (4 bits)\n - output y\n",
                       "Example: " + self.INTRODUCTION + " - input a (4 bits)\n - output y\n"):
            with self.subTest(prompt=prompt):
                result, observation = self.observe(self.SOURCE, prompt)
                self.assertEqual(result.status, "unknown")
                self.assertFalse(result.retryable)
                self.assertEqual(result.evidence["source"], "prompt_advisory")
                self.assertEqual(observation["cause"]["owner"], "input")
                self.assertFalse(observation["cause"]["actionable"])
                self.assertFalse(observation["eligible_for_diagnostics"])

    def test_only_known_authoritative_interface_allows_candidate_diagnostics(self):
        source = "module TopModule(input bit [7:0] a, output y); endmodule"
        rows = " - input a (8 bits)\n - output y\n"
        for prompt, interface, eligible in (
                (self.INTRODUCTION + rows, "", True),
                ("", "module TopModule(input [7:0] a, output y);", True),
                (rows, "", False)):
            with self.subTest(prompt=prompt, interface=interface):
                result, observation = self.observe(source, prompt, interface)
                self.assertEqual(result.status, "unknown")
                self.assertEqual(result.evidence["diagnostic_code"], "candidate_interface_unparsed")
                self.assertTrue(result.evidence["expected_supported"])
                self.assertFalse(result.evidence["actual_supported"])
                self.assertEqual(result.evidence["requires_candidate_diagnostics"], eligible)
                self.assertEqual(observation["eligible_for_diagnostics"], eligible)
                self.assertFalse(observation["eligible_for_vivado"])
                self.assertFalse(observation["cause"]["actionable"])

        result, observation = self.observe(
            self.SOURCE, self.INTRODUCTION + rows,
            "module TopModule #(parameter W=8)(input [W-1:0] a, output y);")
        self.assertEqual(result.status, "unknown")
        self.assertFalse(result.evidence["expected_supported"])
        self.assertTrue(result.evidence["actual_supported"])
        self.assertEqual(observation["cause"]["owner"], "input")
        self.assertFalse(observation["eligible_for_diagnostics"])

    def test_other_static_gates_cannot_be_bypassed_for_interface_diagnostics(self):
        source = "module TopModule(input bit [7:0] a, output y); endmodule"
        prompt = self.INTRODUCTION + " - input a (8 bits)\n - output y\n"
        for status in ("failed", "unknown", "unavailable"):
            with self.subTest(status=status):
                _, observation = self.observe(
                    source, prompt, arithmetic_result=ToolResult(status, "independent gate"))
                self.assertFalse(observation["eligible_for_vivado"])
                self.assertFalse(observation["eligible_for_diagnostics"])
        _, observation = self.observe(source + '\ninitial $fopen("external");', prompt)
        self.assertEqual(observation["status"], "failed")
        self.assertFalse(observation["eligible_for_diagnostics"])

    def test_module_lifetime_and_dollar_names_preserve_exact_top_identity(self):
        for top in ("TopModule", "Top$"):
            for lifetime in ("", "automatic ", "static "):
                with self.subTest(top=top, lifetime=lifetime):
                    source = f"module {lifetime}{top}(input a, output y); endmodule"
                    interface = f"module {top}(input a, output y);"
                    self.assertEqual(check_interface(source, "", interface, top).status, "passed")
                    other = f"module {lifetime}{top}Extra(input a, output y); endmodule"
                    result = check_interface(other, "", interface, top)
                    self.assertEqual(result.status, "failed")
                    self.assertIn("missing", result.summary)


if __name__ == "__main__":
    unittest.main()
