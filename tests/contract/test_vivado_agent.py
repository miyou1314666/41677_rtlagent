"""Contract tests plus opt-in real-tool fault injection; no external packages."""

import os
from functools import partial
import json
import io
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from typing import Any
from unittest.mock import patch

from agent.tools.vivado.flow import discover_tools, read_drc, run_flow, run_stage
from scripts.incident_memory import consult_error_memory, remember_failure


INCIDENT_CATALOG = Path(__file__).resolve().parents[1] / "fixtures" / "incident_memory" / "catalog.json"


EXAMPLE = Path(__file__).resolve().parents[2] / "tests" / "fixtures" / "counter"


class CandidateCommandTests(unittest.TestCase):
    """External report invocation and output ownership without real EDA tools."""

    def test_explicit_report_exports_evidence_and_source_identity(self):
        from agent.vivado_agent import main
        from agent.tools.types import ToolResult
        for status in ("passed", "failed"):
            with self.subTest(status=status), tempfile.TemporaryDirectory() as folder:
                root = Path(folder)
                work = root / "scratch"
                work.mkdir()
                log = work / "synthesize.console.log"
                log.write_text("FODEX_SYNTH_PASS" if status == "passed" else "ERROR: failure")
                timing = work / "timing_summary.rpt"
                timing.write_text("test report")
                (work / "synthesize.tcl").write_text("# test script")
                report = {"success": status == "passed", "status": status,
                          "workdir": str(work), "result_file": str(work / "result.json"),
                          "inputs": [{"role": "rtl", "sha256": "a" * 64}],
                          "stages": [{"name": "synthesize", "log": str(log)}],
                          "artifacts": {"timing_summary.rpt": str(timing)}}
                outcome = ToolResult(status, "test", status == "failed", {"report": report})
                destination = root / "output with spaces"
                with patch("sys.argv", ["vivado", "--candidate-only", "--rtl", "final.sv",
                                        "--top", "TopModule", "--timing-report", "--out", str(destination)]), \
                        patch("agent.bootstrap.verification_backend") as backend, \
                        patch("sys.stdout", new_callable=io.StringIO) as stdout:
                    backend.return_value[1].return_value = outcome
                    self.assertEqual(main(), 0 if status == "passed" else 1)
                    self.assertTrue(backend.return_value[1].call_args.kwargs["timing_report"])
                    saved = json.loads(stdout.getvalue())["evidence"]["report"]
                self.assertEqual(saved["inputs"], report["inputs"])
                self.assertEqual(saved["success"], report["success"])
                self.assertEqual(Path(saved["artifacts"]["timing_summary.rpt"]).read_text(), "test report")
                self.assertEqual(Path(saved["stages"][0]["log"]).parent, destination)
                self.assertTrue((destination / "result.json").is_file())
                self.assertEqual(report["workdir"], str(work))

    def test_output_collision_and_wrong_mode_stop_before_tool_call(self):
        from agent.vivado_agent import main
        with tempfile.TemporaryDirectory() as folder:
            for arguments in (["--timing-report"],
                              ["--candidate-only", "--rtl", "final.sv", "--top", "TopModule",
                               "--out", folder]):
                with patch("sys.argv", ["vivado", *arguments]), \
                        patch("agent.bootstrap.verification_backend") as backend, \
                        patch("sys.stderr", new_callable=io.StringIO):
                    with self.assertRaises(SystemExit) as stopped:
                        main()
                    self.assertEqual(stopped.exception.code, 2)
                    backend.assert_not_called()


class ContractTests(unittest.TestCase):
    def test_native_linux_precedes_windows_install(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            native = root / "native"
            windows = root / "windows"
            native.mkdir()
            windows.mkdir()
            for name in ("vivado", "xvlog", "xelab", "xsim"):
                (native / name).touch()
                (windows / (name + ".bat")).touch()
            with patch("agent.tools.vivado.flow.platform.system", return_value="Linux"), \
                 patch("agent.tools.vivado.flow.shutil.which", return_value=str(native / "vivado")), \
                 patch("agent.tools.vivado.flow.os.access", return_value=True):
                found = discover_tools(windows)
            self.assertEqual(Path(found["vivado"]).resolve(), (native / "vivado").resolve())

    def test_fatal_text_blocks_zero_exit(self):
        with tempfile.TemporaryDirectory(prefix="fodex test ") as folder:
            # No quote metacharacters: the same invocation works through Windows cmd.
            record = run_stage("fatal", sys.executable,
                               ["-c", "print(chr(70)+chr(97)+chr(116)+chr(97)+chr(108)+chr(58))"],
                               Path(folder), 10)
            self.assertEqual(record["returncode"], 0)
            self.assertFalse(record["success"])

    def test_timeout_kills_process(self):
        processes = []
        spawn = subprocess.Popen

        def tracked_spawn(*args, **kwargs):
            process = spawn(*args, **kwargs)
            processes.append(process)
            return process

        with tempfile.TemporaryDirectory() as folder:
            try:
                with patch("agent.tools.execution.native.subprocess.Popen", side_effect=tracked_spawn):
                    record = run_stage("timeout", sys.executable, ["-c", "__import__('time').sleep(30)"],
                                       Path(folder), 1)
                self.assertTrue(record["timed_out"])
                self.assertFalse(record["success"])
                self.assertLess(record["duration_seconds"], 10)
            finally:
                # The execution deadline also bounds cleanup. Collect this test's
                # terminated probes before removing their Windows log files.
                for process in processes:
                    process.wait(timeout=2)
                    self.assertIsNotNone(process.returncode)

    def test_stage_warning_summary_is_bounded_while_log_is_retained(self):
        with tempfile.TemporaryDirectory() as folder:
            record = run_stage(
                "warnings", sys.executable,
                ["-c", "print('\\n'.join('WARNING: item '+str(i) for i in range(150)))"],
                Path(folder), 10)
            self.assertTrue(record["success"])
            self.assertEqual(record["warning_count"], 150)
            self.assertEqual(len(record["warnings"]), 100)
            self.assertTrue(record["warnings_truncated"])
            self.assertEqual(len(Path(record["log"]).read_text().splitlines()), 150)

    def test_drc_summary_preserves_board_findings(self):
        with tempfile.TemporaryDirectory() as folder:
            report = Path(folder) / "drc.rpt"
            report.write_text("Report DRC\nChecks found: 1\n"
                              "| NSTD-1 | Critical Warning | Unspecified I/O Standard | 1 |\n",
                              encoding="utf-8")
            findings = read_drc(report)
            self.assertEqual(findings[0]["rule"], "NSTD-1")
            self.assertEqual(findings[0]["severity"], "Critical Warning")

    def test_unrecognized_drc_cannot_be_treated_as_clean(self):
        with tempfile.TemporaryDirectory() as folder:
            report = Path(folder) / "drc.rpt"
            report.write_text("unexpected format\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                read_drc(report)

    def test_error_memory_matches_lesson_and_previous_incident(self):
        with tempfile.TemporaryDirectory() as folder:
            log = Path(folder) / "simulation.log"
            log.write_text("FODEX_TB_PASS\nFatal: intentional failure\n", encoding="utf-8")
            result = {"success": False, "error": "simulate failed", "current_stage": "simulate",
                      "result_file": str(Path(folder) / "result.json"),
                      "stages": [{"log": str(log), "marker_found": True}]}
            incidents = Path(folder) / "incidents"
            consult_error_memory(result, catalog_path=INCIDENT_CATALOG, incidents_dir=incidents)
            help_info = result["error_memory"]
            self.assertIn("simulation-assertion-failed", [x["id"] for x in help_info["lessons"]])
            self.assertEqual(help_info["previous_incidents"], [])
            first = help_info["incident"]
            consult_error_memory(result, catalog_path=INCIDENT_CATALOG, incidents_dir=incidents)
            self.assertEqual(result["error_memory"]["previous_incidents"][0]["path"], first)

    def test_unknown_error_stays_unreviewed(self):
        with tempfile.TemporaryDirectory() as folder:
            result = {"success": False, "error": "unknown failure", "result_file": "unused",
                      "stages": []}
            consult_error_memory(result, catalog_path=INCIDENT_CATALOG, incidents_dir=Path(folder))
            self.assertEqual(result["error_memory"]["lessons"], [])
            self.assertEqual(result["error_memory"]["keywords"], ["configuration", "unclassified_failure"])

    def test_timeout_cleanup_diagnostic_reaches_incident(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            log = root / "preflight.console.log"
            log.write_text("", encoding="utf-8")
            result = {"success": False, "error": "preflight failed", "current_stage": "preflight",
                      "result_file": str(root / "result.json"),
                      "test_context": {"test_id": "fault-injection", "intentional_fault_injection": True},
                      "stages": [{"log": str(log), "timed_out": True,
                                  "cleanup_error": "taskkill returned 1: ERROR: Access denied"}]}
            consult_error_memory(result, catalog_path=INCIDENT_CATALOG, incidents_dir=root / "incidents")
            incident = json.loads(Path(result["error_memory"]["incident"]).read_text(encoding="utf-8"))
            self.assertIn("windows-timeout-wrapper-cleanup",
                          [lesson["id"] for lesson in result["error_memory"]["lessons"]])
            self.assertIn("taskkill returned 1", incident["diagnostic_tail"])
            self.assertTrue(incident["test_context"]["intentional_fault_injection"])


@unittest.skipUnless(os.environ.get("FODEX_TEST_VIVADO_ROOT"), "Set FODEX_TEST_VIVADO_ROOT to run real Vivado")
class RealVivadoTests(unittest.TestCase):
    def execute(self, *, expected_failure=False, **overrides):
        settings: dict[str, Any] = dict(rtl=[EXAMPLE / "counter.v"], testbench=[EXAMPLE / "tb_counter.sv"],
                        constraints=[EXAMPLE / "counter.xdc"], top="counter", tb_top="tb_counter",
                        part=os.environ.get("FODEX_TEST_VIVADO_PART", "xc7a35tcpg236-1"),
                        vivado_root=os.environ["FODEX_TEST_VIVADO_ROOT"],
                        timeout=int(os.environ.get("FODEX_TEST_VIVADO_TIMEOUT", "180")))
        settings.update(overrides)
        result = run_flow(**settings)
        result["test_context"] = {"test_id": self.id(),
                                  "intentional_fault_injection": expected_failure}
        with patch("scripts.incident_memory.consult_error_memory",
                   partial(consult_error_memory, catalog_path=INCIDENT_CATALOG)):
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
