"""Loopback service and managed-job contract tests; no API or GPU is required."""

import hashlib
import http.client
import json
import os
from pathlib import Path
import shlex
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock, patch

from agent.models.chat import ChatClient
from serve.health import Readiness
from serve import job
from serve.job import JobResult, JobRunner, run_job
from serve.service import ServiceConfig, ServiceError, SolveRequest, SolveService
from serve.api import create_server


TOKEN = "service-test-token-do-not-log"
MODEL = "test-model"
PROMPT = "Implement module TopModule."
INTERFACE = "module TopModule(input a, output y);"
TRACE = '{"tool":"llm","model":"test-model"}\n'
SOLUTION = "module TopModule; endmodule\n"
ESCAPED_SECRET = 'key-"\\\n\u6d4b\u8bd5'


def request_body(*, task_id="task-1", nonce="nonce-1", mode: object = "agent", prompt=PROMPT,
                 interface="", deadline_s: object = 15):
    return {"task_id": task_id, "nonce": nonce, "mode": mode, "prompt": prompt,
            "interface": interface, "deadline_s": deadline_s}


class FakeResponse:
    def __init__(self, value):
        self.raw = json.dumps(value).encode()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self, _limit):
        return self.raw


class FakeOpener:
    def __init__(self, value):
        self.value = value
        self.requests = []

    def open(self, request, timeout):
        self.requests.append((request, timeout))
        return FakeResponse(self.value)


class SolveRequestTests(unittest.TestCase):
    def test_parses_defaults_and_preserves_required_fields(self):
        request = SolveRequest.parse({"task_id": "t", "nonce": "n", "prompt": "p"})
        self.assertEqual((request.task_id, request.nonce, request.mode), ("t", "n", "agent"))
        self.assertEqual((request.interface, request.deadline_s), ("", 900.0))
        self.assertEqual(SolveRequest.parse(request_body(deadline_s=900)).deadline_s, 900)

    def test_rejects_invalid_mode_deadline_and_required_text(self):
        invalid = [
            {**request_body(), "mode": "other"},
            {**request_body(), "deadline_s": True},
            {**request_body(), "deadline_s": float("nan")},
            {**request_body(), "deadline_s": 1},
            {**request_body(), "deadline_s": 901},
            {**request_body(), "task_id": "  "},
            {**request_body(), "nonce": ""},
            {**request_body(), "prompt": ""},
            {**request_body(), "prompt": "p" * 100_001},
            {**request_body(), "interface": "i" * 10_001},
        ]
        for value in invalid:
            with self.subTest(value={key: str(item)[:24] for key, item in value.items()}), \
                    self.assertRaises(ServiceError):
                SolveRequest.parse(value)


class ServiceHTTPTests(unittest.TestCase):
    def recovered_runner(self, result, *, valid_hash=True, record_present=True,
                         own_archive=True, cancelled=True):
        def run(**kwargs):
            output = kwargs["out_dir"]
            output.joinpath("solution.v").write_bytes(SOLUTION.encode())
            output.joinpath("trace.jsonl").write_text(TRACE, encoding="utf-8")
            archive = output / "runs" / "recovered"
            (archive / "final").mkdir(parents=True)
            digest = "sha256:" + hashlib.sha256(SOLUTION.encode()).hexdigest()
            record = {"schema_version": 1, "status": "published",
                      "selected_attempt_id": "attempt_001", "selected_candidate_hash": digest,
                      "selection": {"eligible": True, "verification_status": "unverified",
                                    "required_plan_complete": False, "unverified_publication": True},
                      "publication": {"output_ref": "solution.v",
                                      "output_hash": digest if valid_hash else "sha256:" + "0" * 64}}
            if record_present:
                (archive / "final/selection-record.json").write_text(json.dumps(record), encoding="utf-8")
            output.joinpath("solve-result.json").write_text(json.dumps({
                "stop_reason": "cancelled" if cancelled else "checks_passed",
                "archive": str(archive if own_archive else self.root / "other-run")}), encoding="utf-8")
            return result
        return run

    def test_soft_worker_timeout_keeps_completed_agent_publication(self):
        self.service.runner = self.recovered_runner(JobResult(0, True, 0.01))
        status, result = self.http("POST", "/v1/solve", payload=request_body(nonce="recovered"))
        self.assertEqual(status, 200)
        self.assertEqual(result["solution"], SOLUTION)

    def test_timeout_racing_with_normal_exit_keeps_completed_publication(self):
        self.service.runner = self.recovered_runner(JobResult(0, True, 0.01), cancelled=False)
        status, result = self.http("POST", "/v1/solve", payload=request_body(nonce="timeout-race"))
        self.assertEqual(status, 200)
        self.assertEqual(result["solution"], SOLUTION)

    def test_actual_entry_recovery_reaches_service_response_after_soft_timeout(self):
        from agent.main import Cancelled, main
        from agent.solver.runtime import Limits, Runtime
        from tests.unit.test_runtime import GOOD, INTERFACE, PROMPT, SequenceModel
        model = SequenceModel([GOOD])
        tool_calls = []

        def cancelled_tool(source, **kwargs):
            tool_calls.append(source.read_text(encoding="utf-8"))
            raise Cancelled()

        def run(**kwargs):
            limits = Limits(deadline_s=15)
            runtime = Runtime(model, cancelled_tool, limits,
                              skills_enabled=False, allow_unverified=True)
            with patch("agent.main.bootstrap.build_runtime", return_value=runtime), \
                    patch("agent.main.config.limits_from_env", return_value=limits), \
                    patch("agent.main.signal.signal"), \
                    patch("agent.main.signal.setitimer", create=True), \
                    patch("agent.main.signal.SIGALRM", 14, create=True), \
                    patch("agent.main.signal.ITIMER_REAL", 0, create=True):
                code = main(["--input", str(kwargs["task_dir"]), "--output", str(kwargs["out_dir"]),
                             "--experience-review-root", str(self.root / "review")])
            return JobResult(code, True, 0.01)

        self.service.runner = run
        status, result = self.http("POST", "/v1/solve", payload=request_body(
            nonce="actual-recovery", prompt=PROMPT, interface=INTERFACE))
        self.assertEqual(status, 200)
        self.assertEqual(result["solution"], GOOD)
        self.assertEqual(len(model.contexts), 1)
        self.assertEqual(tool_calls, [GOOD])
        events = [json.loads(line) for line in result["trace"].splitlines()]
        self.assertTrue(any(event.get("event") == "cancelled" and event.get("publication_preserved") is True
                            for event in events))

    def test_timeout_publication_requires_clean_exit_and_current_run_proof(self):
        cases = [
            (JobResult(1, True, 0.01), {}),
            (JobResult(0, True, 0.01, "worker still running"), {}),
            (JobResult(0, True, 0.01), {"valid_hash": False}),
            (JobResult(0, True, 0.01), {"record_present": False}),
            (JobResult(0, True, 0.01), {"own_archive": False}),
        ]
        for index, (job_result, kwargs) in enumerate(cases):
            with self.subTest(index=index):
                self.service.runner = self.recovered_runner(job_result, **kwargs)
                status, result = self.http("POST", "/v1/solve", payload=request_body(nonce=f"invalid-{index}"))
                self.assertEqual(status, 200)
                self.assertEqual(result["solution"], "")

    def test_baseline_timeout_keeps_existing_empty_output_policy(self):
        self.service.runner = self.recovered_runner(JobResult(0, True, 0.01))
        status, result = self.http("POST", "/v1/solve", payload=request_body(mode="baseline", nonce="baseline-timeout"))
        self.assertEqual(status, 200)
        self.assertEqual(result["solution"], "")

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.calls = []

        def runner(**kwargs):
            self.calls.append(kwargs)
            out_dir = kwargs["out_dir"]
            out_dir.joinpath("solution.v").write_text(SOLUTION, encoding="utf-8", newline="\n")
            out_dir.joinpath("trace.jsonl").write_text(TRACE, encoding="utf-8", newline="\n")
            return JobResult(0, False, 0.01)

        self.config = ServiceConfig(
            work_root=self.root / "work", model=MODEL, token=TOKEN,
            environment={"LLM_API_KEY": "model-key-test", "FPGACHINA_TOKEN": "worker-token-test",
                         "AMD_API_KEY": ESCAPED_SECRET,
                         "SILICONFLOW_API_KEY": "siliconflow-credential-test",
                         "DASHSCOPE_API_KEY": "legacy-dashscope-credential-test",
                         "LLM_BASE_URL": "http://127.0.0.1:8000/v1"},
            max_deadline_s=60)
        self.service = SolveService(self.config, runner=runner,
                                    health_provider=lambda: {"ready": True, "model": MODEL,
                                                             "track": "rtl", "vram_gb": 12.5})
        self.server = create_server(self.config, self.service, port=0)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.stop_server)
        self.base_url = f"http://127.0.0.1:{self.server.server_port}"

    def stop_server(self):
        self.service.shutdown()
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=3)

    def http(self, method, path, *, payload=None, token: str | None = TOKEN,
             content_type: str | None = "application/json",
             raw=None, headers=None, wait=True):
        """Optionally follow the official 202 response through authenticated GET polling."""
        connection = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)
        self.addCleanup(connection.close)
        body = raw if raw is not None else (json.dumps(payload).encode() if payload is not None else None)
        request_headers = dict(headers or {})
        if token is not None:
            request_headers["Authorization"] = "Bearer " + token
        if content_type is not None:
            request_headers["Content-Type"] = content_type
        connection.request(method, path, body=body, headers=request_headers)
        response = connection.getresponse()
        content = response.read()
        decoded = json.loads(content)
        if response.status == 202 and wait:
            until = time.monotonic() + 10
            while time.monotonic() < until:
                status, result = self.http("GET", "/v1/jobs/" + decoded["job_id"], token=token)
                self.assertEqual(status, 200)
                if result["status"] == "done":
                    return status, result
                time.sleep(0.01)
            self.fail("Job did not become done")
        return response.status, decoded

    def test_health_requires_auth_and_reports_rtl_model_and_measured_vram(self):
        self.assertEqual(self.http("GET", "/v1/health", token=None)[0], 401)
        self.assertEqual(self.http("GET", "/v1/health", token="wrong")[0], 401)
        status, body = self.http("GET", "/v1/health")
        self.assertEqual(status, 200)
        self.assertEqual(body, {"ready": True, "track": "rtl", "model": MODEL, "vram_gb": 12.5})
        self.assertNotIn(TOKEN, json.dumps(body))

    def test_health_is_not_ready_when_provider_fields_do_not_match(self):
        self.service.health_provider = lambda: {"ready": True, "model": "other",
                                                 "track": "hls", "vram_gb": 12.5}
        status, body = self.http("GET", "/v1/health")
        self.assertEqual(status, 200)
        self.assertFalse(body["ready"])
        self.assertEqual(body["track"], "rtl")
        self.assertIsNone(body["vram_gb"])

    def test_solve_auth_validates_json_and_routes_unknown_paths(self):
        self.assertEqual(self.http("POST", "/v1/solve", token=None,
                                   payload=request_body())[0], 401)
        self.assertEqual(self.http("POST", "/v1/solve", token="bad",
                                   payload=request_body())[0], 401)
        self.assertEqual(self.http("POST", "/v1/solve", payload=request_body(),
                                   content_type="text/plain")[0], 415)
        status, body = self.http("POST", "/v1/solve", raw=b"not-json")
        self.assertEqual(status, 400)
        self.assertIn("error", body)
        self.assertEqual(self.http("GET", "/unknown")[0], 404)
        self.assertEqual(self.http("POST", "/unknown", payload={})[0], 404)
        self.assertEqual(self.calls, [])

    def test_solve_returns_solution_and_preserves_unmodified_safe_baseline_trace(self):
        status, result = self.http("POST", "/v1/solve", payload=request_body(mode="baseline"))
        self.assertEqual(status, 200)
        self.assertEqual(result["task_id"], "task-1")
        self.assertEqual(result["solution"], SOLUTION)
        self.assertEqual(result["trace"], TRACE)
        self.assertGreaterEqual(result["elapsed_s"], 0)
        call = self.calls[0]
        self.assertEqual(call["mode"], "baseline")
        self.assertEqual(call["task_dir"].joinpath("prompt.txt").read_text(), PROMPT)
        self.assertFalse(call["task_dir"].joinpath("interface.txt").exists())
        self.assertEqual(call["environment"]["MODEL_NAME"], MODEL)
        self.assertEqual(call["environment"]["LLM_MODEL"], MODEL)
        self.assertNotIn("FPGACHINA_TOKEN", call["environment"])

    def test_trace_redacts_credentials_and_private_paths(self):
        escaped_secret = ESCAPED_SECRET

        def sensitive_runner(**kwargs):
            out = kwargs["out_dir"]
            trace = json.dumps({
                "path": str(kwargs["task_dir"].parent),
                "repo": str(Path(__file__).resolve().parents[2]),
                "token": TOKEN, "api": "model-key-test",
                "nested": {"credential": escaped_secret,
                           "siliconflow": "siliconflow-credential-test",
                           "legacy": "legacy-dashscope-credential-test"},
            }) + "\n"
            out.joinpath("solution.v").write_text(SOLUTION, encoding="utf-8", newline="\n")
            out.joinpath("trace.jsonl").write_text(trace, encoding="utf-8")
            return JobResult(0, False, 0.01)

        self.service.runner = sensitive_runner
        status, result = self.http("POST", "/v1/solve", payload=request_body())
        self.assertEqual(status, 200)
        self.assertNotIn(TOKEN, result["trace"])
        self.assertNotIn("model-key-test", result["trace"])
        self.assertNotIn("siliconflow-credential-test", result["trace"])
        self.assertNotIn("legacy-dashscope-credential-test", result["trace"])
        self.assertNotIn(str(self.config.work_root), result["trace"])
        self.assertNotIn(str(Path(__file__).resolve().parents[2]), result["trace"])
        self.assertIn("[run]", result["trace"])
        self.assertIn("[repository]", result["trace"])
        self.assertEqual(json.loads(result["trace"])["nested"]["credential"], "[redacted]")
        self.assertEqual(json.loads(result["trace"])["nested"]["siliconflow"], "[redacted]")
        self.assertEqual(json.loads(result["trace"])["nested"]["legacy"], "[redacted]")

    def test_each_request_has_separate_workspace_and_reused_nonce_returns_same_job(self):
        first_status, first = self.http("POST", "/v1/solve", payload=request_body(nonce="unique"))
        second_status, second = self.http("POST", "/v1/solve",
                                          payload=request_body(task_id="task-2", nonce="unique"))
        self.assertEqual((first_status, second_status), (200, 200))
        self.assertEqual(first, second)
        self.assertEqual(first["solution"], SOLUTION)
        self.assertEqual(len(self.calls), 1)
        first_root = self.calls[0]["task_dir"].parent
        self.assertTrue(first_root.is_relative_to(self.config.work_root))
        self.assertEqual(len(first_root.name), 32)

        third_status, third = self.http("POST", "/v1/solve",
                                        payload=request_body(task_id="task-3", nonce="new"))
        self.assertEqual(third_status, 200)
        second_root = self.calls[1]["task_dir"].parent
        self.assertNotEqual(first_root, second_root)
        self.assertEqual(third["solution"], SOLUTION)

    def test_service_queues_next_job_and_only_one_request_enters_runner(self):
        started, release = threading.Event(), threading.Event()

        def blocking_runner(**kwargs):
            started.set()
            release.wait(5)
            kwargs["out_dir"].joinpath("solution.v").write_text(SOLUTION)
            kwargs["out_dir"].joinpath("trace.jsonl").write_text(TRACE)
            return JobResult(0, False, 0.01)

        self.service.runner = blocking_runner
        first_result = []

        def first_request():
            first_result.append(self.http("POST", "/v1/solve", payload=request_body(nonce="busy-1")))

        thread = threading.Thread(target=first_request)
        thread.start()
        try:
            self.assertTrue(started.wait(3))
            busy_status, busy_body = self.http("POST", "/v1/solve",
                                             payload=request_body(nonce="busy-2"), wait=False)
            self.assertEqual(busy_status, 202)
            self.assertEqual(busy_body["status"], "queued")
        finally:
            release.set()
        thread.join(timeout=5)
        self.assertEqual(first_result[0][0], 200)

    def test_oversized_body_is_rejected_before_runner(self):
        config = ServiceConfig(self.root / "small-work", MODEL, TOKEN, {}, max_body_bytes=1024)
        service = SolveService(config, runner=lambda **kwargs: self.fail("runner must not run"))
        server = create_server(config, service, port=0)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            connection = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=5)
            body = json.dumps({**request_body(nonce="large"), "prompt": "x" * 2000}).encode()
            connection.request("POST", "/v1/solve", body=body,
                               headers={"Authorization": "Bearer " + TOKEN,
                                        "Content-Type": "application/json"})
            response = connection.getresponse()
            self.assertEqual(response.status, 413)
            self.assertEqual(json.loads(response.read())["error"], "request_too_large")
        finally:
            service.shutdown()
            server.shutdown()
            server.server_close()
            thread.join(timeout=3)

    def test_shutdown_refuses_new_work(self):
        self.service.shutdown()
        with self.assertRaises(ServiceError) as error:
            self.service.solve(SolveRequest.parse(request_body()))
        self.assertEqual(error.exception.status, 503)
        status, body = self.http("POST", "/v1/solve", payload=request_body())
        self.assertEqual(status, 503)
        self.assertEqual(body["error"], "service_stopping")


class ReadinessTests(unittest.TestCase):
    def test_missing_and_stale_gpu_telemetry_are_not_ready(self):
        client = ChatClient("http://127.0.0.1:8000/v1", MODEL)
        opener = FakeOpener({"data": [{"id": MODEL}]})
        with patch("serve.health.urllib.request.build_opener", return_value=opener):
            with patch("serve.health.measure_vram_gb", side_effect=ValueError("no assigned GPU")):
                missing = Readiness(client, None)()
            self.assertFalse(missing["ready"])
            self.assertIsNone(missing["vram_gb"])
            self.assertEqual(opener.requests[0][0].full_url, "http://127.0.0.1:8000/v1/models")
            self.assertIsNone(opener.requests[0][0].get_header("Authorization"))
            with tempfile.TemporaryDirectory() as folder:
                telemetry = Path(folder) / "gpu.json"
                telemetry.write_text(json.dumps({"model": MODEL, "vram_gb": 12.5,
                                                 "ts": time.time() - 60}))
                stale = Readiness(client, telemetry)()
                self.assertFalse(stale["ready"])
                self.assertIsNone(stale["vram_gb"])

    def test_fresh_gpu_sample_and_served_model_are_both_required(self):
        client = ChatClient("http://127.0.0.1:8000/v1", MODEL)
        with tempfile.TemporaryDirectory() as folder:
            telemetry = Path(folder) / "gpu.json"
            telemetry.write_text(json.dumps({"model": MODEL, "vram_gb": 12.5, "ts": time.time()}))
            opener = FakeOpener({"data": [{"id": MODEL}]})
            with patch("serve.health.urllib.request.build_opener",
                       return_value=opener):
                result = Readiness(client, telemetry)()
            self.assertTrue(result["ready"])
            self.assertEqual(result["vram_gb"], 12.5)
            with patch("serve.health.urllib.request.build_opener",
                       return_value=FakeOpener({"data": [{"id": "wrong-model"}]})):
                self.assertFalse(Readiness(client, telemetry)()["ready"])

    def test_remote_or_authenticated_model_endpoint_is_never_ready(self):
        remote = ChatClient("https://provider.example/v1", MODEL)
        authenticated = ChatClient("http://127.0.0.1:8000/v1", MODEL, "api-key")
        with patch("serve.health.urllib.request.build_opener") as opener:
            self.assertFalse(Readiness(remote, None)()["ready"])
            self.assertFalse(Readiness(authenticated, None)()["ready"])
            opener.assert_not_called()


class JobTests(unittest.TestCase):
    def test_job_runner_routes_modes_through_one_shared_model_configuration(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            task, agent_out, baseline_out = root / "task", root / "agent-out", root / "baseline-out"
            task.mkdir()
            agent_out.mkdir()
            baseline_out.mkdir()
            runner = JobRunner(Path(__file__).resolve().parents[2])
            with patch("serve.job.run_job", return_value=JobResult(0, False, 0.01)) as run, \
                    patch("serve.job.time.monotonic", return_value=100.0):
                common = {"task_dir": task, "deadline_s": 20,
                          "environment": {"MODEL_NAME": MODEL, "LLM_API_KEY": "test-key"}}
                runner(mode="agent", out_dir=agent_out, **common)
                runner(mode="baseline", out_dir=baseline_out, **common)
            calls = [item.args[0] for item in run.call_args_list]
            self.assertEqual(Path(calls[0][1]).name, "run.sh")
            self.assertEqual(Path(calls[1][1]).name, "run_baseline.sh")
            self.assertEqual(calls[0][0], "/bin/bash")
            environments = [item.kwargs["environment"] for item in run.call_args_list]
            self.assertEqual(environments[0]["MODEL_NAME"], environments[1]["MODEL_NAME"])
            self.assertEqual(environments[0]["LLM_API_KEY"], environments[1]["LLM_API_KEY"])
            self.assertEqual(environments[0]["AGENT_DEADLINE_S"], "20.0")
            self.assertEqual(environments[0]["AGENT_RESERVE_S"], "5.0")
            agent_call, baseline_call = run.call_args_list
            self.assertEqual((agent_call.kwargs["timeout"], agent_call.kwargs["grace_s"],
                              agent_call.kwargs["hard_timeout"]), (15.0, 5.0, 20.0))
            self.assertEqual((baseline_call.kwargs["timeout"], baseline_call.kwargs["grace_s"]),
                             (18.5, 0.5))
            self.assertNotIn("hard_timeout", baseline_call.kwargs)
            self.assertIn("EDA_TMP", environments[0])
            self.assertNotIn("EDA_TMP", environments[1])
            self.assertEqual(len(list(root.glob("eda-*"))), 0)
            self.assertEqual(json.loads((root / "job-result.json").read_text()), {
                "returncode": 0, "timed_out": False, "elapsed_s": 0.01,
                "cleanup_error": None,
            })

    def test_agent_preparation_consumes_the_shared_deadline(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            runner = JobRunner(Path(__file__).resolve().parents[2])
            with patch("serve.job.time.monotonic", side_effect=[100.0, 102.0]), \
                    patch("serve.job.run_job", return_value=JobResult(0, False, 0.01)) as run:
                runner(mode="agent", task_dir=root / "task", out_dir=root / "out",
                       deadline_s=360, environment={})
            options = run.call_args.kwargs
            self.assertEqual(float(options["environment"]["AGENT_DEADLINE_S"]), 358.0)
            self.assertEqual(float(options["environment"]["AGENT_RESERVE_S"]), 5.0)
            self.assertEqual((options["timeout"], options["hard_timeout"], options["grace_s"]),
                             (353.0, 358.0, 5.0))

    def test_expired_agent_preparation_does_not_start_a_worker(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            runner = JobRunner(Path(__file__).resolve().parents[2])
            with patch("serve.job.time.monotonic", side_effect=[100.0, 120.0, 120.0]), \
                    patch("serve.job.run_job") as run:
                result = runner(mode="agent", task_dir=root / "task", out_dir=root / "out",
                                deadline_s=20, environment={})
            run.assert_not_called()
            self.assertTrue(result.timed_out)
            self.assertEqual(result.elapsed_s, 20.0)

    @unittest.skipUnless(os.name == "posix", "POSIX process-group signal contract")
    def test_worker_recovery_and_cleanup_share_the_hard_deadline(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            clock = {"now": 100.0}
            process = Mock(returncode=-9, args=["worker"])
            process.poll.return_value = None

            def start(*args, **kwargs):
                clock["now"] = 102.0
                return process

            def wait(*, timeout):
                clock["now"] += timeout
                raise subprocess.TimeoutExpired(process.args, timeout)

            def cleanup(worker, *, deadline):
                self.assertIs(worker, process)
                self.assertEqual(deadline, 108.0)
                self.assertEqual(clock["now"], 107.0)
                clock["now"] = deadline
                return None

            process.wait.side_effect = wait
            with patch("serve.job.time.monotonic", side_effect=lambda: clock["now"]), \
                    patch("serve.job.subprocess.Popen", side_effect=start), \
                    patch("serve.job._kill_group", side_effect=cleanup), \
                    patch("serve.job.os.killpg") as terminate:
                result = run_job(["worker"], cwd=root, log=root / "worker.log", environment={},
                                 timeout=2, grace_s=6, hard_timeout=8)
            terminate.assert_called_once_with(process.pid, signal.SIGTERM)
            process.wait.assert_called_once_with(timeout=5.0)
            self.assertTrue(result.timed_out)
            self.assertEqual(result.elapsed_s, 8.0)

    def test_cleanup_fallback_does_not_get_a_new_wait_budget(self):
        clock = {"now": 100.0}
        process = Mock(returncode=None, pid=42, args=["worker"])
        process.poll.return_value = None

        def taskkill(*args, timeout, **kwargs):
            self.assertEqual(timeout, 3.0)
            clock["now"] += 2.0
            return Mock(returncode=0)

        def wait(*, timeout):
            self.assertEqual(timeout, 2.0)
            clock["now"] += timeout
            raise subprocess.TimeoutExpired(process.args, timeout)

        process.wait.side_effect = wait
        with patch("serve.job.time.monotonic", side_effect=lambda: clock["now"]), \
                patch("serve.job.os.name", "nt"), \
                patch("serve.job.subprocess.run", side_effect=taskkill):
            error = job._kill_group(process, deadline=104.0)
        self.assertEqual(error, "Process-group cleanup could not be confirmed")
        process.kill.assert_called_once()
        process.wait.assert_called_once_with(timeout=2.0)
        self.assertEqual(clock["now"], 104.0)

    @unittest.skipUnless(os.name == "posix", "POSIX process-group signal contract")
    def test_early_cancellation_uses_only_the_recovery_window(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            clock = {"now": 100.0}
            cancelled = threading.Event()
            cancelled.set()
            process = Mock(returncode=-9, args=["worker"])
            process.poll.return_value = None

            def wait(*, timeout):
                clock["now"] += timeout
                raise subprocess.TimeoutExpired(process.args, timeout)

            def cleanup(worker, *, deadline):
                self.assertEqual(deadline, 105.0)
                self.assertEqual(clock["now"], 104.0)
                clock["now"] = deadline
                return None

            process.wait.side_effect = wait
            with patch("serve.job.time.monotonic", side_effect=lambda: clock["now"]), \
                    patch("serve.job.subprocess.Popen", return_value=process), \
                    patch("serve.job._kill_group", side_effect=cleanup), \
                    patch("serve.job.os.killpg"):
                result = run_job(["worker"], cwd=root, log=root / "worker.log", environment={},
                                 timeout=15, grace_s=5, hard_timeout=20, cancelled=cancelled)
            process.wait.assert_called_once_with(timeout=4.0)
            self.assertTrue(result.timed_out)
            self.assertEqual(result.elapsed_s, 5.0)

    def test_baseline_script_hash_matches_official_contract(self):
        repository = Path(__file__).resolve().parents[2]
        data = (repository / "baseline.py").read_bytes()
        canonical = data.replace(b"\r\n", b"\n")
        self.assertNotIn(b"\r", canonical)
        digest = hashlib.sha256(canonical).hexdigest()
        # Official rtlagent2026 f7a8bd4, example/baseline.py (2026-10-17).
        self.assertEqual(digest, "17aaa609d4dbd36a94d1390e39f769394448f8588f3ccdd2bd37db9e34ed05e2")

    def test_run_job_returns_normally_and_preserves_nonzero_exit(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            environment = dict(os.environ)
            ok = run_job([sys.executable, "-c", "print('finished')"], cwd=root,
                         log=root / "ok.log", environment=environment, timeout=3)
            self.assertEqual(ok.returncode, 0)
            self.assertFalse(ok.timed_out)
            self.assertIsNone(ok.cleanup_error)
            self.assertIn("finished", (root / "ok.log").read_text())
            failed = run_job([sys.executable, "-c", "raise SystemExit(7)"], cwd=root,
                             log=root / "failed.log", environment=environment, timeout=3)
            self.assertEqual(failed.returncode, 7)
            self.assertFalse(failed.timed_out)

    @unittest.skipUnless(os.name == "posix", "Process group cleanup is a POSIX contract")
    def test_timeout_kills_the_worker_and_its_descendant(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            pid_file, log = root / "child.pid", root / "worker.log"
            child_code = "import time; time.sleep(30)"
            worker_code = (
                "import pathlib,subprocess,sys,time; "
                f"p=subprocess.Popen([sys.executable,'-c',{child_code!r}]); "
                f"pathlib.Path({str(pid_file)!r}).write_text(str(p.pid)); time.sleep(30)"
            )

            def cleanup_child():
                if pid_file.exists():
                    self._kill_if_alive(int(pid_file.read_text()))

            self.addCleanup(cleanup_child)
            result = run_job([sys.executable, "-c", worker_code], cwd=root, log=log,
                             environment=dict(os.environ), timeout=1.5, grace_s=0.1)
            self.assertTrue(pid_file.is_file(), "worker did not start its child before timeout")
            child_pid = int(pid_file.read_text())
            self.assertTrue(result.timed_out)
            self.assertIsNone(result.cleanup_error)
            self.assertLess(result.elapsed_s, 5)
            self.addCleanup(self._kill_if_alive, child_pid)
            self.assertFalse(self._process_is_running(child_pid), f"child {child_pid} survived group cleanup")

    @staticmethod
    def _process_is_running(pid):
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        stat = Path(f"/proc/{pid}/stat")
        if stat.is_file():
            try:
                return stat.read_text().split()[2] != "Z"
            except (OSError, IndexError):
                return False
        return True

    @classmethod
    def _kill_if_alive(cls, pid):
        if cls._process_is_running(pid):
            try:
                os.kill(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass


@unittest.skipUnless(os.name == "posix", "Managed service E2E targets Linux/WSL")
class ManagedServiceEndToEndTests(unittest.TestCase):
    """Exercise HTTP -> real JobRunner -> agent/baseline -> loopback fake model."""

    def test_agent_and_baseline_workers_use_the_same_local_model_without_vivado(self):
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
        from agent.config import load_manifest

        model_requests = []
        model_name = load_manifest()["model"]["name"]
        rtl = "module TopModule(input a, output y); assign y = a; endmodule\n"

        class ModelHandler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: object) -> None:
                pass

            def _respond(self, status, value):
                content = json.dumps(value).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(content)))
                self.end_headers()
                self.wfile.write(content)

            def do_GET(self):
                if self.path == "/props":
                    manifest = load_manifest()
                    self._respond(200, {
                        "model_path": manifest["model"]["local_path"], "model_alias": model_name,
                        "total_slots": manifest["serving"]["llama_cpp"]["parallel"],
                        "default_generation_settings": {"n_ctx": manifest["context"]["max_model_len"]},
                    })
                    return
                if self.path != "/v1/models":
                    self._respond(404, {"error": "not found"})
                    return
                model_requests.append(("GET", self.path, self.headers.get("Authorization"), None))
                self._respond(200, {"data": [{"id": model_name}]})

            def do_POST(self):
                length = int(self.headers.get("Content-Length", "0"))
                payload = json.loads(self.rfile.read(length))
                model_requests.append(("POST", self.path, self.headers.get("Authorization"), payload))
                content = rtl
                if payload.get("stream"):
                    chunks = [
                        {"choices": [{"delta": {"content": content}, "finish_reason": None}]},
                        {"choices": [{"delta": {}, "finish_reason": "stop"}],
                         "usage": {"prompt_tokens": 10, "completion_tokens": 20}},
                    ]
                    raw = ("".join("data: " + json.dumps(chunk) + "\n\n" for chunk in chunks)
                           + "data: [DONE]\n\n").encode()
                    self.send_response(200)
                    self.send_header("Content-Type", "text/event-stream")
                    self.send_header("Content-Length", str(len(raw)))
                    self.end_headers()
                    self.wfile.write(raw)
                    return
                self._respond(200, {"model": model_name,
                                    "choices": [{"message": {"content": content},
                                                 "finish_reason": "stop"}],
                                    "usage": {"prompt_tokens": 10, "completion_tokens": 20}})

        with tempfile.TemporaryDirectory(prefix="fodex-e2e-") as folder:
            root = Path(folder)
            empty_path = root / "empty-path"
            empty_path.mkdir()
            # run.sh must use this test's interpreter and its declared dependencies,
            # while the restricted search path continues to hide real EDA tools.
            python_wrapper = empty_path / "python3"
            python_wrapper.write_text("#!/bin/sh\nexec " + shlex.quote(sys.executable) + ' "$@"\n')
            python_wrapper.chmod(0o755)
            model_server = ThreadingHTTPServer(("127.0.0.1", 0), ModelHandler)
            model_thread = threading.Thread(target=model_server.serve_forever, daemon=True)
            model_thread.start()

            def stop_model_server():
                model_server.shutdown()
                model_server.server_close()
                model_thread.join(timeout=3)

            self.addCleanup(stop_model_server)
            base_url = f"http://127.0.0.1:{model_server.server_port}/v1"
            environment = {
                # Shell entry points require coreutils; no Vivado directories are exposed.
                "PATH": str(empty_path) + os.pathsep + "/usr/bin:/bin",
                "LLM_BASE_URL": base_url,
                "MODEL_NAME": model_name,
                "AGENT_MAX_ROUNDS": "1",
                "AGENT_DEADLINE_S": "30",
                "AGENT_RESERVE_S": "1",
                # This fake model returns a tiny RTL immediately; preserve the
                # deployed dynamic/streaming modes within this short fixture.
                "AGENT_INITIAL_OUTPUT_TOKENS": "128",
                "AGENT_VERIFICATION_RESERVE_S": "1",
                "AGENT_REPAIR_VERIFICATION_RESERVE_S": "1",
                "AGENT_DECODE_TOKENS_PER_S": "200",
                "AGENT_ALLOW_UNVERIFIED": "1",
                "FODEX_VIVADO_ROOT": str(root / "unavailable-vivado"),
                "FODEX_EXPERIENCE_REVIEW_ROOT": str(root / "experience-review"),
            }
            token = "http-e2e-service-token"
            config = ServiceConfig(root / "work", model_name, token, environment,
                                   max_deadline_s=60)
            service = SolveService(config)
            server = create_server(config, service, port=0)
            service_thread = threading.Thread(target=server.serve_forever, daemon=True)
            service_thread.start()

            def stop_service_server():
                service.shutdown()
                server.shutdown()
                server.server_close()
                service_thread.join(timeout=3)

            self.addCleanup(stop_service_server)

            def submit(task_id, nonce, mode):
                connection = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=40)
                try:
                    body = json.dumps(request_body(task_id=task_id, nonce=nonce, mode=mode,
                                                   prompt=("Implement TopModule.\n - input a\n - output y\n"
                                                           "The output y follows input a."),
                                                   interface=INTERFACE, deadline_s=35)).encode()
                    connection.request("POST", "/v1/solve", body=body,
                                       headers={"Authorization": "Bearer " + token,
                                                "Content-Type": "application/json"})
                    response = connection.getresponse()
                    admitted = json.loads(response.read())
                    self.assertEqual(response.status, 202)
                    until = time.monotonic() + 40
                    while time.monotonic() < until:
                        connection.close()
                        connection = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=5)
                        connection.request("GET", "/v1/jobs/" + admitted["job_id"],
                                           headers={"Authorization": "Bearer " + token})
                        response = connection.getresponse()
                        result = json.loads(response.read())
                        self.assertEqual(response.status, 200)
                        if result["status"] == "done":
                            return response.status, result
                        time.sleep(0.01)
                    self.fail("Job did not finish")
                finally:
                    connection.close()

            agent_status, agent_result = submit("e2e-agent", "nonce-agent", "agent")
            baseline_status, baseline_result = submit("e2e-baseline", "nonce-baseline", "baseline")

            self.assertEqual((agent_status, baseline_status), (200, 200))
            self.assertEqual(agent_result["solution"], rtl)
            self.assertEqual(baseline_result["solution"], rtl)
            self.assertEqual(agent_result["task_id"], "e2e-agent")
            self.assertEqual(baseline_result["task_id"], "e2e-baseline")

            agent_events = [json.loads(line) for line in agent_result["trace"].splitlines() if line]
            agent_finish = next(event for event in reversed(agent_events)
                                if event.get("tool") == "agent" and event.get("event") == "finished")
            self.assertEqual(agent_finish["verification"], "unavailable")
            self.assertTrue(agent_finish["unverified_publication"])
            self.assertIsNone(agent_finish["official_level"])

            baseline_events = [json.loads(line) for line in baseline_result["trace"].splitlines() if line]
            self.assertEqual([event.get("tool") for event in baseline_events], ["baseline_meta", "llm"])
            self.assertEqual(sum(event.get("tool") == "llm" for event in baseline_events), 1)
            self.assertFalse(any(event.get("tool") in {"verify_candidate", "check_interface"}
                                 for event in baseline_events))

            workspaces = sorted(path for path in (root / "work").iterdir()
                                if path.is_dir() and (path / "request.json").is_file())
            self.assertEqual(len(workspaces), 2)
            self.assertNotEqual(workspaces[0], workspaces[1])
            records = [json.loads((path / "request.json").read_text()) for path in workspaces]
            self.assertEqual({record["mode"] for record in records}, {"agent", "baseline"})
            agent_workspace = next(path for path in workspaces
                                   if json.loads((path / "request.json").read_text())["mode"] == "agent")
            solve_summary = json.loads((agent_workspace / "output/solve-result.json").read_text())
            archive_dirs = list((agent_workspace / "output/runs").iterdir())
            self.assertEqual(len(archive_dirs), 1)
            self.assertEqual(solve_summary["verification"], "unavailable")
            self.assertEqual(
                solve_summary["experience_candidate_collection"]["status"], "updated")
            review_catalog = json.loads(
                (root / "experience-review/candidates.json").read_text())
            self.assertIsInstance(review_catalog["candidates"], list)
            self.assertTrue(list((root / "experience-review/collection-results").glob("*.json")))

            completion_requests = [request for request in model_requests if request[0] == "POST"]
            self.assertEqual(len(completion_requests), 2)
            self.assertTrue(all(request[2] is None for request in completion_requests))
            self.assertEqual(sum(request[1] == "/v1/chat/completions"
                                 for request in completion_requests), 2)
            self.assertTrue(completion_requests[0][3]["stream"])
            self.assertGreater(completion_requests[0][3]["reasoning_budget_tokens"], 0)
            baseline_payload = completion_requests[-1][3]
            self.assertTrue(all(request[3]["chat_template_kwargs"]["enable_thinking"]
                                for request in completion_requests))
            self.assertTrue(all(request[3]["reasoning_effort"] == "medium"
                                for request in completion_requests))
            self.assertEqual(len(baseline_payload["messages"]), 2)
            self.assertIn("Implement TopModule", baseline_payload["messages"][1]["content"])


if __name__ == "__main__":
    unittest.main()
