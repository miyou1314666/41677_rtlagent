"""Named default-zero pulse activity, not general event reachability proof."""
import hashlib
import unittest

from agent.tools import rtl
from agent.verification.base import ToolResult
from agent.verification.rtl import review_semantics
from tests.unit import test_runtime as runtime_fixture

HEADER = "module Unit(input logic clk, reset, fire, output logic done);\n"
SPEC = ("Implement this sequential module. Rising-edge updates; active-high synchronous reset clears done. "
        "done defaults to zero on every other edge. Each fire edge pulses done for that cycle.")
LOW = HEADER + "always_ff @(posedge clk) begin if(reset) done <= 0; else done <= 0; end\nendmodule\n"
GOOD = LOW.replace("else done <= 0", "else done <= fire")

class PulseActivityTests(unittest.TestCase):
    def check(self, source=LOW, prompt=SPEC, features=("sequential",)):
        return rtl.check_required_pulse_activity(source, prompt, "Unit", features)

    def test_only_zero_or_self_hold_cannot_assert_the_required_pulse(self):
        for source in (LOW, LOW.replace("else done <= 0", "else done <= done")):
            with self.subTest(source=source):
                result = self.check(source)
                self.assertIsNotNone(result)
                self.assertEqual(result.status, "failed")
                self.assertEqual(result.evidence["diagnostic_code"], "FODEX-STATIC-UNASSERTED-PULSE-001")

    def test_nonzero_and_unknown_rhs_are_not_rejected(self):
        for source in (GOOD, LOW.replace("else done <= 0", "else if(fire) done <= 1'b1; else done <= 0")):
            with self.subTest(source=source):
                self.assertEqual(self.check(source).status, "passed")

    def test_contract_scope_is_explicit_and_non_negated(self):
        for prompt in (SPEC.replace("done defaults to zero on every other edge.", ""),
                       SPEC.replace("defaults to zero", "defaults to one"),
                       SPEC.replace("pulses done", "never pulses done"),
                       SPEC.replace("Each fire", "For example, each fire"), SPEC + " There are two modes."):
            with self.subTest(prompt=prompt):
                self.assertIsNone(self.check(prompt=prompt))
        self.assertIsNone(self.check(features=()))

    def test_unsupported_drivers_and_scopes_are_deferred(self):
        variants = [LOW.replace("endmodule", "always @(negedge clk) done <= fire; endmodule"),
                    LOW.replace("always_ff", "initial done = 1'b1; always_ff"),
                    LOW.replace("always_ff", "assign done = fire; always_ff"),
                    LOW.replace("done <= 0", "done = 0"),
                    LOW.replace("output logic done", "output logic [0:0] done").replace(
                        "else done <= 0", "else done[0] <= fire"),
                    LOW.replace("output logic done", "output logic [1:0] done")]
        for source in variants:
            with self.subTest(source=source):
                result = self.check(source)
                self.assertTrue(result is None or result.status != "failed")

    def test_gate_uses_existing_review_and_frontend_precedence(self):
        checks = dict(review_semantics(LOW, SPEC, "Unit", features=("sequential",),
                                      source_result=ToolResult("passed", "Explicit fixture")))
        self.assertEqual(checks["required_pulse_activity"].status, "failed")
        bad = ToolResult("failed", "Explicit frontend rejection", True)
        self.assertEqual(review_semantics(LOW, SPEC, "Unit", features=("sequential",),
                                          source_result=bad), (("slang", bad),))

    def test_both_skill_modes_repair_before_one_mock_verification(self):
        def frontend(path, **kwargs):
            return ToolResult("passed", "Explicit mock frontend", evidence={"tool": "pyslang",
                "source_sha256": hashlib.sha256(path.read_bytes()).hexdigest(), "diagnostics": []})
        for enabled in (False, True):
            with self.subTest(skills=enabled):
                result, _, model, verified, _ = runtime_fixture.RuntimeTests.run_solve(
                    self, [LOW, GOOD], [ToolResult("passed", "Explicit mock verifier")],
                    skills_enabled=enabled, source_checker=frontend, prompt=SPEC + HEADER, interface=HEADER)
                self.assertEqual(verified, [GOOD])
                self.assertEqual(len(model.contexts), 2)
                self.assertEqual(result["selected_attempt"], 2)
                self.assertIn("FODEX-STATIC-UNASSERTED-PULSE-001", model.contexts[1][-1]["content"])

if __name__ == "__main__":
    unittest.main()
