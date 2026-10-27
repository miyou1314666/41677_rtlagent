"""Cancellation, trace hygiene and service configuration without live tools."""

import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

from agent.models.base import ModelError
from agent.run.workspace import Workspace
from agent.run.artifacts import RunArtifacts
from agent.run.events import Events
from agent.solver.runtime import Limits, Runtime
from agent.solver.routing import next_stage
from agent.solver.stages import error_guidance, verification_observation
from agent.tools.execution.base import ProcessResult
from agent.tools.vivado.candidate import verify_candidate
from serve.service import ServiceError, SolveRequest
from serve.api import main
from tests.unit.test_runtime import GOOD


ROOT = Path(__file__).resolve().parents[2]


class ToolFailureRepairTests(unittest.TestCase):
    """Run the real verifier and solver with recorded-style process outcomes."""

    def run_solve(self, *, diagnostic, returncode, skills_enabled=True, failed_stage="synthesize",
                  persistent_failure=False, retry_diagnostic=None, limits=None, cleanup_error=None):
        from tests.unit.test_runtime import GOOD, INTERFACE, PROMPT, SequenceModel
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        repaired = GOOD.replace("assign y = a;", "assign y = (a);")
        model = SequenceModel([GOOD, repaired])
        verification_results = []

        def fake_execute(argv, *, cwd, log, timeout):
            stage = log.name.split(".")[0]
            first_verification = (persistent_failure or not verification_results
                                  or (retry_diagnostic is not None and len(verification_results) == 1))
            failed = stage == failed_stage and first_verification
            content = {"preflight": "FODEX_PREFLIGHT_PASS\n",
                       "synthesize": "FODEX_SYNTH_PASS\n"}.get(stage, "")
            if failed:
                content = retry_diagnostic if len(verification_results) == 1 and retry_diagnostic else diagnostic
            log.write_text(content, encoding="utf-8", newline="")
            if stage == "synthesize" and not failed:
                for name in ("synthesized.dcp", "utilization.rpt"):
                    (cwd / name).write_text("fixture artifact", encoding="utf-8")
            return ProcessResult(returncode if failed else 0, False, 0.001, str(log),
                                 cleanup_error if failed else None)

        def verify(source, *, top, timeout):
            result = verify_candidate(source, top=top, timeout=timeout,
                                      use_environment=False, scratch=root / "eda")
            verification_results.append(result)
            return result

        events = Events(root / "trace.jsonl")
        self.addCleanup(events.close)
        tools = {name: name for name in ("vivado", "xvlog", "xelab", "xsim")}
        with patch("agent.tools.vivado.candidate.discover_tools", return_value=tools), \
                patch("agent.tools.vivado.candidate.native.execute", side_effect=fake_execute):
            result = Runtime(model, verify, limits or Limits(), skills_enabled=skills_enabled).solve(
                prompt=PROMPT, interface=INTERFACE, output=Workspace(root), events=events,
                archive=RunArtifacts(root / "runs", "fixture", {"problem": PROMPT}))
        trace = [json.loads(line) for line in (root / "trace.jsonl").read_text(
            encoding="utf-8").splitlines()]
        return result, root, model, verification_results, trace, repaired

    @staticmethod
    def internal_exception_log():
        fixture = ROOT / "tests/fixtures/vivado_feedback/internal_data_exception.json"
        return "\n".join(json.loads(fixture.read_text(encoding="utf-8"))["lines"]) + "\n"

    def test_recorded_internal_exception_retries_same_source_without_model_repair(self):
        for enabled in (True, False):
            with self.subTest(skills_enabled=enabled):
                result, root, model, outcomes, trace, _ = self.run_solve(
                    diagnostic=self.internal_exception_log(), returncode=1, skills_enabled=enabled)
                self.assertEqual([item.status for item in outcomes], ["unavailable", "passed"])
                self.assertEqual(result["stop_reason"], "checks_passed")
                self.assertEqual(len(model.contexts), 1)
                self.assertEqual((root / "solution.v").read_text(), GOOD)
                reports = [item.evidence["report"] for item in outcomes]
                self.assertEqual(reports[0]["inputs"][0]["sha256"], reports[1]["inputs"][0]["sha256"])
                self.assertNotEqual(reports[0]["workdir"], reports[1]["workdir"])
                self.assertIn({"owner": "environment", "kind": "internal_exception"},
                              reports[0]["diagnostic"]["classification"]["issues"])
                observation = verification_observation("attempt_001", "a" * 64, outcomes[0])
                self.assertEqual(error_guidance(observation, {}, {}, {})["status"], "skipped")
                self.assertEqual(Path(reports[0]["stages"][-1]["log"]).read_text(),
                                 self.internal_exception_log())
                self.assertFalse(any(row.get("stage") in (
                    "rtl-error-memory-retrieval", "rtl-candidate-repair") for row in trace))
                self.assertTrue(list((root / "runs").rglob("verification-before-retry/vivado-result.json")))

    def test_internal_exception_retry_is_bounded_and_preserves_failure(self):
        for options, expected_calls in (({"persistent_failure": True}, 2),
                                        ({"limits": Limits(verification_timeout_s=1, reserve_s=5)}, 1),
                                        ({"cleanup_error": "fixture process cleanup failed"}, 1)):
            with self.subTest(options=options):
                result, _, model, outcomes, _, _ = self.run_solve(
                    diagnostic=self.internal_exception_log(), returncode=1, **options)
                self.assertEqual(len(outcomes), expected_calls)
                self.assertEqual(len(model.contexts), 1)
                self.assertTrue(all(item.status == "unavailable" for item in outcomes))
                self.assertEqual(result["stop_reason"], "verification_unavailable")

    def test_internal_exception_does_not_hide_a_source_error(self):
        diagnostic = self.internal_exception_log() + "ERROR: [Synth 8-2715] width mismatch [solution.sv:1]\n"
        result, _, model, outcomes, _, _ = self.run_solve(diagnostic=diagnostic, returncode=1)
        self.assertEqual([item.status for item in outcomes], ["failed", "passed"])
        self.assertEqual(len(model.contexts), 2)
        issues = outcomes[0].evidence["report"]["diagnostic"]["classification"]["issues"]
        self.assertTrue(any(item["owner"] == "candidate" for item in issues))
        self.assertIn({"owner": "environment", "kind": "internal_exception"}, issues)
        self.assertEqual(result["selected_attempt"], 2)

    def test_similar_or_wrong_stage_errors_remain_unknown(self):
        original = self.internal_exception_log()
        cases = [(original.replace("HDDMProto::readMessage failed", "other failure"), "synthesize"),
                 (original.replace("Common 17-49", "Common 17-50"), "synthesize"),
                 (original.replace("Timing 38-244", "Timing 38-245"), "synthesize"),
                 ("ERROR: [Common 17-69] Command failed\n", "synthesize"),
                 (original, "compile")]
        for diagnostic, stage in cases:
            with self.subTest(diagnostic=diagnostic, stage=stage):
                result, _, model, outcomes, _, _ = self.run_solve(
                    diagnostic=diagnostic, returncode=1, failed_stage=stage)
                self.assertEqual(len(outcomes), 1)
                self.assertEqual(outcomes[0].status, "unknown")
                self.assertEqual(result["stop_reason"], "verification_unknown")
                self.assertEqual(len(model.contexts), 1)

    def test_tool_crash_stops_before_model_repair_with_skills_on_or_off(self):
        diagnostic = (
            "INFO: [Common 17-3922] A valid Vivado license has been detected.\n"
            "INFO: [Synth 8-6155] done synthesizing module 'TopModule'\n")
        for skills_enabled in (True, False):
            with self.subTest(skills_enabled=skills_enabled):
                result, root, model, outcomes, trace, _ = self.run_solve(
                    diagnostic=diagnostic, returncode=0xC0000374,
                    skills_enabled=skills_enabled)
                self.assertEqual(len(model.contexts), 1)
                self.assertEqual(len(outcomes), 1)
                self.assertEqual(result["stop_reason"], "verification_unavailable")
                self.assertEqual(result["selected_attempt"], 1)
                self.assertTrue(result["unverified_publication"])
                self.assertEqual((root / "solution.v").read_text(encoding="utf-8"), GOOD)
                self.assertFalse(any(row.get("stage") == "rtl-candidate-repair"
                                     for row in trace if row.get("tool") == "llm"))
                observation = verification_observation("attempt_001", "a" * 64, outcomes[0])
                self.assertFalse(observation["cause"]["actionable"])
                self.assertFalse(observation["cause"]["retryable"])
                self.assertNotEqual(observation["cause"]["owner"], "candidate")
                self.assertEqual(next_stage("vivado_verification", observation,
                                            round_number=1, round_limit=3, remaining_s=10),
                                 "candidate_selection")
                failed_stage = next(row for row in trace if row.get("tool") == "synthesize")
                self.assertEqual(failed_stage["rc"], 0xC0000374)
                stored = json.loads((Path(result["archive"]) / "attempts/attempt_001/verification"
                                     / "vivado-result.json").read_text(encoding="utf-8"))
                self.assertEqual(stored["stages"][-1]["returncode"], 0xC0000374)
                self.assertEqual(stored["status"], "unavailable")

    def test_real_rtl_error_and_critical_warning_still_enter_model_repair(self):
        notice = "INFO: [Common 17-3922] A valid Vivado license has been detected.\n"
        for diagnostic in (
                "ERROR: [Synth 8-2715] width mismatch [solution.sv:17]",
                "CRITICAL WARNING: [Synth 8-9873] overwriting previous definition [solution.sv:70]"):
            for returncode in (1, 2):
                with self.subTest(diagnostic=diagnostic, returncode=returncode):
                    result, root, model, outcomes, trace, repaired = self.run_solve(
                        diagnostic=notice + "ERROR: [Common 17-69] Command failed\n"
                        + diagnostic, returncode=returncode)
                    self.assertEqual(len(model.contexts), 2)
                    self.assertEqual(len(outcomes), 2)
                    observation = verification_observation("attempt_001", "a" * 64, outcomes[0])
                    self.assertEqual(observation["cause"]["owner"], "candidate")
                    self.assertTrue(observation["cause"]["actionable"])
                    self.assertEqual(next_stage("vivado_verification", observation,
                                                round_number=1, round_limit=3, remaining_s=10),
                                     "error_memory_retrieval")
                    self.assertEqual(result["selected_attempt"], 2)
                    self.assertEqual((root / "solution.v").read_text(encoding="utf-8"), repaired)
                    sent = "\n".join(message["content"] for message in model.contexts[1])
                    severity, message = diagnostic.rsplit(" [solution.sv:", 1)[0].split(": ", 1)
                    visible_diagnostic = f"#### {severity.capitalize()} 1: {message}"
                    self.assertIn(visible_diagnostic, sent)
                    self.assertNotIn("[solution.sv:", sent)
                    self.assertIn(diagnostic, outcomes[0].evidence["report"]["diagnostic"]["primary"]["summary"])
                    check = sent.split("## Current check (data)\n", 1)[1].split("## Current source", 1)[0]
                    self.assertTrue(any(line.endswith(visible_diagnostic) for line in check.splitlines()))
                    self.assertTrue(any(row.get("stage") == "rtl-candidate-repair"
                                        for row in trace if row.get("tool") == "llm"))

    def test_directory_failure_never_enters_model_repair(self):
        diagnostic = "ERROR: [Common 17-1257] Failed to create directory '/scratch/job'.\n"
        for enabled in (True, False):
            with self.subTest(skills_enabled=enabled):
                result, root, model, outcomes, _, _ = self.run_solve(
                    diagnostic=diagnostic, returncode=0, skills_enabled=enabled)
                self.assertEqual(len(model.contexts), 1)
                self.assertEqual(len(outcomes), 2)
                self.assertEqual(result["stop_reason"], "checks_passed")
                self.assertEqual(result["selected_attempt"], 1)
                self.assertFalse(result["unverified_publication"])
                self.assertEqual((root / "solution.v").read_text(), GOOD)
                observation = verification_observation("attempt_001", "a" * 64, outcomes[0])
                self.assertEqual(observation["cause"]["owner"], "environment")
                self.assertFalse(observation["cause"]["actionable"])

    def test_persistent_environment_failure_retries_once_then_publishes(self):
        for enabled in (True, False):
            with self.subTest(skills_enabled=enabled):
                result, root, model, outcomes, _, _ = self.run_solve(
                    diagnostic='ERROR: could not create directory: permission denied',
                    returncode=1, skills_enabled=enabled, persistent_failure=True)
                self.assertEqual(len(outcomes), 2)
                self.assertEqual(len(model.contexts), 1)
                self.assertEqual(result['stop_reason'], 'verification_unavailable')
                self.assertTrue(result['unverified_publication'])
                self.assertEqual((root / 'solution.v').read_text(), GOOD)
                self.assertEqual(len(list((root / 'runs').rglob(
                    'verification-before-retry/vivado-result.json'))), 1)

    def test_environment_retry_finding_rtl_error_enters_model_repair(self):
        for enabled in (True, False):
            with self.subTest(skills_enabled=enabled):
                result, root, model, outcomes, _, repaired = self.run_solve(
                    diagnostic='ERROR: could not create directory: permission denied',
                    retry_diagnostic='ERROR: [Synth 8-403] loop limit exceeded [solution.sv:1]',
                    returncode=1, skills_enabled=enabled)
                self.assertEqual(len(outcomes), 3)
                self.assertEqual(len(model.contexts), 2)
                self.assertEqual([item.status for item in outcomes],
                                 ['unavailable', 'failed', 'passed'])
                self.assertEqual(result['selected_attempt'], 2)
                self.assertEqual((root / 'solution.v').read_text(), repaired)

    def test_environment_retry_is_skipped_without_time_allowance(self):
        result, _, model, outcomes, _, _ = self.run_solve(
            diagnostic='ERROR: could not create directory: permission denied',
            returncode=1, limits=Limits(verification_timeout_s=1, reserve_s=5))
        self.assertEqual(len(outcomes), 1)
        self.assertEqual(len(model.contexts), 1)
        self.assertEqual(result['stop_reason'], 'verification_unavailable')

    def test_generic_failure_stops_without_rtl_repair_across_stages(self):
        for enabled in (True, False):
            for stage in ("compile", "elaborate", "synthesize"):
                with self.subTest(skills_enabled=enabled, stage=stage):
                    result, root, model, outcomes, trace, _ = self.run_solve(
                        diagnostic="ERROR: [Common 17-69] Command failed: Vivado Synthesis failed",
                        returncode=1, skills_enabled=enabled, failed_stage=stage)
                    self.assertEqual(len(model.contexts), 1)
                    self.assertEqual(len(outcomes), 1)
                    self.assertEqual(result["selected_attempt"], 1)
                    self.assertTrue(result["unverified_publication"])
                    self.assertEqual(result["verification"], "unknown")
                    self.assertEqual((root / "solution.v").read_text(encoding="utf-8"), GOOD)
                    self.assertFalse(any(row.get("stage") == "rtl-candidate-repair"
                                         for row in trace if row.get("tool") == "llm"))
                    observation = verification_observation("attempt_001", "a" * 64, outcomes[0])
                    self.assertEqual(observation["cause"]["owner"], "tool")
                    self.assertFalse(observation["cause"]["actionable"])
                    self.assertFalse(observation["cause"]["retryable"])
                    self.assertEqual(next_stage("vivado_verification", observation,
                                                round_number=1, round_limit=3, remaining_s=300),
                                     "candidate_selection")
                    self.assertFalse(outcomes[0].evidence["report"]["success"])

    def test_mixed_filesystem_and_rtl_error_enters_existing_repair(self):
        rtl = "ERROR: [Synth 8-403] loop limit (65536) exceeded [solution.sv:1]"
        for enabled in (True, False):
            for environment in (
                    "ERROR: [Common 17-1257] Failed to create directory 'C'.",
                    'ERROR: couldn\'t open "utilization.rpt": permission denied'):
                with self.subTest(skills_enabled=enabled, environment=environment):
                    result, root, model, outcomes, _, repaired = self.run_solve(
                        diagnostic=environment + "\n" + rtl + "\n", returncode=1,
                        skills_enabled=enabled)
                    self.assertEqual(len(model.contexts), 2)
                    self.assertEqual(outcomes[0].status, "failed")
                    report = outcomes[0].evidence["report"]
                    self.assertFalse(report["success"])
                    self.assertEqual(report["diagnostic"]["primary"]["summary"], rtl)
                    self.assertTrue(any(issue["owner"] == "environment" for issue in
                                        report["diagnostic"]["classification"]["issues"]))
                    self.assertIn(environment, outcomes[0].summary)
                    self.assertIn("loop limit", str(model.contexts[1]))
                    self.assertEqual(result["selected_attempt"], 2)
                    self.assertEqual((root / "solution.v").read_text(), repaired)

    def test_tcl_cause_classification_controls_repair_and_preserves_diagnostic(self):
        for enabled in (True, False):
            for cause, repair in (("invalid command name launch_worker", False),
                                  ("[Synth 8-6859] multi-driven net q", True)):
                with self.subTest(skills_enabled=enabled, cause=cause):
                    diagnostic = ("ERROR: [Common 17-69] Command failed\n"
                                  "FODEX_TCL_STAGE=synthesize\nFODEX_TCL_ERRORCODE=NONE\n"
                                  "FODEX_TCL_ERRORINFO_BEGIN\n" + cause + "\n"
                                  '    while executing\n"synth_design -top TopModule"\n'
                                  "FODEX_TCL_ERRORINFO_END\n")
                    result, root, model, outcomes, trace, repaired = self.run_solve(
                        diagnostic=diagnostic, returncode=1, skills_enabled=enabled)
                    observation = verification_observation("attempt_001", "a" * 64, outcomes[0])
                    self.assertEqual(observation["cause"]["owner"], "candidate" if repair else "tool")
                    self.assertEqual(observation["cause"]["actionable"], repair)
                    self.assertEqual(len(model.contexts), 2 if repair else 1)
                    self.assertEqual(len(outcomes), 2 if repair else 1)
                    repair_stage = "rtl-candidate-repair" if enabled else "candidate_repair"
                    self.assertEqual(any(row.get("stage") == repair_stage
                                         for row in trace if row.get("tool") == "llm"), repair)
                    if repair:
                        self.assertEqual(result["selected_attempt"], 2)
                        self.assertEqual((root / "solution.v").read_text(), repaired)
                        sent = "\n".join(message["content"] for message in model.contexts[1])
                        check = sent.split("## Current check (data)\n", 1)[1].split("## Current source", 1)[0]
                        self.assertTrue(any(line.endswith(cause) for line in check.splitlines()))
                    else:
                        self.assertEqual(result["verification"], "unknown")
                        self.assertEqual(result["selected_attempt"], 1)
                        self.assertTrue(result["unverified_publication"])


class TraceSafetyTests(unittest.TestCase):
    def test_nested_credentials_are_redacted_before_encoding(self):
        secret = 'fixture-secret-"-雪-\\-end'
        with tempfile.TemporaryDirectory() as directory, \
                patch.dict(os.environ, {
                    "LLM_API_KEY": secret,
                    "SILICONFLOW_API_KEY": "siliconflow-event-secret",
                    "DASHSCOPE_API_KEY": "legacy-dashscope-event-secret",
                }):
            path = Path(directory) / "trace.jsonl"
            events = Events(path, secrets=("explicit-secret",))
            try:
                events.emit("check", "result", excerpt=secret,
                            evidence={"api_key": "unregistered-secret",
                                      "items": ["explicit-secret", "Bearer unknown-secret",
                                                "siliconflow-event-secret",
                                                "legacy-dashscope-event-secret"],
                                      "message": 'api_key="quoted-secret"'})
            finally:
                events.close()
            raw = path.read_text(encoding="utf-8")
            row = json.loads(raw)
            self.assertEqual(row["excerpt"], "[redacted]")
            self.assertEqual(row["evidence"]["api_key"], "[redacted]")
            self.assertEqual(row["evidence"]["items"],
                             ["[redacted]", "Bearer [redacted]", "[redacted]", "[redacted]"])
            for leaked in ("unregistered-secret", "explicit-secret", "unknown-secret",
                           "quoted-secret", "siliconflow-event-secret",
                           "legacy-dashscope-event-secret"):
                self.assertNotIn(leaked, raw)

    def test_model_failure_trace_is_safe_without_http_response_filter(self):
        model = Mock(name="model")
        model.name = "fixture-model"
        model.complete.side_effect = ModelError("fixture-model-key " + "故障" * 3000)
        with tempfile.TemporaryDirectory() as directory, \
                patch.dict(os.environ, {"AMD_API_KEY": "fixture-model-key"}):
            root = Path(directory)
            events = Events(root / "trace.jsonl")
            try:
                result = Runtime(model, Mock(), Limits()).solve(
                    prompt="Implement module TopModule(input a, output y).", interface="",
                    output=Workspace(root), events=events,
                    archive=RunArtifacts(root / "runs", "fixture", {"problem": "fixture"}))
            finally:
                events.close()
            self.assertEqual(result["stop_reason"], "model_error")
            rows = [json.loads(line) for line in (root / "trace.jsonl").read_text(encoding="utf-8").splitlines()]
            failure = next(row for row in rows if row.get("rc") == 1)
            self.assertNotIn("fixture-model-key", failure["excerpt"])
            self.assertLessEqual(len(failure["excerpt"].encode("utf-8")), 2048)
            self.assertTrue(failure["excerpt"].endswith("..."))
            model.complete.assert_called_once()

    def test_diagnostics_are_bounded_but_usage_and_evidence_are_preserved(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "trace.jsonl"
            events = Events(path)
            try:
                events.emit("verify", "result", reason="雪" * 3000, summary="s" * 3000,
                            tokens_in=42, tokens_out=None, evidence={"log": "/tmp/run/stage.log"})
            finally:
                events.close()
            row = json.loads(path.read_text(encoding="utf-8"))
            for field in ("reason", "summary"):
                self.assertLessEqual(len(row[field].encode()), 2048)
            self.assertEqual(row["tokens_in"], 42)
            self.assertIsNone(row["tokens_out"])
            self.assertEqual(row["evidence"]["log"], "/tmp/run/stage.log")


@unittest.skipUnless(os.name == "posix", "Service entry requires Linux/WSL")
class DeadlineConfigurationTests(unittest.TestCase):
    def test_environment_and_cli_limits_reach_request_validation(self):
        for extra, environment, expected in [
                ([], {}, 900),
                ([], {"AGENT_DEADLINE_S": "600"}, 600),
                ([], {"FODEX_MAX_DEADLINE_S": "600"}, 600),
                (["--max-deadline-s", "900"], {"FODEX_MAX_DEADLINE_S": "600"}, 900),
                (["--max-deadline-s", "3600"], {}, 3600)]:
            with self.subTest(expected=expected), tempfile.TemporaryDirectory() as directory:
                server = Mock(server_port=12345)
                server.serve_forever.side_effect = KeyboardInterrupt
                env = {"MODEL_NAME": "fixture-model", "FPGACHINA_TOKEN": "fixture-token",
                       "LLM_BASE_URL": "http://127.0.0.1:1/v1", **environment}
                with patch.dict(os.environ, env, clear=True), \
                        patch("serve.api.create_server", return_value=server) as create:
                    main(["--work-root", directory, *extra])
                config = create.call_args.args[0]
                self.assertEqual(config.max_deadline_s, expected)
                request = {"task_id": "t", "nonce": "n", "prompt": "p", "deadline_s": 400}
                self.assertEqual(SolveRequest.parse(request, max_deadline_s=config.max_deadline_s).deadline_s, 400)
                with self.assertRaises(ServiceError):
                    SolveRequest.parse({**request, "deadline_s": expected + 1},
                                       max_deadline_s=config.max_deadline_s)

    def test_invalid_limit_fails_before_listening(self):
        for limit in ("nan", "inf", "0", "3601", "not-a-number"):
            with self.subTest(limit=limit), \
                    patch.dict(os.environ, {"MODEL_NAME": "fixture", "FPGACHINA_TOKEN": "fixture"}), \
                    patch("serve.api.create_server") as create, \
                    patch("sys.stderr"), self.assertRaises(SystemExit) as caught:
                main(["--max-deadline-s", limit])
            self.assertEqual(caught.exception.code, 2)
            create.assert_not_called()


@unittest.skipUnless(sys.platform == "linux", "Linux process-group and /proc check")
class CancellationTests(unittest.TestCase):
    def test_sigterm_cleans_tool_and_term_immune_descendant(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            helper = root / "helper.py"
            helper.write_text(
                "import json, os, signal, subprocess, sys, time\n"
                "from pathlib import Path\n"
                "signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
                "child = subprocess.Popen([sys.executable, '-c', "
                "'import signal,time; signal.signal(signal.SIGTERM,signal.SIG_IGN); time.sleep(60)'])\n"
                "Path('pids.json').write_text(json.dumps([os.getpid(), child.pid]))\n"
                "time.sleep(60)\n")
            worker = (
                "import signal,sys\nfrom pathlib import Path\n"
                "from agent.main import _cancel, Cancelled\n"
                "from agent.tools.vivado.flow import run_stage\n"
                "signal.signal(signal.SIGTERM, _cancel)\n"
                "try:\n"
                f" run_stage('probe',sys.executable,[{str(helper)!r}],Path({directory!r}),60)\n"
                "except Cancelled:\n print('cancelled', flush=True)\n")
            env = dict(os.environ)
            env.pop("FODEX_MANAGED_PROCESS_GROUP", None)
            process = subprocess.Popen([sys.executable, "-B", "-c", worker], cwd=ROOT,
                                       env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            pids = []
            try:
                limit = time.monotonic() + 8
                while not (root / "pids.json").exists() and process.poll() is None and time.monotonic() < limit:
                    time.sleep(0.02)
                self.assertTrue((root / "pids.json").exists(), "Tool did not start")
                pids = json.loads((root / "pids.json").read_text())
                process.terminate()
                stdout, stderr = process.communicate(timeout=5)
                self.assertEqual(process.returncode, 0, stderr)
                self.assertIn("cancelled", stdout)
                limit = time.monotonic() + 2
                while time.monotonic() < limit:
                    active = []
                    for pid in pids:
                        try:
                            state = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0]
                        except FileNotFoundError:
                            continue
                        if state not in ("Z", "X"):
                            active.append(pid)
                    if not active:
                        break
                    time.sleep(0.02)
                self.assertFalse(active, f"Surviving processes: {active}")
            finally:
                if process.poll() is None:
                    process.kill()
                process.communicate(timeout=5)
                if pids:
                    try:
                        os.killpg(pids[0], signal.SIGKILL)
                    except ProcessLookupError:
                        pass
