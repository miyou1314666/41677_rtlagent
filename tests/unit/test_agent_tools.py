"""Tests for protocol, filesystem, process, and FPGA text boundaries."""

import hashlib
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import os
from pathlib import Path
import tempfile
import threading
from typing import Any
import unittest
from unittest.mock import patch

from agent.models.chat import ChatClient
from agent.models.base import ModelError
from agent.tools.rtl import check_interface
from agent.solver.candidates import CandidateResponseError, extract_candidate, extract_rtl
from agent.run.workspace import Workspace
from agent.tools.vivado.candidate import availability, diagnostic_record, verify_candidate
from agent.tools.vivado.flow import run_flow
from agent.tools.execution.base import ProcessResult
from agent.verification.base import ToolResult
from agent.verification.selftest import TestbenchArtifact
from agent.verification.selftest_flow import verify_selftest


class RtlTests(unittest.TestCase):
    def test_helper_modules_preserved_without_renaming(self):
        code = "module Helper(); endmodule\nmodule TopModule(); Helper x(); endmodule"
        self.assertEqual(extract_rtl("```verilog\n" + code + "\n```"), code + "\n")
        self.assertIn("module Other", extract_rtl("module Other(); endmodule"))

    def test_incomplete_module_rejected(self):
        self.assertEqual(extract_rtl("module TopModule();"), "")
        self.assertEqual(extract_rtl("Here is code: module TopModule(); endmodule"), "")

    def test_strict_repair_patch_reconstructs_complete_rtl(self):
        parent = ("module TopModule(input a, output y);\n"
                  "  assign y = 1'b0;\n"
                  "endmodule\n")
        response = ("```diff\n--- previous.sv\n+++ revised.sv\n"
                    "@@ -1,3 +1,3 @@\n"
                    " module TopModule(input a, output y);\n"
                    "-  assign y = 1'b0;\n"
                    "+  assign y = a;\n"
                    " endmodule\n```")
        extracted = extract_candidate(
            response, parent_source=parent, allow_patch=True)
        self.assertEqual(extracted.source, parent.replace("1'b0", "a"))
        self.assertEqual(extracted.response_format, "unified_diff")
        self.assertEqual(extracted.patch_hunks, 1)

    def test_repair_can_fall_back_to_complete_rtl(self):
        code = "module TopModule(input a, output y); assign y = a; endmodule"
        extracted = extract_candidate(
            f"```verilog\n{code}\n```", parent_source="unused", allow_patch=True)
        self.assertEqual(extracted.source, code + "\n")
        self.assertEqual(extracted.response_format, "full_rtl")
        self.assertEqual(extracted.patch_hunks, 0)

    def test_repair_patch_rejects_unsafe_or_mismatched_input(self):
        parent = "module TopModule();\nendmodule\n"
        invalid = [
            ("--- a/solution.sv\n+++ b/solution.sv\n"
             "@@ -1,2 +1,2 @@\n-module TopModule();\n+module Other();\n endmodule"),
            ("--- previous.sv\n+++ revised.sv\n"
             "@@ -1,2 +1,2 @@\n-module Wrong();\n+module Other();\n endmodule"),
            ("--- previous.sv\n+++ revised.sv\n"
             "@@ -1,2 +1,2 @@\n module TopModule();\n endmodule"),
        ]
        for patch_text in invalid:
            with self.subTest(patch=patch_text), self.assertRaises(CandidateResponseError):
                extract_candidate(
                    f"```diff\n{patch_text}\n```",
                    parent_source=parent, allow_patch=True)

    def test_initial_generation_cannot_apply_a_patch(self):
        response = ("```diff\n--- previous.sv\n+++ revised.sv\n"
                    "@@ -0,0 +1 @@\n+module TopModule(); endmodule\n```")
        with self.assertRaises(CandidateResponseError):
            extract_candidate(response)

    def test_mislabeled_or_unfenced_diff_is_explained_but_not_applied(self):
        parent = "module TopModule();\nendmodule\n"
        diff = ("--- previous.sv\n+++ revised.sv\n@@ -1,2 +1,2 @@\n"
                "-module TopModule();\n+module Other();\n endmodule\n")
        for reply, reason in (("```verilog\n" + diff + "```", "placed in an RTL code fence"),
                              (diff, "without a diff code fence")):
            with self.subTest(reply=reply), self.assertRaisesRegex(CandidateResponseError, reason):
                extract_candidate(reply, parent_source=parent, allow_patch=True)
        accepted = extract_candidate("```diff\n" + diff + "```",
                                     parent_source=parent, allow_patch=True)
        self.assertEqual(accepted.source, parent.replace("TopModule", "Other"))

    def test_patch_mismatch_reports_parent_and_patch_coordinates(self):
        parent = "module TopModule();\nendmodule\n"
        response = ("```diff\n--- previous.sv\n+++ revised.sv\n"
                    "@@ -2 +2 @@\n-module Wrong();\n+endmodule\n```")
        with self.assertRaises(CandidateResponseError) as error:
            extract_candidate(response, parent_source=parent, allow_patch=True)
        message = str(error.exception)
        self.assertIn("hunk 1, patch line 4, parent line 2", message)
        self.assertIn("parent excerpt: 'endmodule'", message)
        self.assertIn("patch excerpt: 'module Wrong();'", message)

    def test_patch_mismatch_feedback_is_bounded_and_handles_end_of_parent(self):
        parent = "module TopModule();\nendmodule\n"
        for start, text, expected in ((2, "x" * 10_000, "parent excerpt: 'endmodule'"),
                                      (3, "missing", "<end of parent>")):
            response = ("```diff\n--- previous.sv\n+++ revised.sv\n"
                        f"@@ -{start} +{start} @@\n-{text}\n+endmodule\n```")
            with self.subTest(start=start), self.assertRaises(CandidateResponseError) as error:
                extract_candidate(response, parent_source=parent, allow_patch=True)
            self.assertIn(expected, str(error.exception))
            self.assertLess(len(str(error.exception)), 600)

    def test_inherited_width_and_reordered_ports(self):
        result = check_interface("module TopModule(output [7:0] z, input [7:0] a,b); endmodule", "",
                                 "module TopModule(input [7:0] b,a, output [7:0] z);", "TopModule")
        self.assertEqual(result.status, "passed")

    def test_explicit_mismatch_is_failure(self):
        result = check_interface("module TopModule(input a, output [3:0] y); endmodule", "",
                                 "module TopModule(input a, output [7:0] y);", "TopModule")
        self.assertEqual(result.status, "failed")

    def test_prompt_typo_advisory_and_buggy_module_not_authoritative(self):
        code = "module TopModule(input d, output q); endmodule"
        result = check_interface(code, " - input d\n - input q", "", "TopModule")
        self.assertEqual(result.status, "unknown")
        self.assertIn("Advisory", result.summary)
        result = check_interface(code, "Fix module TopModule(input d, input q); endmodule", "", "TopModule")
        self.assertEqual(result.status, "unknown")

    def test_symbolic_declarations_and_partial_prompt_are_unknown(self):
        for code, prompt in [
            ("module TopModule(input [W-1:0] a); endmodule", " - input a"),
            ("module TopModule(a); input [W-1:0] a; endmodule", " - input a"),
            ("module TopModule(input a); endmodule", " - input a\n - output b (WIDTH bits)"),
        ]:
            self.assertEqual(check_interface(code, prompt, "", "TopModule").status, "unknown")

    def test_missing_tools_are_not_success(self):
        with patch("agent.tools.vivado.candidate.discover_tools", side_effect=ValueError("not installed")):
            self.assertEqual(availability().status, "unavailable")


class FoundationTests(unittest.TestCase):
    def test_workspace_limits_and_symlink_escape(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            workspace = Workspace(root / "inside")
            workspace.write("ok.txt", "1234")
            self.assertEqual(workspace.read("ok.txt"), "1234")
            with self.assertRaises(ValueError):
                workspace.read("ok.txt", limit=3)
            with self.assertRaises(ValueError):
                workspace.write("../outside.txt", "bad")
            if os.name != "nt":
                (workspace.root / "link").symlink_to(root, target_is_directory=True)
                with self.assertRaises(ValueError):
                    workspace.write("link/outside.txt", "bad")

class CandidateFlowTests(unittest.TestCase):
    """Fake executable results verify orchestration, never actual RTL behavior."""

    def test_error_severity_or_subsystem_alone_does_not_authorize_repair(self):
        for stage, diagnostic in (
                ("compile", "ERROR: an unspecified failure"),
                ("compile", "ERROR: [VRFC 10-99999] an unspecified failure"),
                ("synthesize", "ERROR: [Synth 8-99999] an unspecified failure"),
                ("synthesize", "ERROR: [Common 17-99999] failure [solution.sv:3]"),
                ("compile", "ERROR: [Synth 8-99999] failure [solution.sv:3]"),
                ("compile", "ERROR: [VRFC 10-99999] failure [other.sv:3]")):
            with self.subTest(stage=stage, diagnostic=diagnostic):
                result, _ = self.run_flow(bad_stage=stage, diagnostic=diagnostic,
                                          bad_returncode=1)
                self.assertEqual(result.status, "unknown")
                self.assertFalse(result.retryable)
                self.assertEqual(result.evidence["report"]["diagnostic"]
                                 ["classification"]["category"], "unknown")

    def test_candidate_location_supports_new_hdl_diagnostic_numbers(self):
        for stage, family in (("compile", "VRFC"), ("elaborate", "XSIM"),
                              ("synthesize", "Synth")):
            with self.subTest(stage=stage):
                message = f"ERROR: [{family} 99-99999] new HDL diagnosis [solution.sv:3]"
                result, _ = self.run_flow(bad_stage=stage, diagnostic=message,
                                          bad_returncode=1)
                self.assertEqual(result.status, "failed")
                self.assertTrue(result.retryable)
                self.assertEqual(result.evidence["report"]["diagnostic"]
                                 ["classification"]["category"], "rtl")

    def test_supported_cause_after_unknown_error_is_the_repair_input(self):
        from agent.solver.stages import verification_observation
        concrete = "ERROR: [VRFC 10-2989] 'new_identifier' is not declared [solution.sv:3]"
        result, _ = self.run_flow(bad_stage="compile", bad_returncode=1,
                                  diagnostic="ERROR: unclassified tool message\n" + concrete)
        self.assertEqual(result.status, "failed")
        observation = verification_observation("attempt_001", "a" * 64, result)
        self.assertEqual(observation["diagnostic"]["summary"], concrete)
        self.assertEqual(observation["issues"][0]["log_lines"], [2])

    def test_rtl_evidence_survives_environment_failure_and_timeout(self):
        from agent.solver.stages import verification_observation
        concrete = "ERROR: [Synth 8-6859] multi-driven net new_signal [solution.sv:3]"
        for extra, timed_out, owner in (
                ("ERROR: cannot write checkpoint: no space left on device", False, "environment"),
                ("", True, "cancellation")):
            with self.subTest(timed_out=timed_out):
                result, _ = self.run_flow(bad_stage="synthesize", bad_returncode=1,
                                          diagnostic=concrete + "\n" + extra, timed_out=timed_out)
                self.assertEqual(result.status, "unavailable")
                self.assertFalse(result.retryable)
                observation = verification_observation("attempt_001", "a" * 64, result)
                self.assertEqual(observation["cause"]["owner"], owner)
                self.assertFalse(observation["cause"]["actionable"])
                self.assertTrue(any(item["owner"] == "candidate" for item in observation["issues"]))
                if timed_out:
                    self.assertEqual(observation["execution_state"], "timed_out")
                else:
                    self.assertTrue(any(item["owner"] == "environment" for item in observation["issues"]))

    def test_quoted_source_line_diagnostic_is_bound_to_candidate(self):
        message = 'ERROR: [XSIM 43-4286] "solution.sv" Line 29. Undefined system function \'$abs\''
        result, _ = self.run_flow(bad_stage="elaborate", diagnostic=message, bad_returncode=1)
        self.assertEqual(result.status, "failed")
        self.assertEqual(result.evidence["report"]["diagnostic"]["primary"]["location"],
                         {"file": "solution.sv", "line": 29})

    def run_flow(self, *, bad_stage=None, diagnostic="", bad_returncode=0, missing_artifact=False,
                 code="module TopModule(input a, output y); assign y=a; endmodule",
                 verification_scope=None, timed_out=False, cleanup_error=None,
                 timing_report=False, omit_artifact=None, allow_latches=False):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        source = root / "source.sv"
        source.write_text(code, encoding="utf-8")
        calls = []

        def fake_execute(argv, *, cwd, log, timeout):
            name = log.name.split(".")[0]
            calls.append((name, argv, timeout))
            text = {"preflight": "FODEX_PREFLIGHT_PASS\n",
                    "synthesize": "FODEX_SYNTH_PASS\n"}.get(name, "")
            if name == bad_stage:
                text = diagnostic
            if name == "synthesize" and not missing_artifact:
                self.synthesis_script = (cwd / "synthesize.tcl").read_text()
                filenames = ["synthesized.dcp", "utilization.rpt"]
                if timing_report:
                    filenames.append("timing_summary.rpt")
                for filename in filenames:
                    if filename != omit_artifact:
                        (cwd / filename).write_text("fake contract evidence")
            log.write_text(text, encoding="utf-8", newline="")
            return ProcessResult(bad_returncode if name == bad_stage else 0,
                                 timed_out if name == bad_stage else False,
                                 0.001, str(log),
                                 cleanup_error if name == bad_stage else None)

        tools = {name: name for name in ("vivado", "xvlog", "xelab", "xsim")}
        with patch.dict(os.environ, {"EDA_TMP": str(root)}), \
                patch("agent.tools.vivado.candidate.discover_tools", return_value=tools), \
                patch("agent.tools.vivado.candidate.native.execute", side_effect=fake_execute):
            options = ({"verification_scope": verification_scope}
                       if verification_scope is not None else {})
            result = verify_candidate(source, top="TopModule", timeout=10,
                                      timing_report=timing_report, allow_latches=allow_latches, **options)
        return result, calls

    def test_default_keeps_synthesis_evidence_without_timing_analysis(self):
        result, _ = self.run_flow()
        self.assertEqual(result.status, "passed")
        self.assertNotIn("report_timing_summary", self.synthesis_script)
        self.assertNotIn("create_clock", self.synthesis_script)
        self.assertIn("synth_design", self.synthesis_script)
        self.assertFalse(result.evidence["report"]["timing_report_requested"])
        self.assertEqual(set(result.evidence["report"]["artifacts"]),
                         {"synthesized.dcp", "utilization.rpt"})
        for name in ("synthesized.dcp", "utilization.rpt"):
            with self.subTest(missing=name):
                result, _ = self.run_flow(omit_artifact=name)
                self.assertEqual(result.status, "unavailable")

    def test_unconfirmed_process_exit_is_unavailable_with_unknown_returncode(self):
        result, _ = self.run_flow(bad_stage='compile', bad_returncode=None,
                                  timed_out=True, cleanup_error='cleanup deadline exhausted')
        self.assertEqual(result.status, 'unavailable')
        report = result.evidence['report']
        self.assertIsNone(report['stages'][-1]['returncode'])
        self.assertEqual(report['stages'][-1]['cleanup_error'], 'cleanup deadline exhausted')

    def test_explicit_timing_report_requires_report_and_keeps_errors(self):
        result, _ = self.run_flow(timing_report=True)
        self.assertEqual(result.status, "passed")
        self.assertIn("create_clock -period 5.000", self.synthesis_script)
        self.assertIn("report_timing_summary", self.synthesis_script)
        self.assertIn("timing_summary.rpt", result.evidence["report"]["artifacts"])
        self.assertEqual(result.evidence["report"]["timing_closure"], "not_verified")
        result, _ = self.run_flow(timing_report=True, omit_artifact="timing_summary.rpt")
        self.assertEqual(result.status, "unavailable")
        for enabled in (False, True):
            result, _ = self.run_flow(timing_report=enabled, bad_stage="synthesize",
                                     diagnostic="ERROR: [Synth 8-1] invalid RTL\nFODEX_SYNTH_PASS")
            self.assertEqual(result.status, "failed")
            self.assertTrue(result.retryable)
        with self.assertRaises(ValueError):
            self.run_flow(timing_report=True, verification_scope="compile_elaborate")

    def test_success_has_no_simulation_or_official_grade(self):
        result, calls = self.run_flow()
        self.assertEqual(result.status, "passed")
        self.assertEqual([item[0] for item in calls], ["preflight", "compile", "elaborate", "synthesize"])
        self.assertIn("-timescale", calls[2][1])
        self.assertGreaterEqual(calls[0][2], calls[-1][2])
        self.assertEqual(result.evidence["report"]["simulation"], "not_run")
        self.assertIsNone(result.evidence["report"]["official_level"])
        self.assertEqual(result.evidence["report"]["vivado_version"], "2026.1")

    def test_compile_elaborate_success_cannot_confirm_interface_or_synthesis(self):
        result, calls = self.run_flow(verification_scope="compile_elaborate")
        report = result.evidence["report"]
        self.assertEqual(result.status, "unknown")
        self.assertFalse(result.retryable)
        self.assertFalse(report["success"])
        self.assertTrue(report["compile_elaborate_passed"])
        self.assertEqual(report["verification_scope"], "compile_elaborate")
        self.assertEqual([item[0] for item in calls], ["preflight", "compile", "elaborate"])
        self.assertEqual([stage["name"] for stage in report["stages"]],
                         ["preflight", "compile", "elaborate"])
        self.assertTrue(all(stage["success"] for stage in report["stages"]))
        self.assertEqual(report["artifacts"], {})
        self.assertFalse((Path(report["workdir"]) / "synthesize.tcl").exists())
        self.assertIn("interface remains unconfirmed", result.summary)
        self.assertEqual(report["simulation"], "not_run")
        self.assertIsNone(report["official_level"])
        self.assertGreaterEqual(calls[0][2], calls[-1][2])
        retained = json.loads(Path(result.evidence["result_file"]).read_text(encoding="utf-8"))
        self.assertEqual(retained, report)

    def test_compile_elaborate_repairs_only_located_candidate_compiler_errors(self):
        for stage, code in (("compile", "VRFC 10-4982"), ("elaborate", "XSim 43-3316")):
            for returncode in (0, 1):
                with self.subTest(stage=stage, returncode=returncode):
                    result, calls = self.run_flow(
                        verification_scope="compile_elaborate", bad_stage=stage,
                        bad_returncode=returncode,
                        diagnostic=f"ERROR: [{code}] invalid declaration [solution.sv:1]")
                    self.assertEqual(result.status, "failed")
                    self.assertTrue(result.retryable)
                    report = result.evidence["report"]
                    self.assertFalse(report["success"])
                    self.assertFalse(report["compile_elaborate_passed"])
                    self.assertEqual(report["diagnostic"]["primary"]["location"],
                                     {"file": "solution.sv", "line": 1})
                    self.assertEqual(calls[-1][0], stage)
                    self.assertNotIn("synthesize", [item[0] for item in calls])

    def test_compile_elaborate_uncertain_errors_do_not_drive_rtl_repair(self):
        diagnostics = [
            "ERROR: [Common 17-69] command failed [solution.sv:1]",
            "ERROR: [VRFC 10-4982] syntax error without a source location",
            "ERROR: [VRFC 10-4982] syntax error [other.sv:1]",
            "ERROR: [VRFC 10-4982] syntax error [../other/solution.sv:1]",
            "ERROR: [VRFC 10-4982] syntax error [solution.sv:0]",
            ("ERROR: [VRFC 10-4982] syntax error without a source location\n"
             "WARNING: source note [solution.sv:1]"),
        ]
        for diagnostic in diagnostics:
            with self.subTest(diagnostic=diagnostic):
                result, calls = self.run_flow(
                    verification_scope="compile_elaborate", bad_stage="compile",
                    diagnostic=diagnostic, bad_returncode=1)
                self.assertEqual(result.status, "unknown")
                self.assertFalse(result.retryable)
                self.assertFalse(result.evidence["report"]["compile_elaborate_passed"])
                self.assertEqual([item[0] for item in calls], ["preflight", "compile"])

    def test_compile_elaborate_concrete_error_after_wrapper_is_repairable(self):
        for stage, code in (("compile", "VRFC 10-4982"), ("elaborate", "XSim 43-3316")):
            with self.subTest(stage=stage):
                result, calls = self.run_flow(
                    verification_scope="compile_elaborate", bad_stage=stage, bad_returncode=1,
                    diagnostic="ERROR: [Common 17-69] command failed\n"
                    f"ERROR: [{code}] invalid declaration [solution.sv:1]")
                self.assertEqual(result.status, "failed")
                self.assertTrue(result.retryable)
                primary = result.evidence["report"]["diagnostic"]["primary"]
                self.assertEqual(primary["diagnostic_codes"], [f"[{code}]"])
                self.assertEqual(primary["location"], {"file": "solution.sv", "line": 1})
                self.assertEqual(primary["log_lines"], [2])
                self.assertEqual(calls[-1][0], stage)

    def test_compile_elaborate_environment_failures_take_precedence(self):
        located = "ERROR: [VRFC 10-4982] invalid declaration [solution.sv:1]"
        cases = [
            {"bad_stage": "preflight", "diagnostic": located},
            {"bad_stage": "compile", "diagnostic": "License checkout failed\n" + located},
            {"bad_stage": "compile", "diagnostic": located, "timed_out": True},
            {"bad_stage": "compile", "diagnostic": located, "cleanup_error": "still running"},
            {"bad_stage": "compile", "diagnostic": located, "bad_returncode": -11},
            {"bad_stage": "compile", "diagnostic": "", "bad_returncode": 1},
        ]
        for case in cases:
            with self.subTest(case=case):
                result, calls = self.run_flow(verification_scope="compile_elaborate", **case)
                self.assertEqual(result.status, "unavailable")
                self.assertFalse(result.retryable)
                self.assertFalse(result.evidence["report"]["compile_elaborate_passed"])
                self.assertNotIn("synthesize", [item[0] for item in calls])

    def test_compile_elaborate_stops_when_shared_budget_expires(self):
        with patch("agent.tools.vivado.candidate.time.monotonic",
                   side_effect=[0.0, 0.0, 1.0, 11.0]):
            result, calls = self.run_flow(verification_scope="compile_elaborate")
        self.assertEqual(result.status, "unavailable")
        self.assertFalse(result.retryable)
        self.assertFalse(result.evidence["report"]["compile_elaborate_passed"])
        self.assertEqual([item[0] for item in calls], ["preflight", "compile"])
        self.assertEqual([item[2] for item in calls], [10.0, 9.0])

    def test_invalid_verification_scope_stops_before_tool_discovery(self):
        with patch("agent.tools.vivado.candidate.availability") as discover:
            with self.assertRaisesRegex(ValueError, "verification_scope"):
                verify_candidate(Path("unused.sv"), top="TopModule", timeout=10,
                                 verification_scope="synthesis_only")
        discover.assert_not_called()

    def test_dependency_words_in_notes_do_not_block_verification(self):
        result, calls = self.run_flow(code=(
            'module TopModule(input a, output y);\n'
            '// no `include or $readmemh dependency\n'
            '/* $readmemb is not used */\n'
            'localparam NOTE = "$readmemh `include";\n'
            'assign y = a; endmodule\n'))
        self.assertEqual(result.status, "passed")
        self.assertEqual([item[0] for item in calls],
                         ["preflight", "compile", "elaborate", "synthesize"])

    def test_real_external_dependencies_still_stop_before_tool_execution(self):
        for statement in ('`include "helper.svh"',
                          'initial $readmemh("image.hex", data);',
                          'initial $readmemb("image.bin", data);'):
            with self.subTest(statement=statement):
                result, calls = self.run_flow(code=(
                    'module TopModule();\n' + statement + '\nendmodule\n'))
                self.assertEqual(result.status, "unknown")
                self.assertEqual(calls, [])

    def test_zero_exit_error_blocks_dependent_stages(self):
        result, calls = self.run_flow(bad_stage="compile", diagnostic="ERROR: [VRFC 10-4982] syntax error")
        self.assertEqual(result.status, "failed")
        self.assertTrue(result.retryable)
        self.assertEqual(len(calls), 2)
        self.assertEqual(result.evidence["report"]["vivado_version"], "2026.1")

    def test_warning_flood_cannot_displace_structured_error(self):
        log = "\n".join([
            *[f"WARNING: unrelated generated clock warning {index}" for index in range(300)],
            "source context before the failure",
            ("ERROR: [VRFC 10-4982] syntax error near 'count'; "
             "Expected 8'h0A, got 8'h09 [solution.sv:42]"),
            "source context after the failure",
            "WARNING: signal 'count' has no driver [solution.sv:42]",
            "WARNING: unrelated reset warning [solution.sv:3]",
        ])

        details = diagnostic_record(log, limit=400, stage="compile")

        self.assertTrue(details["summary"].startswith("ERROR: [VRFC 10-4982]"))
        self.assertLessEqual(len(details["summary"]), 400)
        self.assertIn("source context before", details["summary"])
        self.assertIn("source context after", details["summary"])
        self.assertNotIn("generated clock warning", details["summary"])
        self.assertNotIn("unrelated reset warning", details["summary"])
        self.assertEqual(details["diagnostic_codes"], ["[VRFC 10-4982]"])
        self.assertEqual(details["location"], {"file": "solution.sv", "line": 42})
        self.assertEqual(details["expected"], "8'h0A")
        self.assertEqual(details["actual"], "8'h09")
        self.assertEqual(details["warnings"], [
            "WARNING: signal 'count' has no driver [solution.sv:42]"])

    def test_single_line_error_preserves_location_and_values(self):
        details = diagnostic_record(
            "ERROR: [VRFC 10-4982] Expected: identifier; actual: ; [solution.sv:12]")

        self.assertEqual(details["location"], {"file": "solution.sv", "line": 12})
        self.assertEqual(details["expected"], "identifier")
        self.assertEqual(details["actual"], ";")

    def test_candidate_report_retains_structured_diagnostic(self):
        diagnostic = "\n".join([
            *[f"WARNING: unrelated warning {index}" for index in range(200)],
            "FATAL: [Synth 8-2715] width mismatch [solution.sv:17]",
        ])

        result, _ = self.run_flow(bad_stage="synthesize", diagnostic=diagnostic)

        details = result.evidence["report"]["diagnostic"]
        self.assertTrue(result.summary.startswith("FATAL: [Synth 8-2715]"))
        self.assertEqual(details["stage"], "synthesize")
        self.assertEqual(details["diagnostic_codes"], ["[Synth 8-2715]"])
        self.assertEqual(details["location"], {"file": "solution.sv", "line": 17})
        self.assertEqual(details["source_ref"],
                         result.evidence["report"]["stages"][-1]["log"])
        self.assertEqual(details["primary"]["log_lines"], [201])

    def test_license_error_is_environment_even_with_zero_exit(self):
        from agent.solver.stages import verification_observation
        from agent.solver.routing import next_stage

        # A known license failure must override markers/artifacts even without
        # an ERROR prefix. Exercise the result all the way through solver routing.
        for stage in ("preflight", "compile", "elaborate", "synthesize"):
            for returncode in (0, 1):
                with self.subTest(stage=stage, returncode=returncode):
                    result, calls = self.run_flow(
                        bad_stage=stage, bad_returncode=returncode,
                        diagnostic="License checkout failed\nFODEX_PREFLIGHT_PASS\nFODEX_SYNTH_PASS\n")
                    self.assertEqual(result.status, "unavailable")
                    self.assertFalse(result.retryable)
                    self.assertEqual(calls[-1][0], stage)
                    observation = verification_observation("attempt_001", "a" * 64, result)
                    self.assertEqual(observation["cause"]["owner"], "license")
                    self.assertFalse(observation["cause"]["actionable"])
                    self.assertEqual(observation["diagnostic"]["summary"], "License checkout failed")
                    self.assertEqual(next_stage(
                        "vivado_verification", observation, round_number=1,
                        round_limit=3, remaining_s=300, skills_enabled=False),
                        "candidate_selection")

    def test_valid_license_notice_does_not_block_success(self):
        result, _ = self.run_flow(
            bad_stage="synthesize",
            diagnostic="INFO: [Common 17-3922] A valid Vivado license has been detected.\n"
                       "Your current license is active and will expire on 19-nov-2026.\n"
                       "FODEX_SYNTH_PASS\n")
        self.assertEqual(result.status, "passed")

    def test_generic_command_failure_is_unknown_across_candidate_stages(self):
        from agent.solver.stages import verification_observation
        from agent.solver.routing import can_repair

        for stage in ("compile", "elaborate", "synthesize"):
            for rc in (0, 1):
                for message in (
                        "ERROR: [Common 17-69] Command failed",
                        "ERROR: ERROR: [Common 17-69] Command failed: Vivado Synthesis failed"):
                    with self.subTest(stage=stage, returncode=rc, message=message):
                        result, calls = self.run_flow(
                            bad_stage=stage, diagnostic=message + "\nFODEX_SYNTH_PASS\n",
                            bad_returncode=rc)
                        self.assertEqual(result.status, "unknown")
                        self.assertFalse(result.retryable)
                        report = result.evidence["report"]
                        self.assertFalse(report["success"])
                        self.assertEqual(report["diagnostic"]["primary"]["summary"], message)
                        self.assertEqual(calls[-1][0], stage)
                        observation = verification_observation("attempt_001", "a" * 64, result)
                        self.assertEqual(observation["cause"]["owner"], "tool")
                        self.assertFalse(can_repair(
                            observation, round_number=1, round_limit=3, remaining_s=300))

    def test_concrete_error_after_generic_wrapper_remains_primary_and_repairable(self):
        wrapper = "ERROR: [Common 17-69] Command failed: Vivado Synthesis failed"
        for stage, concrete in (
                ("compile", "ERROR: [VRFC 10-2989] 'q' is not declared [solution.sv:1]"),
                ("elaborate", "ERROR: [XSIM 43-3316] unresolved reference 'q'"),
                ("synthesize", "ERROR: [Synth 8-2715] width mismatch [solution.sv:1]"),
                ("synthesize", "CRITICAL WARNING: [Synth 8-2] unresolved reference 'q'")):
            for lines in ((wrapper, concrete), (concrete, wrapper)):
                with self.subTest(stage=stage, lines=lines):
                    result, _ = self.run_flow(
                        bad_stage=stage, diagnostic="\n".join(lines), bad_returncode=1)
                    self.assertEqual(result.status, "failed")
                    self.assertTrue(result.retryable)
                    primary = result.evidence["report"]["diagnostic"]["primary"]
                    self.assertEqual(primary["summary"], concrete)
                    self.assertEqual(primary["log_lines"], [lines.index(concrete) + 1])
                    self.assertIn(wrapper, result.summary)

    def test_tcl_context_does_not_hide_concrete_failure_or_invent_a_cause(self):
        wrapper = "ERROR: [Common 17-69] Command failed: Vivado Synthesis failed"
        for cause, expected in (
                ("Command failed: Vivado Synthesis failed", "unknown"),
                ("can't read file solution.sv", "unknown")):
            with self.subTest(cause=cause):
                log = (wrapper + "\nFODEX_TCL_STAGE=synthesize\n"
                       "FODEX_TCL_ERRORCODE=NONE\nFODEX_TCL_ERRORINFO_BEGIN\n"
                       + cause + '\n    while executing\n"synth_design -top TopModule"\n'
                       "FODEX_TCL_ERRORINFO_END\n")
                result, _ = self.run_flow(bad_stage="synthesize", diagnostic=log, bad_returncode=1)
                self.assertEqual(result.status, expected)
                self.assertEqual(result.retryable, expected == "failed")

    def test_arbitrary_tcl_stack_text_does_not_authorize_rtl_repair(self):
        wrapper = "ERROR: [Common 17-69] Command failed"
        for cause in ("can't read file solution.sv", "invalid command name launch_worker",
                      "unexpected tool failure", "while executing"):
            with self.subTest(cause=cause):
                log = (wrapper + "\nFODEX_TCL_STAGE=synthesize\n"
                       "FODEX_TCL_ERRORCODE=NONE\nFODEX_TCL_ERRORINFO_BEGIN\n"
                       + cause + "\nFODEX_TCL_ERRORINFO_END\n")
                result, _ = self.run_flow(bad_stage="synthesize", diagnostic=log,
                                          bad_returncode=1)
                self.assertEqual(result.status, "unknown")
                self.assertFalse(result.retryable)

    def test_matching_tcl_rtl_diagnostic_is_primary_and_repairable(self):
        from agent.solver.stages import verification_observation
        from agent.solver.routing import can_repair

        wrapper = "ERROR: [Common 17-69] Command failed"
        for cause in ("[Synth 8-2715] width mismatch [solution.sv:3]",
                      "[Synth 8-6859] multi-driven net q"):
            for ending in ("\n", "\r\n"):
                with self.subTest(cause=cause, ending=ending):
                    log = ending.join((wrapper, "FODEX_TCL_STAGE=synthesize",
                                       "FODEX_TCL_ERRORCODE=NONE", "FODEX_TCL_ERRORINFO_BEGIN",
                                       cause, "    while executing", '"synth_design -top TopModule"',
                                       "FODEX_TCL_ERRORINFO_END", ""))
                    result, _ = self.run_flow(bad_stage="synthesize", diagnostic=log,
                                              bad_returncode=1)
                    self.assertEqual(result.status, "failed")
                    observation = verification_observation("attempt_001", "a" * 64, result)
                    self.assertEqual(observation["diagnostic"]["summary"], cause)
                    self.assertEqual(observation["diagnostic"]["log_lines"], [5])
                    self.assertTrue(can_repair(observation, round_number=1,
                                               round_limit=3, remaining_s=300))
                    self.assertIn(wrapper, result.summary)

    def test_invalid_tcl_context_cannot_authorize_repair_from_bare_message(self):
        wrapper = "ERROR: [Common 17-69] Command failed\n"
        context = ("FODEX_TCL_STAGE=synthesize\nFODEX_TCL_ERRORCODE=NONE\n"
                   "FODEX_TCL_ERRORINFO_BEGIN\n[Synth 8-2715] width mismatch\n"
                   "FODEX_TCL_ERRORINFO_END\n")
        for invalid in (context.replace("STAGE=synthesize", "STAGE=preflight"),
                        context.replace("FODEX_TCL_ERRORINFO_END\n", ""),
                        context.replace("FODEX_TCL_STAGE=synthesize\n", ""),
                        context.replace("FODEX_TCL_ERRORINFO_BEGIN\n", ""),
                        context.replace("[Synth 8-2715]", "[Common 17-69]"),
                        context.replace("[Synth 8-2715]", "[VRFC 10-4982]"),
                        context.replace("FODEX_TCL_ERRORINFO_END\n",
                                        "FODEX_TCL_STAGE=preflight\nFODEX_TCL_ERRORINFO_END\n")):
            with self.subTest(context=invalid):
                result, _ = self.run_flow(bad_stage="synthesize", diagnostic=wrapper + invalid,
                                          bad_returncode=1)
                self.assertEqual(result.status, "unknown")
                self.assertFalse(result.retryable)

    def test_filesystem_error_blocks_repair_even_with_completion_evidence(self):
        diagnostics = (
            "ERROR: [Common 17-1257] Failed to create directory 'C'.",
            "ERROR: couldn't open \"utilization.rpt\": permission denied",
            "ERROR: cannot write \"synthesized.dcp\": no space left on device",
            "ERROR: couldn't create \"synthesized.dcp\": read-only file system",
        )
        for diagnostic in diagnostics:
            for rc in (0, 1):
                with self.subTest(diagnostic=diagnostic, returncode=rc):
                    result, _ = self.run_flow(
                        bad_stage="synthesize", diagnostic=diagnostic + "\nFODEX_SYNTH_PASS\n",
                        bad_returncode=rc)
                    self.assertEqual(result.status, "unavailable")
                    self.assertFalse(result.retryable)
                    report = result.evidence["report"]
                    self.assertFalse(report["success"])
                    self.assertTrue(report["artifacts"])
                    self.assertTrue(report["stages"][-1]["marker_found"])
                    self.assertEqual(report["stages"][-1]["filesystem_error"]["text"], diagnostic)

    def test_filesystem_words_in_rtl_errors_do_not_suppress_repair(self):
        for diagnostic in (
                "ERROR: [VRFC 10-2989] 'directory' is not declared [solution.sv:1]",
                "ERROR: [VRFC 10-2989] 'permission' is not declared [solution.sv:1]"):
            with self.subTest(diagnostic=diagnostic):
                result, _ = self.run_flow(bad_stage="synthesize", diagnostic=diagnostic,
                                          bad_returncode=1)
                self.assertEqual(result.status, "failed")
                self.assertTrue(result.retryable)

    def test_matching_tcl_resource_errno_prevents_rtl_repair(self):
        for code in ("EACCES", "EPERM", "EROFS", "ENOSPC", "EDQUOT"):
            for ending in ("\n", "\r\n"):
                with self.subTest(code=code, ending=ending):
                    diagnostic = ending.join((
                        "ERROR: [Common 17-69] Command failed",
                        "FODEX_TCL_STAGE=synthesize",
                        f"FODEX_TCL_ERRORCODE=POSIX {code} {{OS message}}",
                        "FODEX_TCL_ERRORINFO_BEGIN", "stack details",
                        "FODEX_TCL_ERRORINFO_END", "FODEX_SYNTH_PASS", ""))
                    result, _ = self.run_flow(bad_stage="synthesize", diagnostic=diagnostic)
                    self.assertEqual(result.status, "unavailable")
                    self.assertFalse(result.retryable)
                    self.assertEqual(result.evidence["report"]["diagnostic"]
                                     ["tcl_resource_error"]["error_code"], code)

    def test_incomplete_wrong_stage_and_unknown_tcl_context_keeps_repair(self):
        header = ("FODEX_TCL_STAGE=synthesize\n"
                  "FODEX_TCL_ERRORCODE=POSIX EACCES {OS message}\n"
                  "FODEX_TCL_ERRORINFO_BEGIN\n")
        for context in (header.replace("synthesize", "preflight"),
                        header.replace("EACCES", "ENOENT"),
                        header.replace("POSIX EACCES", "NONE"),
                        header.replace("EACCES", "EACCES_UNKNOWN"),
                        header.replace("FODEX_TCL_ERRORINFO_BEGIN", "truncated"),
                        "\n".join("# " + line for line in header.splitlines()),
                        "\n".join("INFO: " + line for line in header.splitlines())):
            with self.subTest(context=context):
                result, _ = self.run_flow(bad_stage="synthesize", bad_returncode=1,
                    diagnostic="ERROR: [Synth 8-2] unresolved reference 'q'\n"
                    "ERROR: [Common 17-69] Command failed\n" + context)
                self.assertEqual(result.status, "failed")
                self.assertTrue(result.retryable)
        result, _ = self.run_flow(bad_stage="compile", bad_returncode=1,
            diagnostic="ERROR: [VRFC 10-2989] 'EACCES' is not declared\n" + header)
        self.assertEqual(result.status, "failed")
        self.assertTrue(result.retryable)

    def test_license_identifier_compile_error_can_be_repaired(self):
        result, calls = self.run_flow(
            bad_stage="compile", diagnostic="ERROR: [VRFC 10-2989] 'license' is not declared")
        self.assertEqual(result.status, "failed")
        self.assertTrue(result.retryable)
        self.assertEqual([call[0] for call in calls], ["preflight", "compile"])

    def test_process_crash_preserves_exit_code_without_requesting_rtl_repair(self):
        log = ("INFO: [Common 17-3922] A valid Vivado license has been detected.\n"
               "INFO: [Synth 8-6155] done synthesizing module 'TopModule'\n")
        for returncode in (0xC0000374, -1073740940, -11):
            with self.subTest(returncode=returncode):
                result, calls = self.run_flow(
                    bad_stage="synthesize", diagnostic=log, bad_returncode=returncode)
                self.assertEqual(result.status, "unavailable")
                self.assertFalse(result.retryable)
                report = result.evidence["report"]
                self.assertFalse(report["success"])
                self.assertEqual(report["stages"][-1]["returncode"], returncode)
                self.assertFalse(report["stages"][-1]["timed_out"])
                process_exit = report["diagnostic"]["process_exit"]
                self.assertEqual(process_exit["returncode"], returncode)
                if returncode == -11:
                    self.assertEqual(process_exit["kind"], "signal")
                    self.assertEqual(process_exit["signal"], 11)
                else:
                    self.assertEqual(process_exit["kind"], "windows_exception")
                    self.assertEqual(int(process_exit["hex_code"], 16), 0xC0000374)
                    self.assertEqual(process_exit["name"], "STATUS_HEAP_CORRUPTION")
                self.assertEqual(report["diagnostic"]["diagnostic_codes"], [])
                self.assertEqual([call[0] for call in calls],
                                 ["preflight", "compile", "elaborate", "synthesize"])

    def test_unsuccessful_exit_without_rtl_diagnostic_is_unavailable(self):
        for log in ("", "INFO: [Synth 8-6155] done synthesizing module 'TopModule'\n"):
            for returncode in (1, 2):
                with self.subTest(log=log, returncode=returncode):
                    result, _ = self.run_flow(
                        bad_stage="synthesize", diagnostic=log, bad_returncode=returncode)
                    self.assertEqual(result.status, "unavailable")
                    self.assertFalse(result.retryable)
                    self.assertEqual(result.evidence["report"]["stages"][-1]["returncode"], returncode)

    def test_crash_feedback_is_bounded_while_the_complete_log_is_retained(self):
        log = ("INFO: [Common 17-3922] A valid Vivado license has been detected.\n"
               + "INFO: synthesis progress " + "detail " * 1000 + "\n")
        result, _ = self.run_flow(
            bad_stage="synthesize", diagnostic=log, bad_returncode=0xC0000374)
        details = result.evidence["report"]["diagnostic"]
        self.assertEqual(result.status, "unavailable")
        self.assertLessEqual(len(result.summary), 2000)
        self.assertLessEqual(len(details["summary"]), 2000)
        self.assertTrue(details["truncated"])
        self.assertIn("0xC0000374", details["primary"]["summary"])
        self.assertNotIn("INFO:", details["primary"]["summary"])
        self.assertEqual(details["diagnostic_codes"], [])
        self.assertIsNone(details["location"])
        self.assertEqual(Path(details["source_ref"]).read_text(encoding="utf-8"), log)

    def test_zero_exit_without_synthesis_completion_is_unavailable(self):
        result, _ = self.run_flow(
            bad_stage="synthesize",
            diagnostic="INFO: [Synth 8-6155] done synthesizing module 'TopModule'\n")
        self.assertEqual(result.status, "unavailable")
        self.assertFalse(result.retryable)
        self.assertFalse(result.evidence["report"]["stages"][-1]["marker_found"])

    def test_rtl_diagnostics_remain_repairable_for_zero_and_nonzero_exit(self):
        notice = "INFO: [Common 17-3922] A valid Vivado license has been detected.\n"
        cases = (
            ("compile", "ERROR: [VRFC 10-9336] redeclaration of ANSI port 'q' "
             "is not allowed [solution.sv:13]", "[VRFC 10-9336]"),
            ("synthesize", "ERROR: [Synth 8-2715] width mismatch [solution.sv:17]",
             "[Synth 8-2715]"),
            ("synthesize", "CRITICAL WARNING: [Synth 8-9873] overwriting previous "
             "definition [solution.sv:70]", "[Synth 8-9873]"),
        )
        for stage, diagnostic, code in cases:
            for returncode in (0, 1, 2):
                with self.subTest(stage=stage, code=code, returncode=returncode):
                    result, calls = self.run_flow(
                        bad_stage=stage, diagnostic=notice + diagnostic,
                        bad_returncode=returncode)
                    self.assertEqual(result.status, "failed")
                    self.assertTrue(result.retryable)
                    details = result.evidence["report"]["diagnostic"]
                    self.assertEqual(details["primary"]["summary"], diagnostic)
                    self.assertEqual(details["diagnostic_codes"], [code])
                    self.assertEqual(calls[-1][0], stage)
                    self.assertEqual(len(calls), 2 if stage == "compile" else 4)

    def test_success_marker_without_required_artifacts_is_unavailable(self):
        result, _ = self.run_flow(missing_artifact=True)
        self.assertEqual(result.status, "unavailable")
        self.assertFalse(result.retryable)

    def test_wrong_version_stops_before_compile(self):
        result, calls = self.run_flow(bad_stage="preflight", diagnostic="ERROR: Required Vivado version is 2026.1")
        self.assertEqual(result.status, "unavailable")
        self.assertEqual(len(calls), 1)

    def test_dut_synthesis_reuses_the_full_flow_latch_policy(self):
        result, _ = self.run_flow()
        script = (Path(result.evidence["report"]["workdir"]) / "synthesize.tcl").read_text()
        self.assertIn("Latches require explicit design review", script)
        self.assertIn("REF_NAME =~ LD*", script)
        self.assertEqual(result.evidence["report"]["policy"], {"allow_latches": False})


    def test_explicit_latch_requirement_removes_only_the_latch_rejection(self):
        result, calls = self.run_flow(allow_latches=True)
        script = (Path(result.evidence["report"]["workdir"]) / "synthesize.tcl").read_text()
        self.assertNotIn("Latches require explicit design review", script)
        self.assertIn("synth_design", script)
        self.assertEqual(len(calls), 4)
        self.assertEqual(result.evidence["report"]["policy"], {"allow_latches": True})


    def test_latch_policy_rejects_non_boolean_before_tools(self):
        for invalid in ("false", 0, None):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                verify_candidate(Path("not-read.sv"), top="TopModule", timeout=1,
                                 allow_latches=invalid)



class SelftestDiagnosticTests(unittest.TestCase):
    def test_only_failed_stage_log_is_summarized(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            source = root / "solution.sv"
            source.write_text("module TopModule(input a, output y); assign y=a; endmodule")
            testbench_path = root / "tb_fodex.sv"
            testbench_path.write_text(
                "module tb_fodex; TopModule dut(); initial $finish; endmodule")
            testbench = TestbenchArtifact(
                testbench_path, hashlib.sha256(testbench_path.read_bytes()).hexdigest(), ())
            preflight_log = root / "preflight.console.log"
            compile_log = root / "compile.console.log"
            preflight_log.write_text("\n".join(
                f"WARNING: passed-stage noise {index}" for index in range(300)))
            compile_log.write_text(
                "ERROR: [VRFC 10-4982] syntax error [solution.sv:23]\n")
            report = {
                "success": False,
                "status": "failed",
                "current_stage": "compile",
                "result_file": str(root / "result.json"),
                "stages": [
                    {"name": "preflight", "success": True, "log": str(preflight_log)},
                    {"name": "compile", "success": False, "log": str(compile_log)},
                ],
            }

            result = verify_selftest(
                source, testbench=testbench, top="TopModule", timeout=10,
                run_design=lambda **_kwargs: report,
                check_availability=lambda: ToolResult("passed", "available"))

        self.assertEqual(result.status, "failed")
        self.assertIn("ERROR: [VRFC 10-4982]", result.summary)
        self.assertNotIn("passed-stage noise", result.summary)
        self.assertEqual(result.evidence["report"]["diagnostic"]["location"],
                         {"file": "solution.sv", "line": 23})


class FullFlowPolicyTests(unittest.TestCase):
    def test_latch_gate_is_removed_only_by_explicit_problem_policy(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            rtl = root / "design.sv"
            tb = root / "tb.sv"
            rtl.write_text("module design(input d,en, output reg q); always_latch if(en) q=d; endmodule")
            tb.write_text('module tb; initial begin $display("FODEX_TB_PASS"); end endmodule')
            scripts = []

            def fake_execute(argv, *, cwd, log, timeout):
                name = log.name.split(".")[0]
                content = ""
                if name == "preflight":
                    content = "FODEX_VERSION=2026.1\nFODEX_PREFLIGHT_PASS\n"
                elif name == "simulate":
                    content = "FODEX_TB_PASS\n"
                    (cwd / "simulation.wdb").write_bytes(b"wdb")
                    (cwd / "simulation.vcd").write_bytes(b"vcd")
                elif name == "synthesize":
                    scripts.append((cwd / "synthesize.tcl").read_text())
                    content = "FODEX_SYNTH_PASS\n"
                    for filename in ("utilization.rpt", "timing_summary.rpt",
                                     "synthesized.v", "synthesized.dcp"):
                        (cwd / filename).write_text("evidence")
                    (cwd / "drc.rpt").write_text("Report DRC\nChecks found: 0\n")
                log.write_text(content)
                return ProcessResult(0, False, 0.001, str(log))

            tools = {name: name for name in ("vivado", "xvlog", "xelab", "xsim")}
            settings = {"rtl": [rtl], "testbench": [tb], "top": "design", "tb_top": "tb",
                        "part": "test_part", "executor": fake_execute,
                        "required_version": "2026.1"}
            with patch.dict(os.environ, {"EDA_TMP": str(root)}), \
                    patch("agent.tools.vivado.flow.discover_tools", return_value=tools):
                rejected = run_flow(**settings, allow_latches=False)
                allowed = run_flow(**settings, allow_latches=True)
            self.assertTrue(rejected["success"])
            self.assertTrue(allowed["success"])
            self.assertIn("Latches require explicit design review", scripts[0])
            self.assertNotIn("Latches require explicit design review", scripts[1])


class TransportTests(unittest.TestCase):
    def setUp(self):
        outer = self
        self.status = 200
        self.truncated = False
        self.body: dict[str, Any] = {"choices": [{"message": {"content": "rtl"}, "finish_reason": "stop"}],
                     "usage": {"prompt_tokens": 12, "completion_tokens": 4,
                               "prompt_tokens_details": {
                                   "cached_tokens": 8, "cache_write_tokens": 2}}}
        self.requests: list[dict[str, Any]] = []
        self.required_user_agent = None

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                outer.requests.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
                accepted = (outer.required_user_agent is None or
                            self.headers.get("User-Agent") == outer.required_user_agent)
                self.send_response(outer.status if accepted else 403)
                if outer.truncated:
                    self.send_header("Transfer-Encoding", "chunked")
                    self.end_headers()
                    self.wfile.write(b"20\r\ntest-secret")
                    return
                self.end_headers()
                self.wfile.write(json.dumps(outer.body).encode())

            def log_message(self, format: str, *args: object) -> None:
                pass

        # Loopback assertions must not depend on ambient proxy configuration: urllib matches
        # no_proxy literally, so a wildcard entry such as "127.*" still routes these requests
        # through a configured http_proxy and the in-test handler is never reached.
        self._ambient_no_proxy = (os.environ.get("no_proxy"), os.environ.get("NO_PROXY"))
        os.environ["no_proxy"] = os.environ["NO_PROXY"] = "127.0.0.1,localhost"
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.client = ChatClient(f"http://127.0.0.1:{self.server.server_port}/v1", "test", "test-secret")

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()
        for name, value in zip(("no_proxy", "NO_PROXY"), self._ambient_no_proxy):
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value

    def test_request_and_usage(self):
        reply = self.client.complete([{"role": "user", "content": "test"}], timeout=3, max_tokens=100)
        self.assertEqual(reply.tokens_in, 12)
        self.assertEqual(reply.cached_tokens_in, 8)
        self.assertEqual(reply.cache_write_tokens_in, 2)
        self.assertEqual(self.requests[0]["max_tokens"], 100)
        self.assertFalse(self.requests[0]["stream"])
        self.assertNotIn("enable_thinking", self.requests[0])
        self.assertNotIn("thinking_budget", self.requests[0])
        self.assertNotIn("test-secret", repr(self.client))
        self.assertNotIn("chat_template_kwargs", self.requests[0])

    def test_configuration_client_can_explicitly_disable_thinking(self):
        from dataclasses import replace
        client = replace(self.client, enable_thinking=False)
        client.complete([], timeout=3, max_tokens=100)
        self.assertEqual(self.requests[0]["chat_template_kwargs"], {"enable_thinking": False})
        self.assertIsNone(self.client.enable_thinking, "ordinary generation/baseline must keep its original payload")

    def test_injected_manifest_generation_reaches_the_model_request(self):
        client = ChatClient.from_env(
            environment={"MODEL_NAME": "fixture", "LLM_BASE_URL": self.client.base_url},
            generation={"chat_template_kwargs": {"enable_thinking": False, "custom": 3},
                        "reasoning_effort": "medium"})
        client.complete([], timeout=3, max_tokens=16384)
        self.assertEqual(self.requests[0]["chat_template_kwargs"],
                         {"enable_thinking": False, "custom": 3})
        self.assertEqual(self.requests[0]["reasoning_effort"], "medium")
        self.assertEqual(self.requests[0]["max_tokens"], 16384)

    def test_siliconflow_environment_uses_top_level_thinking_parameter(self):
        environment = {
            "LLM_BASE_URL": self.client.base_url,
            "MODEL_NAME": "Qwen/Qwen3-14B",
            "SILICONFLOW_API_KEY": "siliconflow-test-secret",
            "LLM_ENABLE_THINKING": "on",
            "LLM_THINKING_FORMAT": "TOP_LEVEL",
        }
        with patch.dict(os.environ, environment, clear=True):
            client = ChatClient.from_env()
        client.complete([], timeout=3, max_tokens=100)
        self.assertEqual(client.name, "Qwen/Qwen3-14B")
        self.assertEqual(client.api_key, "siliconflow-test-secret")
        self.assertNotIn("siliconflow-test-secret", repr(client))
        self.assertIs(self.requests[0]["enable_thinking"], True)
        self.assertNotIn("chat_template_kwargs", self.requests[0])

    def test_invalid_thinking_environment_is_rejected(self):
        base = {"MODEL_NAME": "Qwen/Qwen3-14B"}
        with patch.dict(os.environ, {**base, "LLM_ENABLE_THINKING": "sometimes"},
                        clear=True), self.assertRaisesRegex(
                            ValueError, "LLM_ENABLE_THINKING"):
            ChatClient.from_env()
        with patch.dict(os.environ, {**base, "LLM_THINKING_FORMAT": "extra_body"},
                        clear=True), self.assertRaisesRegex(
                            ValueError, "LLM_THINKING_FORMAT"):
            ChatClient.from_env()

    def test_explicit_thinking_controls_do_not_reduce_output_limit(self):
        for enabled, budget in ((False, None), (True, 2048)):
            client = ChatClient(self.client.base_url, "test", enable_thinking=enabled,
                                thinking_budget=budget)
            client.complete([], timeout=3, max_tokens=8192)
            request = self.requests[-1]
            self.assertEqual(request["chat_template_kwargs"], {"enable_thinking": enabled})
            self.assertEqual(request.get("thinking_budget"), budget)
            self.assertEqual(request["max_tokens"], 8192)

    def test_reasoning_usage_preserves_reported_counts_without_rejecting_rtl(self):
        for key in ("completion_tokens_details", "output_tokens_details"):
            for count in (0, 3, 50000):
                with self.subTest(key=key, count=count):
                    self.body["usage"] = {"completion_tokens": 4,
                                          key: {"reasoning_tokens": count}}
                    reply = self.client.complete([], timeout=3, max_tokens=10)
                    self.assertEqual(reply.reasoning_tokens, count)
                    self.assertEqual(reply.content, "rtl")
        for details in (None, {}, [], {"reasoning_tokens": True},
                        {"reasoning_tokens": -1}, {"reasoning_tokens": "3"}):
            with self.subTest(details=details):
                self.body["usage"] = {"completion_tokens_details": details}
                reply = self.client.complete([], timeout=3, max_tokens=10)
                self.assertIsNone(reply.reasoning_tokens)
                self.assertEqual(reply.content, "rtl")

    def test_thinking_environment_is_validated_and_frozen(self):
        with patch.dict(os.environ, {"MODEL_NAME": "fixture", "LLM_ENABLE_THINKING": "true",
                                     "LLM_THINKING_BUDGET": "2048"}, clear=True):
            client = ChatClient.from_env()
        self.assertTrue(client.enable_thinking)
        self.assertEqual(client.thinking_budget, 2048)
        for enabled, budget in ((False, 32), (None, 32), (True, 0), (True, True)):
            with self.subTest(enabled=enabled, budget=budget), self.assertRaises(ValueError):
                ChatClient("http://localhost/v1", "fixture", enable_thinking=enabled,
                           thinking_budget=budget)

    def test_responses_style_usage_details_are_accepted_from_compatible_backend(self):
        self.body["usage"] = {
            "input_tokens": 20,
            "output_tokens": 5,
            "input_tokens_details": {"cached_tokens": 10, "cache_write_tokens": 4},
        }
        reply = self.client.complete([], timeout=3, max_tokens=10)
        self.assertEqual((reply.tokens_in, reply.tokens_out), (20, 5))
        self.assertEqual((reply.cached_tokens_in, reply.cache_write_tokens_in), (10, 4))

    def test_identified_client_can_reach_a_provider_rejecting_default_python_agent(self):
        self.required_user_agent = "FodexAgent/1.0"
        reply = self.client.complete([], timeout=3, max_tokens=10)
        self.assertEqual(reply.content, "rtl")
        self.assertEqual(len(self.requests), 1)

    def test_invalid_cache_usage_is_protocol_error(self):
        self.body["usage"]["prompt_tokens_details"]["cached_tokens"] = 13
        with self.assertRaisesRegex(ModelError, "cache tokens exceed input"):
            self.client.complete([], timeout=3, max_tokens=10)

    def test_invalid_usage_container_is_protocol_error(self):
        # []、false、0、空字符串都算格式错误，不能被误当成 API 没有返回用量。
        for value in ([], False, 0, "", [1], True, 1, "invalid"):
            with self.subTest(value=value):
                self.body["usage"] = value
                with self.assertRaises(ModelError):
                    self.client.complete([], timeout=3, max_tokens=10)
        self.assertEqual(len(self.requests), 8)

    def test_missing_or_null_usage_keeps_counts_unknown(self):
        for value in (None, {}):
            with self.subTest(value=value):
                self.body["usage"] = value
                reply = self.client.complete([], timeout=3, max_tokens=10)
                self.assertIsNone(reply.tokens_in)
                self.assertIsNone(reply.tokens_out)
        del self.body["usage"]
        reply = self.client.complete([], timeout=3, max_tokens=10)
        self.assertIsNone(reply.tokens_in)
        self.assertIsNone(reply.tokens_out)

    def test_truncated_chunked_response_is_safe_model_error_without_retry(self):
        # 用本地假服务模拟“回复发到一半就断开”，检查是否正确报出模型调用失败。
        # 还要确认错误信息不泄露回复内容，并且没有自动重发请求。
        self.truncated = True
        with self.assertRaises(ModelError) as context:
            self.client.complete([], timeout=3, max_tokens=10)
        self.assertNotIn("test-secret", str(context.exception))
        self.assertEqual(len(self.requests), 1)

    def test_http_failure_has_no_retry_or_body_leak(self):
        self.status, self.body = 401, {"error": "test-secret"}
        with self.assertRaises(ModelError) as context:
            self.client.complete([], timeout=3, max_tokens=10)
        self.assertIn("401", str(context.exception))
        self.assertNotIn("test-secret", str(context.exception))
        self.assertEqual(len(self.requests), 1)

    def test_empty_choices_are_protocol_error(self):
        self.body = {"choices": []}
        with self.assertRaises(ModelError):
            self.client.complete([], timeout=3, max_tokens=10)


if __name__ == "__main__":
    unittest.main()
