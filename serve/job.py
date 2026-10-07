"""One isolated solve process, with the service owning its entire process group."""

from dataclasses import asdict, dataclass
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import threading
import time

from agent.run.workspace import Workspace


@dataclass(frozen=True)
class JobResult:
    returncode: int
    timed_out: bool
    elapsed_s: float
    cleanup_error: str | None = None


def _group_has_running_members(group: int) -> bool:
    if sys.platform.startswith("linux"):
        # killpg success proves delivery only. A killed child may still be
        # scheduled briefly; zombies are exited and cannot hold file handles.
        for entry in Path("/proc").iterdir():
            if not entry.name.isdigit():
                continue
            try:
                fields = (entry / "stat").read_text().rsplit(")", 1)[1].split()
                if int(fields[2]) == group and fields[0] not in ("Z", "X"):
                    return True
            except (FileNotFoundError, ProcessLookupError):
                continue
        return False
    try:
        os.killpg(group, 0)
    except ProcessLookupError:
        return False
    return True


def _kill_group(process: subprocess.Popen) -> str | None:
    try:
        if os.name == "nt":
            killed = subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"],
                                    capture_output=True, timeout=3)
            if killed.returncode and process.poll() is None:
                process.kill()
                return "Windows process-tree cleanup failed"
        else:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        if process.poll() is None:
            process.wait(timeout=3)
        if os.name != "nt":
            until = time.monotonic() + 1.0
            while _group_has_running_members(process.pid):
                if time.monotonic() >= until:
                    return "Process-group members did not stop after SIGKILL"
                time.sleep(0.01)
    except (OSError, subprocess.TimeoutExpired):
        if process.poll() is None:
            process.kill()
            process.wait(timeout=3)
        return "Process-group cleanup could not be confirmed"
    return None


def run_job(argv: list[str], *, cwd: Path, log: Path, environment: dict[str, str],
            timeout: float, grace_s: float = 1.0,
            cancelled: threading.Event | None = None) -> JobResult:
    """Always collect the direct process and retire its owned group before return."""
    if timeout <= 0 or grace_s < 0:
        raise ValueError("Invalid job deadline")
    started = time.monotonic()
    cleanup_error = None
    timed_out = False
    with log.open("wb") as stream:
        process = subprocess.Popen(argv, cwd=cwd, env=environment, stdout=stream,
                                   stderr=subprocess.STDOUT, start_new_session=os.name != "nt")
        try:
            while process.poll() is None:
                remaining = timeout - (time.monotonic() - started)
                if remaining <= 0 or (cancelled and cancelled.is_set()):
                    raise subprocess.TimeoutExpired(argv, timeout)
                try:
                    process.wait(timeout=min(remaining, 0.1))
                except subprocess.TimeoutExpired:
                    continue
        except subprocess.TimeoutExpired:
            timed_out = True
            process.terminate()  # Agent SIGTERM handler saves its cancellation event.
            try:
                process.wait(timeout=grace_s)
            except subprocess.TimeoutExpired:
                pass
        finally:
            cleanup_error = _kill_group(process)
    return JobResult(process.returncode, timed_out, time.monotonic() - started, cleanup_error)


class JobRunner:
    def __init__(self, repository: Path):
        self.repository = repository.resolve()
        self.cancelled = threading.Event()

    def cancel(self):
        self.cancelled.set()

    def __call__(self, *, mode: str, task_dir: Path, out_dir: Path,
                 deadline_s: float, environment: dict[str, str]) -> JobResult:
        if mode == "agent":
            command = [sys.executable, "-B", "-m", "agent.main", "--input", str(task_dir),
                       "--output", str(out_dir)]
        elif mode == "baseline":
            command = [sys.executable, "-B", str(self.repository / "baseline.py"),
                       str(task_dir), str(out_dir), "rtl"]
        else:
            raise ValueError("Unknown solve mode")
        env = {**environment, "AGENT_DEADLINE_S": str(deadline_s),
               "AGENT_RESERVE_S": str(min(5.0, deadline_s / 4)),
               "FODEX_MANAGED_PROCESS_GROUP": "1"}
        # Only the agent can launch EDA tools. Baseline requests must not leak
        # an otherwise unused scratch directory per service call.
        if mode == "agent":
            scratch = Path(tempfile.mkdtemp(prefix="eda-", dir=out_dir.parent))
            env["EDA_TMP"] = str(scratch)
        result = run_job(command, cwd=self.repository, log=out_dir.parent / "worker.log",
                         environment=env, timeout=max(0.1, deadline_s - 1.5), grace_s=0.5,
                         cancelled=self.cancelled)
        Workspace(out_dir.parent).write("job-result.json", json.dumps(asdict(result)))
        return result
