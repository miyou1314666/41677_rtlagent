"""Narrow closed-accumulator contradictions; not general packing verification."""
import hashlib
import unittest

from agent.tools.rtl import check_append_field_retention
from agent.verification.base import ToolResult
from agent.verification.rtl import review_semantics
from tests.unit import test_runtime as runtime_fixture

SPEC = ("Implement Unit. Rising-edge updates; synchronous reset clears all state. "
        "start begins a four-chunk frame, taking chunk as the most significant first field. "
        "Each valid edge appends one chunk. Publish the four accepted fields in order on the fourth edge. "
        "Otherwise hold the frame; start restarts collection.")
HEADER = ("module Unit(input logic clk, reset, start, valid, input logic [2:0] chunk, "
          "output logic [11:0] frame);\n")
BAD = HEADER + """logic [11:0] partial;
logic [1:0] count;
always_ff @(posedge clk) begin
    if(reset) begin partial <= 12'd0; frame <= 12'd0; count <= 0; end
    else if(start) begin partial <= {chunk,9'd0}; count <= 1; end
    else if(valid) begin
        if(count == 3) frame <= {partial[11:3],chunk};
        else begin partial <= {partial[11:3],chunk}; count <= count+1; end
    end
end
endmodule
"""
LOST_FIRST = BAD.replace("partial[11:3]", "partial[8:0]")
GOOD = LOST_FIRST.replace("{chunk,9'd0}", "{9'd0,chunk}")

class AppendFieldRetentionTests(unittest.TestCase):
    def check(self, source=BAD, prompt=SPEC, features=("sequential",)):
        return check_append_field_retention(source, prompt, "Unit", features)

    def test_two_closed_representations_lose_distinct_required_fields(self):
        for source, lost in ((BAD, "intermediate"), (LOST_FIRST, "first")):
            with self.subTest(lost=lost):
                result = self.check(source)
                self.assertEqual(result.status, "failed")
                self.assertEqual(result.evidence["diagnostic_code"], "FODEX-STATIC-APPEND-FIELD-LOSS-001")
                self.assertEqual(result.evidence["lost_field"], lost)
                self.assertEqual(result.evidence["field_width"], 3)
                self.assertIn("hold, reset, restart, abort", result.summary)

    def test_consistent_shift_and_distinct_slices_are_not_rejected(self):
        indexed = BAD.replace("partial <= {partial[11:3],chunk}", "partial[8:6] <= chunk")
        for source in (GOOD, indexed):
            with self.subTest(source=source):
                result = self.check(source)
                self.assertTrue(result is None or result.status != "failed")

    def test_ports_widths_and_word_count_are_from_the_contract(self):
        renamed = BAD.replace("chunk", "field").replace("frame", "record").replace("partial", "storage")
        result = self.check(renamed, SPEC.replace("chunk", "field").replace("frame", "record"))
        self.assertEqual(result.status, "failed")
        for prompt in (SPEC.replace("four-chunk", "two-chunk"),
                       SPEC.replace("appends one chunk", "does not append one chunk"),
                       SPEC + " This operation is optional.", SPEC.replace("four-chunk", "wide")):
            result = self.check(prompt=prompt)
            self.assertTrue(result is None or result.status != "failed")
        self.assertIsNone(self.check(features=()))

    def test_unknown_writes_saved_fields_and_owners_are_deferred(self):
        variants = [
            BAD.replace("partial <= 12'd0", "partial <= some_value"),
            BAD.replace("logic [1:0] count;", "logic [1:0] count; logic [11:0] saved;").replace(
                "else if(valid) begin", "else if(valid) begin saved <= partial;"),
            BAD.replace("endmodule", "always @(negedge clk) partial <= 0; endmodule"),
            BAD.replace("always_ff", "initial partial = 0; always_ff"),
            BAD.replace("frame <= {partial[11:3],chunk}", "frame <= alternate"),
            BAD.replace("partial <= {partial[11:3],chunk}", "{partial,count} <= 0"),
            BAD.replace("posedge clk", "posedge generated_clk"),
            BAD.replace("else if(valid)", "else if(valid && chunk==0)"),
            BAD.replace("logic [1:0] count;", "logic [1:0] count; logic [2:0] saved;").replace(
                "else if(valid) begin", "else if(valid) begin saved <= chunk;"),
        ]
        for source in variants:
            with self.subTest(source=source):
                result = self.check(source)
                self.assertTrue(result is None or result.status != "failed")

    def test_check_remains_after_the_native_frontend(self):
        failed = ToolResult("failed", "Explicit frontend fixture", True)
        self.assertEqual(review_semantics(BAD, SPEC, "Unit", features=("sequential",),
                                          source_result=failed), (("slang", failed),))
        checks = dict(review_semantics(BAD, SPEC, "Unit", features=("sequential",),
                                       source_result=ToolResult("passed", "Explicit fixture")))
        self.assertEqual(checks["append_field_retention"].status, "failed")

    def test_both_skill_modes_use_existing_bounded_repair_route(self):
        def frontend(path, **kwargs):
            return ToolResult("passed", "Explicit mock frontend", evidence={"tool": "pyslang",
                "source_sha256": hashlib.sha256(path.read_bytes()).hexdigest(), "diagnostics": []})
        for enabled in (False, True):
            with self.subTest(skills=enabled):
                result, _, model, checked, _ = runtime_fixture.RuntimeTests.run_solve(
                    self, [BAD, GOOD], [ToolResult("passed", "Explicit mock verifier")],
                    skills_enabled=enabled, source_checker=frontend, prompt=SPEC + HEADER, interface=HEADER)
                self.assertEqual(checked, [GOOD])
                self.assertEqual(len(model.contexts), 2)
                self.assertEqual(result["selected_attempt"], 2)
                self.assertIn("FODEX-STATIC-APPEND-FIELD-LOSS-001", model.contexts[1][-1]["content"])

if __name__ == "__main__":
    unittest.main()
