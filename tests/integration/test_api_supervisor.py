"""Real loopback processes for submission startup; no model, EDA or GPU calls."""

from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import Mock, patch

from agent.models.chat import ChatClient
from serve.health import Readiness


ROOT = Path(__file__).resolve().parents[2]
TOKEN = "local-supervisor-test-token"
FAKE_API = '''
import argparse, json, os, signal, subprocess, sys
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
parser = argparse.ArgumentParser()
parser.add_argument('--port', type=int)
args = parser.parse_args()
if os.environ.get('FIXTURE_ORPHAN'):
    child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(120)'],
                             start_new_session=True)
    Path(os.environ['FIXTURE_ORPHAN']).write_text(str(child.pid))
class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args): pass
    def do_GET(self):
        authorized = self.headers.get('Authorization') == 'Bearer ' + os.environ['FPGACHINA_TOKEN']
        raw = json.dumps({'ready': not bool(os.environ.get('FIXTURE_NOT_READY')),
                          'track': 'rtl', 'model': 'fixture-model', 'vram_gb': 4}).encode()
        self.send_response(200 if authorized else 401)
        self.send_header('Content-Length', str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)
def stop(*args): raise KeyboardInterrupt
signal.signal(signal.SIGTERM, stop)
server = HTTPServer(('127.0.0.1', args.port), Handler)
try: server.serve_forever()
except KeyboardInterrupt: pass
finally: server.server_close()
'''


@unittest.skipUnless(sys.platform.startswith("linux"), "Linux process supervision")
class APISupervisorTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.source = self.root / "source"
        (self.source / "serve").mkdir(parents=True)
        for name in ("supervisor.py", "processes.py", "run_api.sh", "runtime_env.sh"):
            shutil.copyfile(ROOT / "serve" / name, self.source / "serve" / name)
        (self.source / "serve/api.py").write_text(FAKE_API)
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            self.port = sock.getsockname()[1]
        self.state = self.root / "state"
        self.environment = {**os.environ, "FODEX_PYTHON": sys.executable,
                            "FPGACHINA_TOKEN": TOKEN}
        self.addCleanup(self.cleanup_service)

    def command(self, action, *, env=None, timeout=25, startup_timeout=4):
        return subprocess.run(
            ["bash", str(self.source / "serve/run_api.sh"), action,
             "--port", str(self.port), "--state-root", str(self.state),
             "--startup-timeout", str(startup_timeout)],
            cwd=self.root, env=self.environment if env is None else env,
            capture_output=True, text=True, timeout=timeout)

    def cleanup_service(self):
        self.command("stop")

    def read_state(self):
        return json.loads((self.state / "process.json").read_text())

    def wait_for(self, predicate, timeout=7):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if predicate(): return
            time.sleep(0.05)
        self.fail("Expected service state was not reached")

    @staticmethod
    def alive(pid):
        try:
            return Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0] != "Z"
        except FileNotFoundError:
            return False

    def test_start_is_ready_idempotent_and_stops_only_its_api(self):
        result = self.command("start")
        self.assertEqual(result.returncode, 0, result.stderr)
        state = self.read_state()
        self.assertEqual(state["source"], str(self.source))
        self.assertEqual(self.command("start").returncode, 0)
        self.assertEqual(self.read_state()["pid"], state["pid"])
        status = self.command("status")
        self.assertEqual(status.returncode, 0, status.stderr)
        self.assertTrue(json.loads(status.stdout)["ready"])
        self.assertEqual(self.command("stop").returncode, 0)
        self.assertFalse(self.alive(state["child_pid"]))
        self.assertEqual(self.command("status").returncode, 1)
        self.assertNotIn(TOKEN, "".join(p.read_text() for p in self.state.iterdir()))

    def test_concurrent_starts_create_one_supervisor(self):
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: self.command("start"), range(2)))
        self.assertTrue(all(r.returncode == 0 for r in results), [r.stderr for r in results])
        self.assertEqual(self.command("status").returncode, 0)

    def test_crashed_api_restarts_and_retires_its_detached_worker(self):
        orphan_file = self.root / "worker.pid"
        self.environment["FIXTURE_ORPHAN"] = str(orphan_file)
        self.assertEqual(self.command("start").returncode, 0)
        old = self.read_state()
        self.wait_for(orphan_file.exists)
        orphan = int(orphan_file.read_text())
        self.assertTrue(self.alive(orphan))
        started = time.monotonic()
        os.kill(old["child_pid"], signal.SIGKILL)
        self.wait_for(lambda: self.read_state().get("child_pid") not in (None, old["child_pid"]), timeout=2)
        self.assertLess(time.monotonic() - started, 2)
        self.assertFalse(self.alive(orphan))
        self.wait_for(lambda: self.command("status").returncode == 0)
        self.assertEqual(self.read_state()["pid"], old["pid"])

    def test_unready_start_fails_and_removes_background_process(self):
        self.environment["FIXTURE_NOT_READY"] = "1"
        result = self.command("start", startup_timeout=0.7)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("did not become ready", result.stderr)
        self.assertFalse((self.state / "process.json").exists())
        with socket.socket() as sock:
            self.assertNotEqual(sock.connect_ex(("127.0.0.1", self.port)), 0)
        self.environment.pop("FIXTURE_NOT_READY")
        self.assertEqual(self.command("start").returncode, 0)

    def test_occupied_port_and_missing_token_fail_before_start(self):
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", self.port))
            sock.listen()
            result = self.command("start")
            self.assertIn("occupied", result.stderr)
            self.assertNotEqual(result.returncode, 0)
        env = {k: v for k, v in self.environment.items() if k != "FPGACHINA_TOKEN"}
        result = self.command("start", env=env)
        self.assertIn("FPGACHINA_TOKEN", result.stderr)
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse((self.state / "process.json").exists())

    def test_stale_pid_cannot_stop_an_unrelated_process(self):
        sentinel = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
        self.addCleanup(sentinel.wait)
        self.addCleanup(sentinel.terminate)
        self.state.mkdir()
        (self.state / "process.json").write_text(json.dumps({
            "pid": sentinel.pid, "start_time": "incorrect-old-start-time"}))
        self.assertEqual(self.command("stop").returncode, 0)
        self.assertIsNone(sentinel.poll())
        self.assertEqual(self.command("start").returncode, 0)
        self.assertIsNone(sentinel.poll())

    def test_new_token_is_not_silently_reported_ready_for_existing_service(self):
        self.assertEqual(self.command("start").returncode, 0)
        pid = self.read_state()["pid"]
        env = {**self.environment, "FPGACHINA_TOKEN": "different-fixture-token"}
        result = self.command("start", env=env)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("not ready with this token", result.stderr)
        self.assertEqual(self.read_state()["pid"], pid)
        self.assertEqual(self.command("status").returncode, 0)

    def test_unconfirmed_cleanup_has_a_deadline_and_blocks_restarting(self):
        from serve import supervisor
        now = [0.0]
        with patch.object(supervisor, "own_children", return_value=[1234]), \
                patch.object(supervisor.time, "monotonic", side_effect=lambda: now[0]), \
                patch.object(supervisor.time, "sleep", side_effect=lambda seconds: now.__setitem__(0, now[0] + seconds)), \
                patch.object(supervisor.os, "getpgid", return_value=1234), \
                patch.object(supervisor.os, "killpg") as kill, \
                patch.object(supervisor.os, "waitpid", return_value=(0, 0)):
            self.assertFalse(supervisor.retire_children(grace_s=0.1, timeout_s=0.2))
            self.assertLessEqual(now[0], 0.25)
            self.assertIn(signal.SIGKILL, [call.args[1] for call in kill.call_args_list])
        self.state.mkdir()
        child = Mock(pid=1234)
        child.poll.return_value = 0
        with patch.object(supervisor, "enable_subreaper"), \
                patch.object(supervisor.signal, "signal"), \
                patch.object(supervisor.subprocess, "Popen", return_value=child) as launch, \
                patch.object(supervisor, "retire_children", return_value=False), \
                self.assertRaisesRegex(ValueError, "restart is blocked"):
            supervisor.run(self.state, self.port)
        self.assertEqual(launch.call_count, 1)
        self.assertTrue((self.state / "cleanup.failed").exists())
        result = self.command("start")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("previous child cleanup failed", result.stderr)

    def test_malformed_health_document_is_not_ready(self):
        from serve import supervisor
        from tests.integration.test_service import FakeOpener
        with patch.object(supervisor.urllib.request, "build_opener", return_value=FakeOpener([])):
            self.assertFalse(supervisor.health(self.port, TOKEN))


class ModelHealthProxyTests(unittest.TestCase):
    def test_local_model_health_bypasses_platform_outbound_proxy(self):
        class ModelHandler(BaseHTTPRequestHandler):
            def log_message(self, *args): pass
            def do_GET(self):
                raw = b'{"data":[{"id":"fixture-model"}]}'
                self.send_response(200)
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
        server = ThreadingHTTPServer(("127.0.0.1", 0), ModelHandler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 2)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        client = ChatClient(f"http://127.0.0.1:{server.server_port}/v1", "fixture-model")
        with patch.dict(os.environ, {"http_proxy": "http://127.0.0.1:1",
                                     "HTTP_PROXY": "http://127.0.0.1:1",
                                     "no_proxy": "", "NO_PROXY": ""}), \
                patch("serve.health.measure_vram_gb", return_value=4):
            self.assertTrue(Readiness(client)()["ready"])


if __name__ == "__main__":
    unittest.main()
