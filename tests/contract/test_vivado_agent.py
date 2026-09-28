"""Vivado adapter and Agent contract tests; no real Vivado required."""

from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from adapter.vivado_flow import discover_tools, read_drc, run_stage
from agent.error_memory import (
    consult_error_memory,
    diagnostic_window,
    get_lesson,
    search_lessons,
)
from agent.vivado_agent import main as vivado_main, summarize_result


class ContractTests(unittest.TestCase):
    @staticmethod
    def _successful_result():
        return {
            "success": True,
            "status": "passed",
            "current_stage": "synthesize",
            "top": "counter",
            "tb_top": "tb_counter",
            "part": "xc7a35tcpg236-1",
            "vivado_version": "2025.2",
            "result_file": "runs/example/result.json",
            "stages": [
                {"name": "compile", "success": True, "warnings": ["one"]},
                {"name": "simulate", "success": True, "warnings": []},
            ],
            "drc_findings": [{"rule": "NSTD-1"}],
            "timing_closure": True,
            "bitstream_ready": False,
            "inputs": {"rtl": ["counter.v"]},
        }

    def test_summary_keeps_navigation_and_counts_not_full_evidence(self):
        summary = summarize_result(self._successful_result())
        self.assertEqual(summary["completed_stages"], ["compile", "simulate"])
        self.assertEqual(summary["warning_count"], 1)
        self.assertEqual(summary["drc_finding_count"], 1)
        self.assertEqual(summary["result_file"], "runs/example/result.json")
        self.assertNotIn("stages", summary)
        self.assertNotIn("inputs", summary)

    def test_failure_summary_keeps_repair_navigation(self):
        result = self._successful_result()
        result.update({
            "success": False,
            "status": "failed",
            "current_stage": "simulate",
            "error": "simulate failed",
            "error_memory": {
                "matched_lesson_ids": ["simulation-assertion-failed"],
                "incident": "agent/error-memory/run.json",
            },
        })
        result["stages"][-1].update({"success": False, "log": "simulate.log"})
        summary = summarize_result(result)
        self.assertEqual(summary["failed_log"], "simulate.log")
        self.assertEqual(summary["matched_lesson_ids"], ["simulation-assertion-failed"])
        self.assertEqual(summary["incident"], "agent/error-memory/run.json")

    def test_main_defaults_to_summary_and_can_print_full_result(self):
        result = self._successful_result()
        with patch("agent.vivado_agent.run_flow", return_value=result), \
             patch("agent.vivado_agent.remember_failure") as remember:
            compact_stdout = StringIO()
            with redirect_stdout(compact_stdout):
                compact_code = vivado_main(["--demo"])
            full_stdout = StringIO()
            with redirect_stdout(full_stdout):
                full_code = vivado_main(["--demo", "--full-output"])
        compact = json.loads(compact_stdout.getvalue())
        full = json.loads(full_stdout.getvalue())
        self.assertEqual(compact_code, 0)
        self.assertEqual(full_code, 0)
        self.assertNotIn("stages", compact)
        self.assertEqual(full, result)
        self.assertEqual(remember.call_count, 2)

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
            with patch("adapter.vivado_flow.platform.system", return_value="Linux"), \
                 patch("adapter.vivado_flow.shutil.which", return_value=str(native / "vivado")), \
                 patch("adapter.vivado_flow.os.access", return_value=True):
                found = discover_tools(windows)
            self.assertEqual(Path(found["vivado"]), native / "vivado")

    def test_fatal_text_blocks_zero_exit(self):
        with tempfile.TemporaryDirectory(prefix="fodex test ") as folder:
            # No quote metacharacters: the same invocation works through Windows cmd.
            record = run_stage("fatal", sys.executable,
                               ["-c", "print(chr(70)+chr(97)+chr(116)+chr(97)+chr(108)+chr(58))"],
                               Path(folder), 10)
            self.assertEqual(record["returncode"], 0)
            self.assertFalse(record["success"])

    def test_timeout_kills_process(self):
        with tempfile.TemporaryDirectory() as folder:
            record = run_stage("timeout", sys.executable, ["-c", "__import__('time').sleep(30)"],
                               Path(folder), 1)
            self.assertTrue(record["timed_out"])
            self.assertFalse(record["success"])
            self.assertLess(record["duration_seconds"], 10)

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

    def test_error_memory_matches_shared_lesson_and_records_incident(self):
        with tempfile.TemporaryDirectory() as folder:
            log = Path(folder) / "simulation.log"
            log.write_text("FODEX_TB_PASS\nFatal: intentional failure\n", encoding="utf-8")
            result = {"success": False, "error": "simulate failed", "current_stage": "simulate",
                      "result_file": str(Path(folder) / "result.json"),
                      "stages": [{"log": str(log), "marker_found": True}]}
            incidents = Path(folder) / "incidents"
            consult_error_memory(result, incidents_dir=incidents)
            help_info = result["error_memory"]
            self.assertIn("simulation-assertion-failed",
                          help_info["matched_lesson_ids"])
            self.assertNotIn("previous_incidents", help_info)
            self.assertTrue(Path(help_info["incident"]).is_file())

    def test_error_memory_ranks_and_limits_compact_summaries(self):
        with tempfile.TemporaryDirectory() as folder:
            catalog = Path(folder) / "catalog.json"
            catalog.write_text(json.dumps({"lessons": [
                {"id": "broad", "keywords": ["failed"],
                 "cause": "broad cause", "actions": ["broad action"],
                 "verification": "broad verification"},
                {"id": "multiple", "stage": "preflight",
                 "keywords": ["failed", "wall clock timeout"],
                 "cause": "multiple cause", "actions": ["multiple action"],
                 "verification": "multiple verification"},
                {"id": "exact-code", "stage": "preflight",
                 "keywords": ["[Common 17-356]"],
                 "cause": "code cause",
                 "actions": ["one", "two", "three", "four"],
                 "verification": "full proof"},
            ]}), encoding="utf-8")
            matches = search_lessons(
                "ERROR: [Common 17-356] failed after wall clock timeout",
                "preflight", catalog, limit=2)
            self.assertEqual(matches["matched_lesson_ids"],
                             ["exact-code", "multiple"])
            self.assertEqual(matches["total_lesson_matches"], 3)
            self.assertTrue(matches["lessons_truncated"])
            self.assertNotIn("verification", matches["lesson_summaries"][0])
            self.assertTrue(matches["lesson_summaries"][0]["verification_available"])
            self.assertEqual(matches["lesson_summaries"][0]["actions"],
                             ["one", "two", "three"])
            self.assertTrue(matches["lesson_summaries"][0]["actions_truncated"])
            self.assertEqual(get_lesson("exact-code", catalog)["verification"],
                             "full proof")

    def test_unknown_error_stays_unreviewed(self):
        with tempfile.TemporaryDirectory() as folder:
            result = {"success": False, "error": "unknown failure", "result_file": "unused",
                      "stages": []}
            consult_error_memory(result, incidents_dir=Path(folder))
            self.assertEqual(result["error_memory"]["lesson_summaries"], [])
            self.assertEqual(result["error_memory"]["keywords"], ["configuration", "unclassified_failure"])

    def test_diagnostic_window_centers_causal_error(self):
        text = "\n".join([
            *(f"setup {index}" for index in range(20)),
            "context before",
            "ERROR: first causal diagnostic",
            "context after",
            *(f"irrelevant tail {index}" for index in range(40)),
        ])
        window = diagnostic_window(text)
        self.assertIn("context before", window)
        self.assertIn("ERROR: first causal diagnostic", window)
        self.assertIn("context after", window)
        self.assertNotIn("irrelevant tail 39", window)
        self.assertLess(len(window), len(text))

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
            consult_error_memory(result, incidents_dir=root / "incidents")
            incident = json.loads(Path(result["error_memory"]["incident"]).read_text(encoding="utf-8"))
            self.assertIn("windows-timeout-wrapper-cleanup",
                          result["error_memory"]["matched_lesson_ids"])
            self.assertIn("taskkill returned 1", incident["diagnostic_window"])
            self.assertNotIn("diagnostic_tail", incident)
            self.assertEqual(incident["evidence_log"], str(log))
            self.assertTrue(incident["test_context"]["intentional_fault_injection"])


if __name__ == "__main__":
    unittest.main()
