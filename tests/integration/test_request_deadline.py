"""Deadline propagation with simulated clocks; no model or EDA dependencies."""

import http.client
import json
import os
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock, patch

from agent.main import main
from agent.solver.runtime import Limits
from serve.job import JobResult, JobRunner, run_job
from serve.service import ServiceConfig, SolveRequest, SolveService
from serve.api import create_server


class RequestDeadlineTests(unittest.TestCase):
    def test_http_records_start_before_request_parsing(self):
        with tempfile.TemporaryDirectory() as folder:
            config = ServiceConfig(Path(folder), "model", "token", {})
            service = Mock()
            service.submit.return_value = dict(task_id="t", job_id="fixture-job", status="queued")
            server = create_server(config, service, port=0)
            thread = threading.Thread(target=server.serve_forever)
            thread.start()
            connection = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=5)
            parsed_at = []
            parse = SolveRequest.parse

            def record_parse(*args, **kwargs):
                parsed_at.append(time.monotonic())
                return parse(*args, **kwargs)

            try:
                with patch("serve.api.SolveRequest.parse", side_effect=record_parse):
                    connection.request("POST", "/v1/solve",
                                       json.dumps(dict(task_id="t", nonce="n", prompt="p")),
                                       {"Authorization": "Bearer token", "Content-Type": "application/json"})
                    response = connection.getresponse()
                    response.read()
                self.assertEqual(response.status, 202)
                self.assertLessEqual(service.submit.call_args.kwargs["started_at"], parsed_at[0])
            finally:
                connection.close()
                server.shutdown()
                thread.join()
                server.server_close()

    def test_service_counts_received_request_time_and_reserves_response(self):
        with tempfile.TemporaryDirectory() as folder:
            runner = Mock(return_value=JobResult(0, False, 0))
            service = SolveService(ServiceConfig(Path(folder), "model", "token", {}), runner=runner)
            request = SolveRequest.parse(dict(task_id="t", nonce="n", prompt="p", deadline_s=20))
            with patch("serve.service.time.monotonic", return_value=103):
                response = service.solve(request, started_at=100)
            self.assertEqual(runner.call_args.kwargs["hard_deadline"], 119)
            self.assertEqual(runner.call_args.kwargs["deadline_s"], 16)
            self.assertEqual(response["elapsed_s"], 3)

    def test_exhausted_request_does_not_start_worker(self):
        with tempfile.TemporaryDirectory() as folder:
            runner = Mock()
            service = SolveService(ServiceConfig(Path(folder), "model", "token", {}), runner=runner)
            request = SolveRequest.parse(dict(task_id="t", nonce="n", prompt="p", deadline_s=20))
            with patch("serve.service.time.monotonic", return_value=120):
                response = service.solve(request, started_at=100)
            runner.assert_not_called()
            self.assertEqual(response["solution"], "")

    def test_runner_preserves_parent_cutoff_in_both_modes(self):
        for mode in ("agent", "baseline"):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as folder:
                root = Path(folder)
                with patch("serve.job.time.monotonic", return_value=105), \
                        patch("serve.job.run_job", return_value=JobResult(0, False, 0)) as run:
                    JobRunner(root)(mode=mode, task_dir=root / "in", out_dir=root / "out",
                                    deadline_s=20, hard_deadline=119,
                                    environment={"FODEX_HARD_DEADLINE_MONOTONIC": "999"})
                options = run.call_args.kwargs
                self.assertEqual(options["hard_deadline"], 119)
                if mode == "agent":
                    self.assertEqual(float(options["environment"]["FODEX_HARD_DEADLINE_MONOTONIC"]), 119)
                else:
                    self.assertNotIn("FODEX_HARD_DEADLINE_MONOTONIC", options["environment"])

    def test_expired_cutoff_prevents_process_creation(self):
        with patch("serve.job.time.monotonic", return_value=120), patch("serve.job.subprocess.Popen") as start:
            result = run_job(["unused"], cwd=Path("."), log=Path("unused.log"),
                             environment={}, timeout=10, hard_deadline=119)
        start.assert_not_called()
        self.assertTrue(result.timed_out)

    def test_agent_import_and_startup_do_not_renew_parent_deadline(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            source = root / "input"
            source.mkdir()
            (source / "prompt.txt").write_text("Implement module TopModule.", encoding="utf-8")
            runtime = Mock()
            with patch.dict(os.environ, {"FODEX_HARD_DEADLINE_MONOTONIC": "119"}), \
                    patch("agent.main.time.monotonic", return_value=108), \
                    patch("agent.main.config.limits_from_env", return_value=Limits()), \
                    patch("agent.main.bootstrap.build_runtime", return_value=runtime), \
                    patch("agent.main.signal.signal"), \
                    patch("agent.main.signal.setitimer", create=True), \
                    patch("agent.main.signal.SIGALRM", 14, create=True), \
                    patch("agent.main.signal.ITIMER_REAL", 0, create=True):
                self.assertEqual(main(["--input", str(source), "--output", str(root / "out")]), 0)
            self.assertEqual(runtime.solve.call_args.kwargs["hard_deadline"], 119)
