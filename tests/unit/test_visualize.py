"""Tests for archive visualization parsing and cache behavior."""

import json
from pathlib import Path
import tempfile
import unittest

from scripts.visualize import parse_trace, parse_vcd, primitive_counts, render_archive, sha256


class VisualizeTests(unittest.TestCase):
    @staticmethod
    def write_result(verification):
        (verification / "vivado-result.json").write_text(
            json.dumps({"success": True}), encoding="utf-8")

    @staticmethod
    def write_files(run, verification, paths):
        (verification / "files.json").write_text(json.dumps([
            {"path": path.relative_to(run).as_posix(), "sha256": sha256(path)}
            for path in paths
        ]), encoding="utf-8")

    def test_trace_accepts_other_signals_and_unknowns(self):
        with tempfile.TemporaryDirectory() as directory:
            log = Path(directory) / "simulation.log"
            log.write_text("noise\nTRACE time_ns=2 valid=0 data=7\n"
                           "TRACE time_ns=4 valid=1 data=X\n", encoding="utf-8")
            series = parse_trace(log, ["data", "valid"])
            self.assertEqual(series["data"][0], (2.0, 7.0))
            self.assertNotEqual(series["data"][1][1], series["data"][1][1])
            self.assertEqual(series["valid"][1], (4.0, 1.0))

    def test_vcd_reads_changes_and_rejects_ambiguous_leaf(self):
        with tempfile.TemporaryDirectory() as directory:
            vcd = Path(directory) / "simulation.vcd"
            vcd.write_text("$timescale 10 ps $end\n"
                           "$scope module tb $end\n"
                           "$var wire 1 ! enable $end\n"
                           "$scope module dut $end\n"
                           "$var wire 4 \" count [3:0] $end\n"
                           "$var wire 1 # enable $end\n"
                           "$upscope $end\n$upscope $end\n"
                           "$enddefinitions $end\n#0\n0!\nb0000 \"\n"
                           "#100\n1!\nb1010 \"\n#200\nbxxxx \"\n",
                           encoding="utf-8")
            series = parse_vcd(vcd, ["tb.enable", "count"])
            self.assertEqual(series["tb.enable"], [(0.0, 0.0), (1.0, 1.0), (2.0, 1.0)])
            self.assertEqual(series["count"][:2], [(0.0, 0.0), (1.0, 10.0)])
            self.assertNotEqual(series["count"][-1][1], series["count"][-1][1])
            with self.assertRaisesRegex(ValueError, "2 matches"):
                parse_vcd(vcd, ["enable"])

    def test_archive_render_cache_and_invalidation(self):
        try:
            import matplotlib  # noqa: F401
        except ImportError:
            self.skipTest("Optional Matplotlib is unavailable")
        with tempfile.TemporaryDirectory() as directory:
            run = Path(directory) / "case"
            verification = run / "attempts" / "attempt_001" / "verification"
            (verification / "logs").mkdir(parents=True)
            (verification / "synth").mkdir()
            (run / "final").mkdir()
            (run / "final" / "selection.json").write_text('{"attempt": 1}', encoding="utf-8")
            log = verification / "logs" / "simulate.console.log"
            log.write_text("TRACE time_ns=5 flag=0\nTRACE time_ns=10 flag=1\n", encoding="utf-8")
            netlist = verification / "synth" / "synthesized.v"
            netlist.write_text("module demo;\nLUT2 #(\n) l0 ();\nFDRE ff0 ();\nendmodule\n", encoding="utf-8")
            self.write_result(verification)
            self.write_files(run, verification, [log, netlist])
            self.assertEqual(primitive_counts(netlist), {"LUT2": 1, "FDRE": 1})
            manifest_path, cached = render_archive(run, zoom_end_ns=8)
            self.assertFalse(cached)
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            self.assertEqual(manifest["source_kind"], "trace_samples")
            self.assertEqual(set(manifest["images"]),
                             {"waveform_full.png", "waveform_zoom.png", "synthesis_summary.png"})
            for name, digest in manifest["images"].items():
                image = manifest_path.parent / name
                self.assertEqual(image.read_bytes()[:8], b"\x89PNG\r\n\x1a\n")
                self.assertEqual(sha256(image), digest)
            self.assertEqual(render_archive(run, zoom_end_ns=8), (manifest_path, True))
            log.write_text(log.read_text(encoding="utf-8") + "TRACE time_ns=15 flag=0\n",
                           encoding="utf-8")
            self.write_files(run, verification, [log, netlist])
            self.assertEqual(render_archive(run, zoom_end_ns=8), (manifest_path, False))
            (verification / "sim").mkdir()
            vcd = verification / "sim" / "simulation.vcd"
            vcd.write_text(
                "$timescale 1 ns $end\n$scope module tb $end\n"
                "$var wire 1 ! flag $end\n$upscope $end\n"
                "$enddefinitions $end\n#0\n0!\n#10\n1!\n", encoding="utf-8")
            self.write_files(run, verification, [log, netlist, vcd])
            self.assertEqual(render_archive(run, signals=["flag"]), (manifest_path, False))
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            self.assertEqual(manifest["source_kind"], "vcd_transitions")
            self.assertEqual(manifest["sources"]["waveform"]["path"],
                             "attempts/attempt_001/verification/sim/simulation.vcd")
            self.assertFalse((manifest_path.parent / "waveform_zoom.png").exists())

    def test_archive_render_rejects_cross_attempt_and_changed_evidence(self):
        with tempfile.TemporaryDirectory() as directory:
            run = Path(directory) / "case"
            verifications = []
            for number in (1, 2):
                verification = run / "attempts" / f"attempt_{number:03d}" / "verification"
                (verification / "logs").mkdir(parents=True)
                (verification / "sim").mkdir()
                (verification / "synth").mkdir()
                log = verification / "logs" / "simulate.console.log"
                log.write_text("TRACE time_ns=0 flag=0\n", encoding="utf-8")
                netlist = verification / "synth" / "synthesized.v"
                netlist.write_text("module demo;\nLUT1 l0 ();\nendmodule\n", encoding="utf-8")
                vcd = verification / "sim" / "simulation.vcd"
                vcd.write_text("$timescale 1 ns $end\n$scope module tb $end\n"
                               "$var wire 1 ! flag $end\n$upscope $end\n"
                               "$enddefinitions $end\n#0\n0!\n", encoding="utf-8")
                self.write_result(verification)
                self.write_files(run, verification, [log, netlist, vcd])
                verifications.append((verification, log, netlist, vcd))

            with self.assertRaisesRegex(ValueError, "selected attempt"):
                render_archive(run, attempt=2, signals=["flag"], vcd=verifications[0][3])
            verifications[1][2].write_text("module changed;\nLUT1 l0 ();\nendmodule\n",
                                           encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "source hash changed"):
                render_archive(run, attempt=2, signals=["flag"])


if __name__ == "__main__":
    unittest.main()
