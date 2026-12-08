"""Native execution behavior, including the source implementation's timeout case."""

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

from agent.tools.execution import native


class NativeExecutionTests(unittest.TestCase):
    def test_cleanup_uses_the_original_command_deadline(self):
        clock = [100.0]
        process = Mock()
        process.returncode = -9
        def wait(*, timeout):
            clock[0] += timeout
            raise subprocess.TimeoutExpired('fixture', timeout)
        process.wait.side_effect = wait
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            with patch('agent.tools.execution.native.time.monotonic', side_effect=lambda: clock[0]), \
                    patch('agent.tools.execution.native.subprocess.Popen', return_value=process), \
                    patch('agent.tools.execution.native._stop', return_value=None) as stop:
                native.execute(['fixture'], cwd=root, log=root / 'log', timeout=20)
        self.assertEqual(process.wait.call_args.kwargs['timeout'], 18)
        self.assertEqual(stop.call_args.args[2], 2)

    def test_cleanup_timeout_is_reported_without_unbounded_wait(self):
        process = Mock()
        process.poll.return_value = None
        process.wait.side_effect = subprocess.TimeoutExpired('fixture', 0)
        with patch('agent.tools.execution.native.os.name', 'posix'):
            error = native._stop(process, False, timeout=0)
        self.assertEqual(error, 'Process cleanup deadline exhausted')
        self.assertEqual(process.wait.call_args.kwargs['timeout'], 0)

    def test_process_timeout_and_literal_arguments(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            processes = []
            spawn = subprocess.Popen
            def tracked_spawn(*args, **kwargs):
                process = spawn(*args, **kwargs)
                processes.append(process)
                return process
            with patch('agent.tools.execution.native.subprocess.Popen', side_effect=tracked_spawn):
                result = native.execute([sys.executable, "-c", "import time; time.sleep(30)"],
                                        cwd=root, log=root / "timeout.log", timeout=0.1)
            self.assertTrue(result.timed_out)
            self.assertLess(result.elapsed_s, 8)
            if result.returncode is None:
                self.assertIsNotNone(result.cleanup_error)
            # OS process creation/reaping is not preemptible by a socket-style
            # timeout. Even when the result reports unknown, kill must have
            # taken effect; the test owns collecting this short probe afterward.
            processes[0].wait(timeout=2)
            self.assertIsNotNone(processes[0].returncode)
            result = native.execute([sys.executable, "-c", "import sys; print(sys.argv[1])",
                                     "$(echo secret)"], cwd=root, log=root / "literal.log", timeout=3)
            self.assertEqual(result.returncode, 0)
            self.assertEqual((root / "literal.log").read_text().strip(), "$(echo secret)")

    def test_execution_failure_retains_log(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            result = native.execute([sys.executable, "-c", "print('failed'); raise SystemExit(7)"],
                                    cwd=root, log=root / "failed.log", timeout=3)
            self.assertEqual(result.returncode, 7)
            self.assertFalse(result.timed_out)
            self.assertIn("failed", (root / "failed.log").read_text())

    @unittest.skipUnless(sys.platform == "linux", "Linux process group and /proc required")
    def test_interrupt_kills_descendant(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            helper = root / "helper.py"
            helper.write_text(
                "import json, os, signal, subprocess, sys, time\n"
                "from pathlib import Path\n"
                "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
                "Path('pids.json').write_text(json.dumps([os.getpid(), child.pid]))\n"
                "time.sleep(60)\n", encoding="utf-8")
            worker = (
                "import signal,sys\nfrom pathlib import Path\n"
                "from agent.tools.execution import native\n"
                "def cancel(*args): raise RuntimeError('cancelled')\n"
                "signal.signal(signal.SIGTERM,cancel)\n"
                "try:\n"
                f" native.execute([sys.executable,{str(helper)!r}], cwd=Path({folder!r}), "
                f"log=Path({folder!r})/'tool.log', timeout=60)\n"
                "except RuntimeError: print('cancelled',flush=True)\n")
            env = dict(os.environ)
            env.pop("FODEX_MANAGED_PROCESS_GROUP", None)
            process = subprocess.Popen([sys.executable, "-B", "-c", worker],
                                       cwd=Path(__file__).resolve().parents[2], env=env,
                                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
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
                active = pids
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
