"""Edge-case contract tests for the managed HTTP service, request parsing,
authorization bounds and timeout cleanup. Standard library only; no model,
Vivado or GPU is required. Artifacts stay in per-test temporary directories."""

import base64
from contextlib import contextmanager
from http.client import HTTPConnection
import json
import os
import signal
from pathlib import Path
import socket
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from serve.job import JobResult, run_job
from serve.service import ServiceConfig, ServiceError, SolveRequest, SolveService
from serve.api import create_server


TOKEN = "edge-service-token-never-log"
MODEL = "edge-test-model"
PROMPT = "Implement module TopModule."
TRACE = '{"tool":"llm","model":"edge-test-model"}\n'
SOLUTION = "module TopModule; endmodule\n"


def request_body(*, task_id="edge-task", nonce=None, mode: object = "agent", prompt=PROMPT,
                 interface="", deadline_s: object = 15):
    if nonce is None:
        nonce = "edge-nonce-%s" % request_body.counter
        request_body.counter += 1
    return {"task_id": task_id, "nonce": nonce, "mode": mode, "prompt": prompt,
            "interface": interface, "deadline_s": deadline_s}


request_body.counter = 1


class ServiceEdgeCaseTests(unittest.TestCase):
    """Shared loopback server backed by an injectable fake runner."""

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.calls = []
        self.result = JobResult(0, False, 0.01)
        self.raises = None

        def runner(**kwargs):
            self.calls.append(kwargs)
            if self.raises is not None:
                raise self.raises
            out_dir = kwargs["out_dir"]
            out_dir.joinpath("solution.v").write_text(SOLUTION, encoding="utf-8", newline="\n")
            out_dir.joinpath("trace.jsonl").write_text(TRACE, encoding="utf-8", newline="\n")
            return self.result

        self.config = ServiceConfig(
            work_root=self.root / "work", model=MODEL, token=TOKEN,
            environment={"LLM_BASE_URL": "http://127.0.0.1:8000/v1",
                         "LLM_API_KEY": "edge-model-key-never-log"},
            max_deadline_s=60)
        self.service = SolveService(self.config, runner=runner,
                                    health_provider=lambda: {"ready": True, "model": MODEL,
                                                             "track": "rtl", "vram_gb": 8.0})
        self.server = create_server(self.config, self.service, port=0)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.stop_server)

    def stop_server(self):
        self.service.shutdown()
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=3)

    @property
    def port(self):
        return self.server.server_port

    def http(self, method, path, *, payload=None, token: str | None = TOKEN,
             content_type: str | None = "application/json",
             raw=None, timeout=8):
        connection = HTTPConnection("127.0.0.1", self.port, timeout=timeout)
        self.addCleanup(connection.close)
        body = raw if raw is not None else (json.dumps(payload).encode() if payload is not None else None)
        headers = dict()
        if token is not None:
            headers["Authorization"] = "Bearer " + token
        if content_type is not None:
            headers["Content-Type"] = content_type
        connection.request(method, path, body=body, headers=headers)
        response = connection.getresponse()
        content = response.read()
        decoded = json.loads(content)
        if response.status == 202:
            until = time.monotonic() + timeout
            while time.monotonic() < until:
                status, result = self.http("GET", "/v1/jobs/" + decoded["job_id"], token=token)
                self.assertEqual(status, 200)
                if result["status"] == "done":
                    return status, result
                time.sleep(0.01)
            self.fail("Job did not become done")
        return response.status, decoded

    def raw(self, request_bytes, *, timeout=12):
        """Speak HTTP directly so tests control framing the client library hides."""
        with socket.create_connection(("127.0.0.1", self.port), timeout=timeout) as sock:
            try:
                sock.sendall(request_bytes)
            except OSError:
                pass
            chunks = []
            while True:
                try:
                    part = sock.recv(4096)
                except OSError:
                    break
                if not part:
                    break
                chunks.append(part)
        data = b"".join(chunks)
        head, _, body = data.partition(b"\r\n\r\n")
        status = int(head.split(b" ", 2)[1])
        return status, json.loads(body), data

    def assert_service_alive(self):
        status, body = self.http("GET", "/v1/health")
        self.assertEqual((status, body["ready"]), (200, True), "server must survive hostile input")

    # 1. Method and path restrictions.

    def test_health_rejects_non_get_methods_and_solve_rejects_get(self):
        self.assertEqual(self.http("POST", "/v1/health", payload=request_body())[0], 404)
        for method in ("PUT", "DELETE", "PATCH"):
            with self.subTest(method=method):
                status, body = self.http(method, "/v1/health", payload=request_body())
                self.assertEqual(status, 405)
                self.assertEqual(body, {"error": "method_not_allowed"})
        self.assertEqual(self.http("GET", "/v1/solve")[0], 404)
        for path in ("/v1/health", "/v1/solve"):
            with self.subTest(method="PUT", path=path):
                self.assertEqual(self.http("PUT", path, token=None, payload={})[0], 401)
        self.assertEqual(self.calls, [])
        self.assert_service_alive()

    def test_unknown_paths_and_trailing_slashes_are_404(self):
        for method, path in (("GET", "/v1/unknown"), ("GET", "/v1/health/"),
                             ("GET", "/"), ("GET", "//"), ("GET", "/v1/health?x=1"),
                             ("POST", "/v1/solve/"), ("POST", "/v1/SOLVE"),
                             ("POST", "/"), ("POST", "/v1/")):
            with self.subTest(method=method, path=path):
                self.assertEqual(self.http(method, path, payload=request_body())[0], 404)
        self.assertEqual(self.calls, [])
        self.assert_service_alive()

    # 2. Malformed bodies and content types.

    def test_malformed_json_never_crashes_the_server(self):
        for raw in (b'{"task_id":', b"not-json", b"[1,2,3]", b'"just a string"',
                    b"1e999", b"\x00\xff\xfe binary"):
            with self.subTest(raw=raw):
                status, body = self.http("POST", "/v1/solve", raw=raw)
                self.assertEqual(status, 400)
                self.assertIn("error", body)
        self.assertEqual(self.calls, [])
        self.assert_service_alive()

    def test_lone_surrogates_are_rejected_before_workspace_or_worker(self):
        for field in ("task_id", "nonce", "prompt", "interface"):
            for value in ("\ud800", "\udfff", "text\ud800end"):
                with self.subTest(field=field, value=repr(value)):
                    payload = request_body(**{field: value})
                    with self.assertRaises(ServiceError) as error:
                        SolveRequest.parse(payload)
                    self.assertEqual((error.exception.status, error.exception.code),
                                     (400, "invalid_" + field))
                    status, body = self.http("POST", "/v1/solve", payload=payload)
                    self.assertEqual((status, body), (400, {"error": "invalid_" + field}))
        self.assertEqual(self.calls, [])
        self.assertEqual(list(self.config.work_root.iterdir()), [])
        self.assert_service_alive()

    def test_valid_unicode_is_preserved_in_response_and_task_files(self):
        for escaped in (True, False):
            with self.subTest(escaped=escaped):
                payload = request_body(task_id="中文🐛", nonce="唯一🐛" + str(escaped),
                                       prompt="实现逻辑🐛", interface="接口🐛")
                raw = json.dumps(payload, ensure_ascii=escaped).encode("utf-8")
                status, body = self.http("POST", "/v1/solve", raw=raw)
                self.assertEqual(status, 200)
                self.assertEqual(body["task_id"], payload["task_id"])
                self.assertEqual(body["solution"], SOLUTION)
                task_dir = self.calls[-1]["task_dir"]
                self.assertEqual((task_dir / "prompt.txt").read_text(encoding="utf-8"), payload["prompt"])
                self.assertEqual((task_dir / "interface.txt").read_text(encoding="utf-8"), payload["interface"])

    def test_empty_body_is_rejected_without_running_a_job(self):
        request = (b"POST /v1/solve HTTP/1.1\r\nHost: x\r\nAuthorization: Bearer "
                   + TOKEN.encode() + b"\r\nContent-Type: application/json\r\n"
                   b"Content-Length: 0\r\n\r\n")
        status, body, _ = self.raw(request)
        self.assertEqual(status, 413)
        self.assertEqual(body, {"error": "request_too_large"})
        self.assertEqual(self.calls, [])
        self.assert_service_alive()

    def test_content_type_parameters_are_tolerated_and_other_types_refused(self):
        for value, status, code in (
                ("application/json; charset=utf-8", 200, None),
                ("application/JSON;charset=UTF-8", 200, None),
                ("application/json;charset=utf-8", 200, None),
                ("text/plain", 415, "json_required"),
                ("application/xml", 415, "json_required"),
                ("", 415, "json_required")):
            with self.subTest(content_type=value):
                got, body = self.http("POST", "/v1/solve", payload=request_body(),
                                      content_type=value or None)
                self.assertEqual(got, status)
                if code is not None:
                    self.assertEqual(body["error"], code)
        self.assertEqual(len(self.calls), 3)

    def test_missing_content_type_is_refused(self):
        status, body = self.http("POST", "/v1/solve", payload=request_body(), content_type=None)
        self.assertEqual((status, body["error"]), (415, "json_required"))
        self.assertEqual(self.calls, [])

    def test_hostile_framing_headers_are_refused_before_any_job(self):
        auth = ("Authorization: Bearer " + TOKEN + "\r\n").encode()
        json_type = b"Content-Type: application/json\r\n"
        transfer = auth + json_type + b"Transfer-Encoding: chunked\r\n\r\n"
        status, body, _ = self.raw(b"POST /v1/solve HTTP/1.1\r\nHost: x\r\n" + transfer)
        self.assertEqual((status, body["error"]), (400, "unsupported_transfer_encoding"))

        duplicate = (auth + json_type + b"Content-Length: 5\r\nContent-Length: 6\r\n\r\n")
        status, body, _ = self.raw(b"POST /v1/solve HTTP/1.1\r\nHost: x\r\n" + duplicate)
        self.assertEqual((status, body["error"]), (400, "content_length_required"))

        negative = (auth + json_type + b"Content-Length: -1\r\n\r\n")
        status, body, _ = self.raw(b"POST /v1/solve HTTP/1.1\r\nHost: x\r\n" + negative)
        self.assertEqual((status, body["error"]), (413, "request_too_large"))
        self.assertEqual(self.calls, [])
        self.assert_service_alive()

    def test_truncated_body_times_out_as_bad_request(self):
        # The handler socket timeout is 5 s; a short read must classify as a 400,
        # exercising the TimeoutError branch of do_POST.
        request = (b"POST /v1/solve HTTP/1.1\r\nHost: x\r\nAuthorization: Bearer "
                   + TOKEN.encode() + b"\r\nContent-Type: application/json\r\n"
                   b"Content-Length: 500\r\n\r\n" + b'{"task_id": "trunc"')
        status, body, _ = self.raw(request, timeout=12)
        self.assertEqual(status, 400)
        self.assertEqual(body["error"], "invalid_json_or_body")
        self.assertEqual(self.calls, [])
        self.assert_service_alive()

    # 3. Authorization header variants.

    def test_authorization_variants_are_unauthorized_without_token_leakage(self):
        secrets = ["Basic " + base64.b64encode(b"admin:admin").decode(),
                   "Token " + TOKEN,
                   TOKEN,
                   "Bearer ",
                   "Bearer  " + TOKEN,
                   "bearer " + TOKEN,
                   "Bearer " + TOKEN + "x",
                   "Bearer wrong-token-value"]
        for method, path in (("GET", "/v1/health"), ("POST", "/v1/solve")):
            for supplied in secrets:
                with self.subTest(method=method, supplied=supplied[:20]):
                    connection = HTTPConnection("127.0.0.1", self.port, timeout=5)
                    self.addCleanup(connection.close)
                    body = json.dumps(request_body()) if method == "POST" else None
                    connection.request(method, path, body=body,
                                       headers={"Authorization": supplied,
                                                "Content-Type": "application/json"})
                    response = connection.getresponse()
                    content = response.read()
                    self.assertEqual(response.status, 401)
                    self.assertEqual(json.loads(content), {"error": "unauthorized"})
                    # Neither the client secret nor the server token may be echoed.
                    self.assertNotIn(TOKEN, content.decode("utf-8", "replace"))
                    self.assertNotIn("wrong-token-value", content.decode("utf-8", "replace"))
        self.assertEqual(self.calls, [])
        self.assert_service_alive()

    def test_missing_authorization_header_is_unauthorized(self):
        for method, path in (("GET", "/v1/health"), ("POST", "/v1/solve")):
            with self.subTest(method=method):
                self.assertEqual(self.http(method, path, token=None, payload=request_body())[0], 401)

    # 4. SolveRequest field bounds.

    def test_parse_accepts_exact_limits_and_extreme_characters(self):
        request = SolveRequest.parse({
            "task_id": "T" * 256, "nonce": "N" * 512,
            "prompt": "p" * 100_000, "interface": "i" * 10_000, "deadline_s": 2.0})
        self.assertEqual((request.task_id, request.nonce), ("T" * 256, "N" * 512))
        self.assertEqual(request.deadline_s, 2.0)
        exotic = "任务-07\n🐛 ../etc/passwd \t;rm -rf /"
        got = SolveRequest.parse(request_body(task_id=exotic, interface="\n \t"))
        self.assertEqual(got.task_id, exotic)
        self.assertEqual(got.interface, "\n \t")

    def test_parse_rejects_over_limit_fields(self):
        for name, value in (("task_id", "T" * 257), ("nonce", "N" * 513),
                            ("prompt", "p" * 100_001), ("interface", "i" * 10_001)):
            with self.subTest(name=name), self.assertRaises(ServiceError) as error:
                SolveRequest.parse(request_body(**{name: value}))
            self.assertEqual((error.exception.status, error.exception.code), (400, "invalid_" + name))

    def test_parse_deadline_bounds_and_types(self):
        for bad in (0, -5, 1.999, 901, 3600, "15", "2.5", None, True, float("inf"),
                    float("-inf"), float("nan"), [2], {"s": 2}):
            with self.subTest(deadline=bad), self.assertRaises(ServiceError) as error:
                SolveRequest.parse(request_body(deadline_s=bad))
            self.assertEqual((error.exception.status, error.exception.code), (400, "invalid_deadline"))
        self.assertEqual(SolveRequest.parse(request_body(deadline_s=2)).deadline_s, 2.0)
        self.assertEqual(SolveRequest.parse(request_body(deadline_s=3600),
                                             max_deadline_s=3600).deadline_s, 3600.0)
        with self.assertRaises(ServiceError):
            SolveRequest.parse(request_body(deadline_s=3600.5), max_deadline_s=3600)

    def test_parse_mode_and_missing_fields(self):
        for mode in ("AGENT", "Agent", "Mock", "mock", "", " agent", None, 5, True):
            with self.subTest(mode=mode), self.assertRaises(ServiceError) as error:
                SolveRequest.parse(request_body(mode=mode))
            self.assertEqual(error.exception.code, "invalid_mode")
        for value, code in (({}, "invalid_task_id"),
                            ({"task_id": 123, "nonce": "n", "prompt": "p"}, "invalid_task_id"),
                            ({"nonce": "n", "prompt": "p"}, "invalid_task_id"),
                            ({"task_id": "t", "prompt": "p"}, "invalid_nonce"),
                            ([1, 2], "invalid_request"), ("str", "invalid_request"),
                            (5, "invalid_request"), (None, "invalid_request")):
            with self.subTest(code=code, value=str(value)[:16]), self.assertRaises(ServiceError) as error:
                SolveRequest.parse(value)
            self.assertEqual((error.exception.status, error.exception.code), (400, code))

    def test_parse_ignores_unknown_extra_fields(self):
        request = SolveRequest.parse({**request_body(deadline_s=5),
                                      "unexpected": {"nested": [1, 2]}, "Prompt": "ignored",
                                      "deadline_s_2": 999})
        self.assertEqual(request.deadline_s, 5.0)
        self.assertEqual(request.prompt, PROMPT)

    def test_solve_http_bounds_use_error_codes_and_run_no_job(self):
        for payload, code in ((request_body(deadline_s=0), "invalid_deadline"),
                              (request_body(deadline_s=-5), "invalid_deadline"),
                              (request_body(deadline_s="15"), "invalid_deadline"),
                              (request_body(deadline_s=3600), "invalid_deadline"),
                              (request_body(mode="AGENT"), "invalid_mode"),
                              (request_body(mode="mock"), "invalid_mode"),
                              ({"prompt": "no ids"}, "invalid_task_id"),
                              ({}, "invalid_task_id")):
            with self.subTest(code=code):
                status, body = self.http("POST", "/v1/solve", payload=payload)
                self.assertEqual((status, body["error"]), (400, code))
        self.assertEqual(self.calls, [])
        self.assert_service_alive()

    def test_extreme_task_id_never_reaches_file_paths_and_is_echoed_verbatim(self):
        hostile = "../run \n中文名\t🐛"
        status, result = self.http("POST", "/v1/solve", payload=request_body(task_id=hostile))
        self.assertEqual(status, 200)
        self.assertEqual(result["task_id"], hostile)
        task_dir = self.calls[0]["task_dir"]
        workspace_root = task_dir.parent
        self.assertEqual(len(workspace_root.name), 32)
        int(workspace_root.name, 16)  # uuid4 hex, never derived from task_id
        self.assertNotIn("..", str(workspace_root))
        record = json.loads((workspace_root / "request.json").read_text(encoding="utf-8"))
        self.assertEqual(record["task_id"], hostile)
        self.assert_service_alive()

    def test_solve_tolerates_unknown_extra_fields(self):
        status, result = self.http("POST", "/v1/solve",
                                   payload={**request_body(), "extra": {"a": 1}, "未知": "x"})
        self.assertEqual(status, 200)
        self.assertEqual(result["solution"], SOLUTION)

    # 5. Timeout and failure cleanup at the service boundary.

    def _solve_with_result(self, result):
        self.result = result
        status, body = self.http("POST", "/v1/solve", payload=request_body())
        self.assertEqual(status, 200)
        return body

    def test_timed_out_or_unclean_worker_returns_empty_solution_not_error(self):
        for result in (JobResult(-9, True, 5.0),
                       JobResult(1, False, 1.0),
                       JobResult(-9, True, 5.0, cleanup_error="cleanup failed"),
                       JobResult(0, False, 1.0, cleanup_error="cleanup failed")):
            with self.subTest(result=result):
                self.calls.clear()
                body = self._solve_with_result(result)
                self.assertEqual(body["solution"], "")
                self.assertEqual(body["task_id"], "edge-task")
        self.assert_service_alive()

    def test_worker_exception_is_contained_as_empty_answer(self):
        self.raises = RuntimeError("worker exploded")
        body = self._solve_with_result(JobResult(0, False, 0.01))
        self.assertEqual((body["solution"], body["trace"]), ("", ""))
        error_records = list(self.config.work_root.glob("*/service-error.json"))
        self.assertEqual(len(error_records), 1)
        self.assertEqual(json.loads(error_records[0].read_text())["exception_type"], "RuntimeError")
        self.assert_service_alive()

    def test_minimum_deadline_still_produces_a_positive_runner_budget(self):
        status, _ = self.http("POST", "/v1/solve", payload=request_body(deadline_s=2))
        self.assertEqual(status, 200)
        budget = self.calls[0]["deadline_s"]
        self.assertTrue(0 < budget <= 2, budget)

    @unittest.skipUnless(os.name == "posix" and sys.platform.startswith("linux"),
                         "SIGKILL escalation is a Linux process-group contract")
    def test_run_job_sigkills_workers_that_ignore_sigterm_with_their_children(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            pid_file = root / "pids.txt"
            worker_code = (
                "import os, pathlib, signal, subprocess, sys, time; "
                "signal.signal(signal.SIGTERM, signal.SIG_IGN); "
                "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)']); "
                f"pathlib.Path({str(pid_file)!r}).write_text(f'{{os.getpid()}} {{child.pid}}'); "
                "time.sleep(60)"
            )
            with self._cleanup_recorded_processes(pid_file):
                result = run_job([sys.executable, "-c", worker_code], cwd=root,
                                 log=root / "worker.log", environment=dict(os.environ),
                                 timeout=1.5, grace_s=0.1)
                self.assertTrue(pid_file.is_file(), "worker did not record its pids")
                worker_pid, child_pid = (int(value) for value in pid_file.read_text().split())
                self.assertTrue(result.timed_out)
                self.assertIsNone(result.cleanup_error)
                self.assertLess(result.elapsed_s, 10)
                deadline = time.monotonic() + 3
                while self._group_is_alive(worker_pid) and time.monotonic() < deadline:
                    time.sleep(0.05)
                self.assertFalse(self._group_is_alive(worker_pid),
                                 "process group survived SIGTERM-then-SIGKILL cleanup")

    @contextmanager
    def _cleanup_recorded_processes(self, pid_file):
        # Run before TemporaryDirectory exits, even when run_job itself raises.
        try:
            yield
        finally:
            if pid_file.is_file():
                for pid in pid_file.read_text().split():
                    self._kill_if_alive(int(pid))

    @unittest.skipUnless(os.name == "posix", "SIGKILL cleanup is a POSIX contract")
    def test_cleanup_kills_live_process_and_tolerates_exit_race(self):
        with patch.object(type(self), "_process_is_running", return_value=True), \
                patch("tests.integration.test_service_edges.os.kill") as kill:
            self._kill_if_alive(12345)
            kill.assert_called_once_with(12345, signal.SIGKILL)
            kill.side_effect = ProcessLookupError
            self._kill_if_alive(12345)
        with patch.object(type(self), "_process_is_running", return_value=False), \
                patch("tests.integration.test_service_edges.os.kill") as kill:
            self._kill_if_alive(12345)
            kill.assert_not_called()

    def test_cleanup_runs_when_runner_raises(self):
        pid_file = self.root / "cleanup-pids.txt"
        def failing_runner():
            pid_file.write_text("12345 12346")
            raise RuntimeError("runner failed")
        with patch.object(self, "_kill_if_alive") as cleanup:
            with self.assertRaisesRegex(RuntimeError, "runner failed"):
                with self._cleanup_recorded_processes(pid_file):
                    failing_runner()
            self.assertEqual([call.args for call in cleanup.call_args_list],
                             [(12345,), (12346,)])

    @staticmethod
    def _process_is_running(pid):
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        stat = Path(f"/proc/{pid}/stat")
        if stat.is_file():
            try:
                return stat.read_text().rsplit(")", 1)[1].split()[0] != "Z"
            except (OSError, IndexError):
                return False
        return True

    @classmethod
    def _group_is_alive(cls, group):
        for entry in Path("/proc").iterdir():
            if not entry.name.isdigit():
                continue
            try:
                fields = (entry / "stat").read_text().rsplit(")", 1)[1].split()
                if int(fields[2]) == group and fields[0] != "Z":
                    return True
            except (FileNotFoundError, ProcessLookupError):
                continue
        return False

    @classmethod
    def _kill_if_alive(cls, pid):
        if cls._process_is_running(pid):
            try:
                os.kill(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass


if __name__ == "__main__":
    unittest.main()
