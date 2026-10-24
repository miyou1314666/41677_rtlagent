"""An explicit delayed-valid contradiction, not general temporal verification."""

import unittest

from agent.tools.rtl import check_delayed_public_valid
from agent.verification.base import ToolResult
from agent.verification.rtl import review_semantics


SPEC = ("R1. Rising-edge updates; active-high synchronous reset clears all state. "
        "R2. An launch sample at edge t produces the transformed byte on result "
        "with ready=1 at edge t+1. "
        "R3. An input bubble at edge t produces ready=0,result=0 at edge t+1.")
HEADER = ("module Unit(input logic clk, input logic reset, input logic launch, "
          "input logic [7:0] data, output logic ready, output logic [7:0] result);\n")
DIRECT = (HEADER + "always_ff @(posedge clk) begin\n"
          "if (reset) begin ready <= 0; result <= 0; end\n"
          "else begin ready <= launch; result <= launch ? data : 0; end\n"
          "end\nendmodule\n")
BRANCH = (HEADER + "always @(posedge clk) begin\n"
          "if (reset) begin ready <= 0; result <= 0; end\n"
          "else if (launch) begin ready <= 1'b1; result <= data; end\n"
          "else begin ready <= 1'b0; result <= 0; end\nend\nendmodule\n")
DELAYED = (HEADER + "logic pending; logic [7:0] captured;\n"
           "always_ff @(posedge clk) begin\n"
           "if (reset) begin pending <= 0; captured <= 0; ready <= 0; result <= 0; end\n"
           "else begin pending <= launch; captured <= launch ? data : 0; "
           "ready <= pending; result <= pending ? captured : 0; end\n"
           "end\nendmodule\n")


class DelayedPublicValidTests(unittest.TestCase):
    def check(self, source=DIRECT, prompt=SPEC, features=("sequential", "pipeline")):
        return check_delayed_public_valid(source, prompt, "Unit", features)

    def test_current_port_and_branch_assertions_are_rejected(self):
        for source in (DIRECT, BRANCH):
            with self.subTest(source=source):
                result = self.check(source)
                self.assertEqual(result.status, "failed")
                self.assertEqual(result.evidence["diagnostic_code"],
                                 "FODEX-STATIC-DELAYED-VALID-CURRENT-001")
                self.assertIn("pipeline", result.summary)
                self.assertIn("payload and valid", result.summary)
                self.assertIn("bubbles and reset", result.summary)

    def test_required_pipeline_is_accepted_without_a_dataflow_proof(self):
        self.assertEqual(self.check(DELAYED).status, "passed")

    def test_payload_wire_initializers_do_not_hide_the_current_valid(self):
        wire = "wire [7:0] payload = {data[6:0], data[7]};\n"
        source = DIRECT.replace("always_ff", wire + "always_ff")
        result = self.check(source)
        self.assertEqual(result.status, "failed")
        line = source[:source.index("ready <= launch")].count("\n") + 1
        self.assertEqual(result.evidence["location"]["line"], line)

    def test_renamed_ports_polarity_and_edge_symbol_are_not_benchmark_specific(self):
        source = DIRECT.replace("launch", "take").replace("ready", "done")
        source = source.replace("reset", "rst_n").replace("if (rst_n)", "if (!rst_n)")
        prompt = SPEC.replace("launch", "take").replace("ready", "done")
        prompt = prompt.replace("active-high", "active-low").replace("edge t", "edge k")
        self.assertEqual(self.check(source, prompt).status, "failed")
        self.assertEqual(self.check(source, prompt.replace("k+1", "k+2")).status, "failed")

    def test_internal_continuous_payload_does_not_hide_the_valid_contradiction(self):
        helper = "wire [7:0] transformed;\nassign transformed = {data[6:0], data[7]};\n"
        bad = DIRECT.replace("always_ff", helper + "always_ff").replace(
            "launch ? data", "launch ? transformed")
        result = self.check(bad)
        self.assertIsNotNone(result)
        self.assertEqual(result.status, "failed")
        self.assertEqual(result.evidence["location"]["line"],
                         bad[:bad.index("ready <= launch")].count("\n") + 1)
        good = DELAYED.replace("always_ff", helper + "always_ff").replace(
            "launch ? data", "launch ? transformed")
        self.assertEqual(self.check(good).status, "passed")

    def test_absent_qualified_or_inconsistent_public_contract_is_not_guessed(self):
        for prompt in (SPEC.split("R3.")[0], SPEC.replace("t+1", "t+0"),
                       SPEC.replace("An launch sample", "For example, an launch sample"),
                       SPEC.replace("An launch sample", "When enabled, an launch sample"),
                       SPEC.replace("ready=0,result=0 at edge t+1", "ready=0,result=0 at edge t+2"),
                       SPEC.replace("active-high synchronous reset", "a reset")):
            with self.subTest(prompt=prompt):
                self.assertIsNone(self.check(prompt=prompt))
        self.assertIsNone(self.check(features=()))

    def test_unknown_control_scope_aliases_and_overrides_are_deferred(self):
        variants = [
            DIRECT.replace("posedge clk", "posedge clk or posedge reset"),
            DIRECT.replace("posedge clk", "negedge clk"),
            DIRECT.replace("ready <= launch", "ready <= (launch & pending)"),
            DIRECT.replace("else begin ready", "else begin : branch_name ready"),
            DIRECT.replace("always_ff", "wire ready = launch;\nalways_ff"),
            DIRECT.replace("always_ff", "assign ready = launch;\nalways_ff"),
            DIRECT.replace("always_ff", "wire tick = clk;\nalways_ff").replace("posedge clk", "posedge tick"),
            DIRECT.replace("always_ff", "wire tick; assign tick = clk;\nalways_ff").replace("posedge clk", "posedge tick"),
            DIRECT.replace("end\nendmodule", "ready <= 0; end\nendmodule"),
            DIRECT.replace("endmodule", "always @(negedge clk) result <= data;\nendmodule"),
        ]
        for source in variants:
            with self.subTest(source=source):
                result = self.check(source)
                self.assertTrue(result is None or result.status != "failed")

    def test_normal_review_routing_and_slang_precedence_are_unchanged(self):
        gates = dict(review_semantics(DIRECT, SPEC, "Unit", features=("pipeline",),
                                      source_result=ToolResult("passed", "fixture frontend passed")))
        self.assertEqual(gates["delayed_public_valid"].status, "failed")
        failed_source = ToolResult("failed", "intentional frontend rejection", True)
        self.assertEqual(review_semantics(DIRECT, SPEC, "Unit", features=("pipeline",),
                                          source_result=failed_source), (("slang", failed_source),))


if __name__ == "__main__":
    unittest.main()
