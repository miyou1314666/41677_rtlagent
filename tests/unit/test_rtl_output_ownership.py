"""Conservative rejection of reset-cleared ports omitted from the whole body."""

import unittest

from agent.tools.rtl import check_unreferenced_cleared_outputs
from agent.verification.rtl import review_semantics


HEADER = ("module TopModule(input logic clk, rst_n, in_valid, "
          "input logic [7:0] in_data, output logic out_valid, "
          "output logic [7:0] out_data);\n")
BODY = """logic [7:0] out_data_reg;
always_ff @(posedge clk or negedge rst_n) begin
  if (!rst_n) begin out_valid <= 0; out_data_reg <= 0; end
  else if (in_valid) begin out_valid <= 1; out_data_reg <= in_data; end
end
"""
PROMPT = "Reset assertion immediately clears out_valid and out_data."


def check(source, prompt=PROMPT):
    return check_unreferenced_cleared_outputs(source, prompt, "TopModule", ["sequential"])


class ClearedOutputOwnershipTests(unittest.TestCase):
    def test_written_internal_shadow_does_not_drive_public_payload(self):
        result = check(HEADER + BODY + "endmodule")
        self.assertEqual(result.status, "failed")
        self.assertTrue(result.retryable)
        self.assertEqual(result.evidence["diagnostic_code"],
                         "FODEX-STATIC-UNDRIVEN-CLEARED-OUTPUT-001")
        self.assertEqual(result.evidence["location"]["line"], 1)
        self.assertIn("`out_data`", result.summary)
        self.assertNotIn("`out_valid`", result.summary)

    def test_direct_public_owner_and_continuous_alias_are_supported(self):
        direct = HEADER + BODY.replace("out_data_reg", "out_data")
        direct = direct.replace("logic [7:0] out_data;\n", "") + "endmodule"
        alias = HEADER + BODY + "assign out_data = out_data_reg; endmodule"
        for source in (direct, alias):
            with self.subTest(source=source):
                self.assertEqual(check(source).status, "passed")

    def test_all_outputs_contract_reports_every_missing_port(self):
        result = check(HEADER + "endmodule", "Reset clears every output.")
        self.assertEqual(result.status, "failed")
        self.assertIn("`out_valid`", result.summary)
        self.assertIn("`out_data`", result.summary)
        self.assertEqual(check(HEADER + "endmodule", "Reset clears all outputs.").status,
                         "failed")

    def test_comment_or_string_cannot_substitute_for_a_driver_reference(self):
        source = (HEADER + BODY + '// assign out_data = out_data_reg;\n'
                  'localparam string note = "out_data"; endmodule')
        self.assertEqual(check(source).status, "failed")

    def test_implicit_connections_and_opaque_names_are_deferred(self):
        for extra in ("Child u(.*);", "`CONNECT_OUTPUTS", "assign \\out_data  = out_data_reg;",
                      "endmodule module Child; wire out_data;"):
            with self.subTest(extra=extra):
                self.assertIsNone(check(HEADER + BODY + extra + "endmodule"))

    def test_explicit_child_or_concatenation_mentions_are_not_misclassified(self):
        for extra in ("Child u(.result(out_data));", "Child u(out_data);",
                      "assign {out_valid, out_data} = {in_valid, in_data};",
                      "assign out_data[7:0] = out_data_reg;"):
            with self.subTest(extra=extra):
                self.assertEqual(check(HEADER + BODY + extra + "endmodule").status, "passed")

    def test_no_reset_clear_requirement_does_not_invent_one(self):
        source = HEADER + "endmodule"
        self.assertIsNone(check(source, "The output may float at high impedance."))
        self.assertIsNone(check_unreferenced_cleared_outputs(
            source, PROMPT, "TopModule", ["combinational"]))
        self.assertIsNone(check(HEADER.replace("[7:0]", "[W-1:0]") + "endmodule"))

    def test_any_existing_reference_is_outside_this_narrow_proof(self):
        # This intentionally does not claim to prove general driver correctness.
        self.assertEqual(check(HEADER + BODY
                               + "wire probe = out_data[0]; endmodule").status, "passed")

    def test_existing_review_wires_the_failure_into_candidate_repair(self):
        results = dict(review_semantics(HEADER + BODY + "endmodule", PROMPT,
                                        "TopModule", features=["sequential"]))
        self.assertEqual(results["unreferenced_cleared_outputs"].status, "failed")


if __name__ == "__main__":
    unittest.main()
