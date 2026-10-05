"""Full-flow scratch and aggregate deadline contracts without live Vivado."""

import os
from pathlib import Path
import tempfile
import unittest
from typing import Any
from unittest.mock import patch

from agent.tools.vivado import flow


class VivadoDeadlineTests(unittest.TestCase):
    def settings(self, root) -> dict[str, Any]:
        rtl = root / "design.v"
        tb = root / "tb.sv"
        rtl.write_text("module design; endmodule\n")
        tb.write_text("module tb; endmodule\n")
        return dict(rtl=[rtl], testbench=[tb], top="design", tb_top="tb", part="test_part")

    def test_missing_tool_keeps_result_in_eda_scratch(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            scratch = root / "scratch"
            with patch.dict(os.environ, {"EDA_TMP": str(scratch)}), \
                    patch.object(flow, "discover_tools", side_effect=ValueError("tools absent")):
                result = flow.run_flow(**self.settings(root))
            self.assertFalse(result["success"])
            self.assertIn("tools absent", result["error"])
            self.assertEqual(Path(result["workdir"]).parent, scratch)
            self.assertTrue(Path(result["result_file"]).is_file())

    def test_total_deadline_stops_before_next_stage(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            clock = [0.0]
            def fake_stage(name, executable, args, workdir, timeout, **kwargs):
                log = workdir / f"{name}.console.log"
                log.write_text("FODEX_VERSION=2026.1\nFODEX_PREFLIGHT_PASS\n")
                clock[0] = 1.0
                return {"name": name, "log": str(log), "success": True}
            with patch.dict(os.environ, {"EDA_TMP": str(root / "scratch")}), \
                    patch.object(flow.time, "monotonic", side_effect=lambda: clock[0]), \
                    patch.object(flow, "discover_tools", return_value={"vivado": "vivado"}), \
                    patch.object(flow, "run_stage", side_effect=fake_stage) as stage:
                result = flow.run_flow(**self.settings(root), total_timeout=0.5)
            self.assertFalse(result["success"])
            self.assertEqual(result["current_stage"], "compile")
            self.assertIn("Total verification wall clock timeout", result["error"])
            self.assertEqual(stage.call_count, 1)
