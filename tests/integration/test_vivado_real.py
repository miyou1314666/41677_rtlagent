"""Opt-in integration tests that execute a real Vivado installation."""

import json
import os
from pathlib import Path
import tempfile
import unittest

from adapter.vivado_flow import run_flow
from agent.error_memory import remember_failure


EXAMPLE = Path(__file__).resolve().parents[2] / "examples" / "counter"


@unittest.skipUnless(os.environ.get("FODEX_TEST_VIVADO_ROOT"),
                     "Set FODEX_TEST_VIVADO_ROOT to run real Vivado")
class RealVivadoTests(unittest.TestCase):
    def execute(self, *, expected_failure=False, **overrides):
        settings = dict(rtl=[EXAMPLE / "counter.v"], testbench=[EXAMPLE / "tb_counter.sv"],
                        constraints=[EXAMPLE / "counter.xdc"], top="counter", tb_top="tb_counter",
                        part="xc7a35tcpg236-1", vivado_root=os.environ["FODEX_TEST_VIVADO_ROOT"])
        settings.update(overrides)
        result = run_flow(**settings)
        result["test_context"] = {"test_id": self.id(),
                                  "intentional_fault_injection": expected_failure}
        remember_failure(result)
        if not result["success"]:
            self.assertIn("error_memory", result, result.get("error_memory_error"))
            self.assertTrue(Path(result["error_memory"]["incident"]).is_file())
        print(f"\n{self.id()}: {result['result_file']}", flush=True)
        return result

    def confirm_expected_failure(self, result):
        """Classify a fault injection only after the test's assertions passed."""
        path = Path(result["error_memory"]["incident"])
        incident = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(incident["test_context"]["test_id"], self.id())
        self.assertTrue(incident["test_context"]["intentional_fault_injection"])
        incident["resolution_status"] = "expected_fault_injection"
        incident["classification_evidence"] = (
            f"{self.id()} assertions passed against {result['result_file']}")
        path.write_text(json.dumps(incident, indent=2, ensure_ascii=False) + "\n",
                        encoding="utf-8")

    def test_counter_full_flow(self):
        result = self.execute()
        self.assertTrue(result["success"], result.get("error"))
        self.assertEqual([s["name"] for s in result["stages"]],
                         ["preflight", "compile", "elaborate", "simulate", "synthesize"])
        self.assertFalse(result["bitstream_ready"])
        log = Path(result["workdir"]) / "simulate.console.log"
        self.assertIn("CHECKS=67", log.read_text())

    def test_bad_part_stops_before_compilation(self):
        result = self.execute(expected_failure=True, part="not_a_real_part")
        self.assertFalse(result["success"])
        self.assertEqual(result["current_stage"], "preflight")
        self.assertEqual(len(result["stages"]), 1)
        self.confirm_expected_failure(result)

    def test_syntax_error_stops_before_simulation(self):
        with tempfile.TemporaryDirectory(prefix="fodex source with spaces ") as folder:
            rtl = Path(folder) / "bad.v"
            rtl.write_text("module counter( this is invalid Verilog; endmodule\n", encoding="utf-8")
            result = self.execute(expected_failure=True, rtl=[rtl])
        self.assertFalse(result["success"])
        self.assertEqual(result["current_stage"], "compile")
        self.confirm_expected_failure(result)

    def test_fatal_even_after_pass_marker_blocks_synthesis(self):
        with tempfile.TemporaryDirectory() as folder:
            tb = Path(folder) / "tb.sv"
            tb.write_text('module tb_counter; initial begin $display("FODEX_TB_PASS"); '
                          '$fatal(1, "intentional failure"); end endmodule\n', encoding="utf-8")
            result = self.execute(expected_failure=True, testbench=[tb])
        self.assertFalse(result["success"])
        self.assertEqual(result["current_stage"], "simulate")
        self.assertNotIn("synthesize", [s["name"] for s in result["stages"]])
        self.confirm_expected_failure(result)

    def test_finish_without_checks_cannot_pass(self):
        with tempfile.TemporaryDirectory() as folder:
            tb = Path(folder) / "tb.sv"
            tb.write_text("module tb_counter; initial begin #1; $finish; end endmodule\n", encoding="utf-8")
            result = self.execute(expected_failure=True, testbench=[tb])
        self.assertFalse(result["success"])
        self.assertEqual(result["current_stage"], "simulate")
        self.assertFalse(result["stages"][-1]["marker_found"])
        self.confirm_expected_failure(result)


if __name__ == "__main__":
    unittest.main()
