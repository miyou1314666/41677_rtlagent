"""Provenance gate for Vivado-native schematic export."""

import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from adapter.schematic_export import export_archive
from adapter.visualize import sha256


class SchematicExportTests(unittest.TestCase):
    def test_changed_rtl_or_checkpoint_is_rejected_before_launching_vivado(self):
        with tempfile.TemporaryDirectory() as directory:
            run = Path(directory) / "run"
            attempt = run / "attempts" / "attempt_001"
            rtl = attempt / "inputs" / "rtl" / "0_demo.v"
            dcp = attempt / "verification" / "synth" / "synthesized.dcp"
            rtl.parent.mkdir(parents=True)
            dcp.parent.mkdir(parents=True)
            rtl.write_text("module demo; endmodule\n", encoding="utf-8")
            dcp.write_bytes(b"checkpoint")
            rtl_original = rtl.read_bytes()
            dcp_original = dcp.read_bytes()
            (attempt / "inputs.json").write_text(json.dumps([
                {"role": "rtl", "path": rtl.relative_to(run).as_posix(), "sha256": sha256(rtl)}
            ]), encoding="utf-8")
            (attempt / "verification" / "files.json").write_text(json.dumps([
                {"path": dcp.relative_to(run).as_posix(), "sha256": sha256(dcp)}
            ]), encoding="utf-8")
            (attempt / "verification" / "vivado-result.json").write_text(json.dumps({
                "success": True, "top": "demo", "part": "xc7a35tcpg236-1", "vivado_version": "2026.1"
            }), encoding="utf-8")
            with patch("adapter.schematic_export.discover_tools") as discover:
                rtl.write_text("module changed; endmodule\n", encoding="utf-8")
                with self.assertRaisesRegex(ValueError, "source hash changed"):
                    export_archive(run, attempt=1)
                rtl.write_bytes(rtl_original)
                dcp.write_bytes(dcp_original + b"changed")
                with self.assertRaisesRegex(ValueError, "checkpoint is absent or differs"):
                    export_archive(run, attempt=1)
                discover.assert_not_called()


if __name__ == "__main__":
    unittest.main()
