"""Contract of the legacy single-file API after its core-tool migration."""

import os
from pathlib import Path
import stat
import tempfile
import unittest
from unittest.mock import patch

from adapter import run_vivado
from agent.tools.execution.base import ProcessResult
from agent.tools.vivado import single_file


class SingleFileVivadoTests(unittest.TestCase):
    def test_missing_source_and_tool(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            self.assertIn("Verilog file not found", run_vivado(str(root / "missing.sv"))["stderr"])
            source = root / "a.sv"
            source.write_text("module a; endmodule\n", encoding="utf-8")
            with patch.dict(os.environ, {"FODEX_XVLOG": str(root / "missing-xvlog")}):
                result = run_vivado(str(source))
            self.assertFalse(result["success"])
            self.assertIsNone(result["returncode"])
            self.assertIn("xvlog not found", result["stderr"])

    @unittest.skipUnless(os.name == "posix", "POSIX executable fixture")
    def test_success_failure_and_source_normalization(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            source = root / "a.sv"
            source.write_bytes(b"module a;\r\nendmodule\r\n")
            tool = root / "xvlog"
            tool.write_text("#!/bin/sh\nprintf 'compiled\\n'\nprintf 'diagnostic\\n' >&2\nexit 0\n")
            tool.chmod(tool.stat().st_mode | stat.S_IXUSR)
            with patch.dict(os.environ, {"FODEX_XVLOG": str(tool), "EDA_TMP": str(root)}):
                result = run_vivado(str(source))
                self.assertEqual(result, {"success": True, "returncode": 0,
                                          "stdout": "compiled\n", "stderr": "diagnostic\n"})
                self.assertEqual(source.read_bytes(), b"module a;\nendmodule\n")
                tool.write_text("#!/bin/sh\nprintf 'bad\\n' >&2\nexit 7\n")
                failed = run_vivado(str(source))
            self.assertEqual(failed, {"success": False, "returncode": 7,
                                      "stdout": "", "stderr": "bad\n"})
            self.assertFalse(list(root.glob("fodex_xvlog_*")))

    def test_timeout_preserves_legacy_shape_and_reports_cleanup_error(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            source = root / "a.sv"
            tool = root / "xvlog"
            source.write_text("module a; endmodule\n")
            tool.write_text("tool")

            def timeout(argv, *, cwd, log, stderr_log, timeout):
                self.assertEqual(timeout, 120)
                log.write_text("partial output", encoding="utf-8")
                stderr_log.write_text("partial error", encoding="utf-8")
                return ProcessResult(1, True, 120, str(log), "failed to stop child")

            with patch.dict(os.environ, {"FODEX_XVLOG": str(tool), "EDA_TMP": str(root)}), \
                 patch.object(single_file.native, "execute", side_effect=timeout):
                result = run_vivado(str(source))
            self.assertEqual(result["returncode"], None)
            self.assertEqual(result["stdout"], "partial output")
            self.assertIn("xvlog timed out after 120 seconds", result["stderr"])
            self.assertIn("cleanup failed: failed to stop child", result["stderr"])


if __name__ == "__main__":
    unittest.main()
