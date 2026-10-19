"""Official asynchronous protocol, queue deadlines and startup isolation; no live tools."""

from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock, patch

from agent import bootstrap, config
from agent.models.chat import ChatClient
from serve.health import Readiness, measure_vram_gb
from serve.job import JobResult, JobRunner
from serve.service import SolveRequest
from tests.integration import test_service as fixture

request_body = fixture.request_body
MODEL, SOLUTION, TRACE = fixture.MODEL, fixture.SOLUTION, fixture.TRACE


class OfficialHTTPTests(unittest.TestCase):
    setUp = fixture.ServiceHTTPTests.setUp
    stop_server = fixture.ServiceHTTPTests.stop_server
    http = fixture.ServiceHTTPTests.http

    def blocking_runner(self):
        entered, release = threading.Event(), threading.Event()
        self.addCleanup(release.set)
        def run(**kwargs):
            self.calls.append(kwargs)
            entered.set()
            release.wait(5)
            kwargs["out_dir"].joinpath("solution.v").write_text(
                SOLUTION, encoding="utf-8", newline="\n")
            kwargs["out_dir"].joinpath("trace.jsonl").write_text(
                TRACE, encoding="utf-8", newline="\n")
            return JobResult(0, False, 0)
        self.service.runner = run
        return entered, release

    def wait_done(self, job_id):
        until = time.monotonic() + 5
        while time.monotonic() < until:
            status, body = self.http("GET", "/v1/jobs/" + job_id)
            self.assertEqual(status, 200)
            if body["status"] == "done":
                return body
            time.sleep(0.01)
        self.fail("Job did not complete")

    def test_submission_is_immediate_and_duplicate_nonce_never_starts_second_worker(self):
        entered, release = self.blocking_runner()
        start = time.monotonic()
        status, queued = self.http("POST", "/v1/solve", payload=request_body(), wait=False)
        self.assertLess(time.monotonic() - start, 1)
        self.assertEqual(status, 202)
        self.assertEqual(set(queued), {"job_id", "task_id", "status"})
        self.assertEqual(queued["status"], "queued")
        self.assertTrue(entered.wait(2))
        with ThreadPoolExecutor(max_workers=8) as pool:
            duplicates = list(pool.map(lambda _: self.http(
                "POST", "/v1/solve", payload=request_body(), wait=False), range(8)))
        self.assertTrue(all(status == 202 and body["job_id"] == queued["job_id"]
                            for status, body in duplicates))
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(self.http("GET", "/v1/jobs/" + queued["job_id"])[1]["status"], "running")
        self.assertEqual(self.http("GET", "/v1/jobs/" + queued["job_id"], token=None)[0], 401)
        self.assertEqual(self.http("GET", "/v1/jobs/missing")[0], 404)
        release.set()
        completed = self.wait_done(queued["job_id"])
        self.assertEqual(completed["solution"], SOLUTION)
        self.assertEqual(self.http("POST", "/v1/solve", payload=request_body(), wait=False), (202, completed))

    def test_queue_expiration_counts_waiting_and_does_not_invoke_model(self):
        entered, release = self.blocking_runner()
        first = self.service.submit(SolveRequest.parse(request_body(nonce="first")))
        self.assertTrue(entered.wait(2))
        expired = self.service.submit(SolveRequest.parse(request_body(nonce="expired", deadline_s=2)),
                                      started_at=time.monotonic() - 3)
        result = self.service.get_job(expired["job_id"])
        self.assertEqual((result["status"], result["solution"]), ("done", ""))
        self.assertGreaterEqual(result["elapsed_s"], 3)
        release.set()
        self.wait_done(first["job_id"])
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(self.service.get_job(expired["job_id"]), result)

    def test_hundreds_of_jobs_are_queryable_without_repeating_nonce(self):
        for index in range(210):
            result = self.service.submit(SolveRequest.parse(request_body(nonce=f"n-{index}")))
            self.wait_done(result["job_id"])
        self.assertEqual(len(self.calls), 210)
        first = self.service.submit(SolveRequest.parse(request_body(nonce="n-0")))
        self.assertEqual(first["status"], "done")
        self.assertEqual(len(self.calls), 210)
        self.assertEqual(len(list((self.config.work_root / "results").glob("*.json"))), 210)


class OfficialStartupTests(unittest.TestCase):
    def test_http_rejects_thinking_drift_before_opening_port(self):
        from serve.api import main
        with patch.dict(os.environ, {"LLM_ENABLE_THINKING": "off", "FPGACHINA_TOKEN": "fixture"}, clear=True), \
                patch("serve.api.create_server") as server, patch("sys.stderr"), \
                self.assertRaises(SystemExit) as error:
            main([])
        self.assertEqual(error.exception.code, 2)
        server.assert_not_called()

    def test_official_entry_rejects_thinking_drift_but_development_cli_can_override(self):
        with patch.dict(os.environ, {"LLM_ENABLE_THINKING": "off", "FODEX_OFFICIAL_RUN": "1"}, clear=True):
            with self.assertRaisesRegex(ValueError, "thinking must match"):
                bootstrap.build_runtime(config.limits_from_env())
        with patch.dict(os.environ, {"LLM_ENABLE_THINKING": "off"}, clear=True):
            self.assertFalse(bootstrap.build_runtime(config.limits_from_env()).model.enable_thinking)
        environment = config.resolve_environment({"AGENT_REPAIR_THINKING_BUDGET": "100"})
        with self.assertRaisesRegex(ValueError, "thinking budget"):
            config.validate_official_environment(environment)

    def test_live_sysfs_sample_supplies_health_without_monitor_file(self):
        client = ChatClient("http://127.0.0.1:8000/v1", MODEL)
        from tests.integration.test_service import FakeOpener
        with patch("serve.health.urllib.request.build_opener", return_value=FakeOpener({"data": [{"id": MODEL}]})), \
                patch("serve.health.measure_vram_gb", return_value=22.5) as sample:
            self.assertTrue(Readiness(client)()["ready"])
            self.assertEqual(Readiness(client)()["vram_gb"], 22.5)
        self.assertEqual(sample.call_count, 2)
        with patch("serve.health.Path.glob", return_value=[Path('/dev/dri/renderD128')]), \
                patch("serve.health.Path.read_text", return_value="22500000000\n"):
            self.assertEqual(measure_vram_gb(), 22.5)

    def test_health_fails_closed_on_missing_tools_invalid_or_over_budget_gpu(self):
        from tests.integration.test_service import FakeOpener
        client = ChatClient("http://127.0.0.1:8000/v1", MODEL)
        with patch("serve.health.urllib.request.build_opener") as opener:
            result = Readiness(client, availability=lambda: Mock(status="unavailable"))()
            self.assertFalse(result["ready"])
            opener.assert_not_called()
        for value in (0, -1, 32.01, float('nan'), float('inf')):
            with self.subTest(vram=value), \
                    patch("serve.health.urllib.request.build_opener", return_value=FakeOpener({"data": [{"id": MODEL}]})), \
                    patch("serve.health.measure_vram_gb", return_value=value):
                self.assertFalse(Readiness(client)()["ready"])

    def test_cli_cleans_private_eda_directory_after_startup_failure(self):
        from agent.main import main
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            task = root / "task"
            task.mkdir()
            (task / "prompt.txt").write_text("Implement a module named TopModule.")
            eda = root / "eda"
            with patch.dict(os.environ, {"EDA_TMP": str(eda)}, clear=True), \
                    patch("agent.main.bootstrap.build_runtime", side_effect=RuntimeError("fixture")):
                main(["--input", str(task), "--output", str(root / "out"),
                      "--experience-review-root", str(root / "review")])
                self.assertEqual(os.environ["EDA_TMP"], str(eda))
            self.assertEqual(list(eda.iterdir()), [])
            self.assertEqual(json.loads((root / "out/solve-result.json").read_text())["exception_type"], "RuntimeError")

    def test_http_runner_uses_shell_entry_and_cleans_scratch_on_exception(self):
        root = Path(__file__).resolve().parents[2]
        with tempfile.TemporaryDirectory() as folder:
            work = Path(folder)
            (work / "task").mkdir()
            (work / "out").mkdir()
            captured = {}
            def run(argv, **kwargs):
                captured.update(kwargs["environment"])
                self.assertEqual(Path(argv[1]), root / "run.sh")
                raise RuntimeError("injected failure")
            with patch("serve.job.run_job", side_effect=run):
                with self.assertRaisesRegex(RuntimeError, "injected failure"):
                    JobRunner(root)(mode="agent", task_dir=work / "task", out_dir=work / "out",
                                    deadline_s=10, environment={})
            self.assertFalse(Path(captured["EDA_TMP"]).exists())

    @unittest.skipUnless(sys.platform.startswith("linux"), "Linux subreaper contract")
    def test_killed_grandchild_is_reaped_and_not_left_as_zombie(self):
        root = Path(__file__).resolve().parents[2]
        with tempfile.TemporaryDirectory() as folder:
            work = Path(folder)
            helper = work / "worker.py"
            helper.write_text(
                "import subprocess,sys,time\nfrom pathlib import Path\n"
                "p=subprocess.Popen([sys.executable,'-c','import time;time.sleep(30)'])\n"
                "Path('child.pid').write_text(str(p.pid))\ntime.sleep(30)\n")
            supervisor = (
                "import os,sys\nfrom pathlib import Path\nfrom serve.job import run_job\n"
                f"root=Path({str(work)!r})\n"
                "r=run_job([sys.executable,str(root/'worker.py')],cwd=root,log=root/'worker.log',"
                "environment=dict(os.environ),timeout=1,grace_s=0.5)\n"
                "assert r.cleanup_error is None, r\n"
                "pid=int((root/'child.pid').read_text())\n"
                "assert not Path('/proc',str(pid)).exists(), f'Unreaped descendant {pid}'\n")
            result = subprocess.run([sys.executable, "-B", "-c", supervisor], cwd=root,
                                    capture_output=True, text=True, timeout=8)
            self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
    unittest.main()
