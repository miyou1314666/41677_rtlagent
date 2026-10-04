"""Conservative public-interface checks without a model or an HDL tool."""

import unittest

from agent.solver.routing import next_stage
from agent.solver.stages import static_observation
from agent.tools.rtl import check_interface, check_standalone


class InterfaceContractTests(unittest.TestCase):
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
                "input signed wire [7:0] a", "input [7:0] a [0:1]"):
            with self.subTest(ports=ports):
                self.assertEqual(self.check(ports, ports).status, "unknown")
        for code in (
                "module TopModule #(parameter WIDTH=8)(input [WIDTH-1:0] a); endmodule",
                "module TopModule(a); input [7:0] a; endmodule"):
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


if __name__ == "__main__":
    unittest.main()
