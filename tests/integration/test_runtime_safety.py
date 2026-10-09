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
from serve.service import ServiceError, SolveRequest
from serve.api import main


ROOT = Path(__file__).resolve().parents[2]


class TraceSafetyTests(unittest.TestCase):
    def test_nested_credentials_are_redacted_before_encoding(self):
        secret = 'fixture-secret-"-雪-\\-end'
        with tempfile.TemporaryDirectory() as directory, \
                patch.dict(os.environ, {
                    "LLM_API_KEY": secret,
                    "DASHSCOPE_API_KEY": "dashscope-event-secret",
                }):
            path = Path(directory) / "trace.jsonl"
            events = Events(path, secrets=("explicit-secret",))
            try:
                events.emit("check", "result", excerpt=secret,
                            evidence={"api_key": "unregistered-secret",
                                      "items": ["explicit-secret", "Bearer unknown-secret",
                                                "dashscope-event-secret"],
                                      "message": 'api_key="quoted-secret"'})
            finally:
                events.close()
            raw = path.read_text(encoding="utf-8")
            row = json.loads(raw)
            self.assertEqual(row["excerpt"], "[redacted]")
            self.assertEqual(row["evidence"]["api_key"], "[redacted]")
            self.assertEqual(row["evidence"]["items"],
                             ["[redacted]", "Bearer [redacted]", "[redacted]"])
            for leaked in ("unregistered-secret", "explicit-secret", "unknown-secret",
                           "quoted-secret", "dashscope-event-secret"):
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
                result = Runtime(model, Mock(), Limits(), selftest_mode="off").solve(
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
