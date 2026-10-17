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

    def test_symbolic_nonansi_and_partial_prompt_are_unknown(self):
        for code, prompt in [
            ("module TopModule(input [W-1:0] a); endmodule", " - input a"),
            ("module TopModule(a); input a; endmodule", " - input a"),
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

    def run_flow(self, *, bad_stage=None, diagnostic="", bad_returncode=0, missing_artifact=False,
                 code="module TopModule(input a, output y); assign y=a; endmodule",
                 allow_latches=None):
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
                for filename in ("synthesized.dcp", "utilization.rpt", "timing_summary.rpt"):
                    (cwd / filename).write_text("fake contract evidence")
            log.write_text(text)
            return ProcessResult(bad_returncode if name == bad_stage else 0,
                                 False, 0.001, str(log))

        tools = {name: name for name in ("vivado", "xvlog", "xelab", "xsim")}
        with patch.dict(os.environ, {"EDA_TMP": str(root)}), \
                patch("agent.tools.vivado.candidate.discover_tools", return_value=tools), \
                patch("agent.tools.vivado.candidate.native.execute", side_effect=fake_execute):
            policy = {} if allow_latches is None else {"allow_latches": allow_latches}
            result = verify_candidate(source, top="TopModule", timeout=10, **policy)
        return result, calls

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

    def test_success_has_no_simulation_or_official_grade(self):
        result, calls = self.run_flow()
        self.assertEqual(result.status, "passed")
        self.assertEqual([item[0] for item in calls], ["preflight", "compile", "elaborate", "synthesize"])
        self.assertIn("-timescale", calls[2][1])
        self.assertGreaterEqual(calls[0][2], calls[-1][2])
        self.assertEqual(result.evidence["report"]["simulation"], "not_run")
        self.assertIsNone(result.evidence["report"]["official_level"])
        self.assertEqual(result.evidence["report"]["vivado_version"], "2026.1")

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
        result, _ = self.run_flow(bad_stage="synthesize", diagnostic="License checkout failed")
        self.assertEqual(result.status, "unavailable")
        self.assertFalse(result.retryable)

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
