"""One isolated solve process, with the service owning its entire process group."""

from dataclasses import asdict, dataclass
from contextlib import ExitStack
import json
import math
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import threading
import time

from agent.run.workspace import Workspace
from serve.processes import enable_subreaper, reap_group


@dataclass(frozen=True)
class JobResult:
    returncode: int | None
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


def _kill_group(process: subprocess.Popen, *, deadline: float | None = None) -> str | None:
    # Every cleanup operation borrows from one deadline. In particular, a
    # taskkill failure must not start a fresh wait budget for its fallback.
    if deadline is None:
        deadline = time.monotonic() + 7.0

    def wait_for_exit():
        if process.poll() is None:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise subprocess.TimeoutExpired(process.args, 0)
            process.wait(timeout=min(3.0, remaining))

    try:
        if os.name == "nt":
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise subprocess.TimeoutExpired(process.args, 0)
            killed = subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"],
                                    capture_output=True, timeout=min(3.0, remaining))
            if killed.returncode and process.poll() is None:
                process.kill()
                wait_for_exit()
                return "Windows process-tree cleanup failed"
        else:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        wait_for_exit()
        if os.name != "nt":
            until = min(deadline, time.monotonic() + 1.0)
            while _group_has_running_members(process.pid):
                if time.monotonic() >= until:
                    return "Process-group members did not stop after SIGKILL"
                time.sleep(min(0.01, max(until - time.monotonic(), 0)))
            if sys.platform.startswith("linux"):
                return reap_group(process.pid, deadline=deadline)
    except (OSError, subprocess.TimeoutExpired):
        if process.poll() is None:
            try:
                process.kill()
                wait_for_exit()
            except (OSError, subprocess.TimeoutExpired):
                pass
        return "Process-group cleanup could not be confirmed"
    return None


def run_job(argv: list[str], *, cwd: Path, log: Path, environment: dict[str, str],
            timeout: float, grace_s: float = 1.0,
            cancelled: threading.Event | None = None,
            hard_timeout: float | None = None,
            hard_deadline: float | None = None) -> JobResult:
    """Always collect the direct process and retire its owned group before return."""
    if (not math.isfinite(timeout) or not math.isfinite(grace_s)
            or timeout < 0 or grace_s < 0
            or (hard_timeout is None and timeout == 0)
            or (hard_timeout is not None and
                (not math.isfinite(hard_timeout) or hard_timeout <= 0 or timeout > hard_timeout))):
        raise ValueError("Invalid job deadline")
    started = time.monotonic()
    work_deadline = started + timeout
    if hard_deadline is not None and not math.isfinite(hard_deadline):
        raise ValueError("Invalid job deadline")
    if hard_timeout is not None:
        duration_deadline = started + hard_timeout
        hard_deadline = (duration_deadline if hard_deadline is None
                         else min(hard_deadline, duration_deadline))
    if hard_deadline is not None:
        if hard_deadline <= started:
            return JobResult(None, True, 0)
        work_deadline = min(work_deadline, hard_deadline - grace_s)
    cleanup_reserve = min(1.0, (hard_deadline - started) / 4) if hard_deadline is not None else 0
    cleanup_deadline = hard_deadline
    cleanup_error = None
    timed_out = False
    if os.name == "posix" and sys.platform.startswith("linux"):
        enable_subreaper()
    with log.open("wb") as stream:
        process = subprocess.Popen(argv, cwd=cwd, env=environment, stdout=stream,
                                   stderr=subprocess.STDOUT, start_new_session=os.name != "nt")
        try:
            while process.poll() is None:
                remaining = work_deadline - time.monotonic()
                if remaining <= 0 or (cancelled and cancelled.is_set()):
                    raise subprocess.TimeoutExpired(argv, timeout)
                try:
                    process.wait(timeout=min(remaining, 0.1))
                except subprocess.TimeoutExpired:
                    continue
        except subprocess.TimeoutExpired:
            timed_out = True
            try:
                if os.name == "nt":
                    process.terminate()
                else:
                    os.killpg(process.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
            grace = grace_s
            if hard_deadline is not None:
                cleanup_deadline = min(hard_deadline, time.monotonic() + grace_s)
                grace = max(cleanup_deadline - cleanup_reserve - time.monotonic(), 0)
            try:
                process.wait(timeout=grace)
            except subprocess.TimeoutExpired:
                pass
        finally:
            if cleanup_deadline is not None:
                cleanup_deadline = min(cleanup_deadline, time.monotonic() + cleanup_reserve)
            cleanup_error = (_kill_group(process, deadline=cleanup_deadline)
                             if cleanup_deadline is not None else _kill_group(process))
    return JobResult(process.returncode, timed_out, time.monotonic() - started, cleanup_error)


class JobRunner:
    def __init__(self, repository: Path):
        self.repository = repository.resolve()
        self.cancelled = threading.Event()

    def cancel(self):
        self.cancelled.set()

    def __call__(self, *, mode: str, task_dir: Path, out_dir: Path,
                 deadline_s: float, environment: dict[str, str],
                 hard_deadline: float | None = None) -> JobResult:
        started = time.monotonic()
        if not math.isfinite(deadline_s) or deadline_s <= 0:
            raise ValueError("Invalid job deadline")
        if hard_deadline is not None and not math.isfinite(hard_deadline):
            raise ValueError("Invalid job deadline")
        hard_deadline = (started + deadline_s if hard_deadline is None
                         else min(hard_deadline, started + deadline_s))
        if mode == "agent":
            script = "run.sh"
        elif mode == "baseline":
            script = "run_baseline.sh"
        else:
            raise ValueError("Unknown solve mode")
        command = ["/bin/bash", str(self.repository / script), str(task_dir), str(out_dir)]
        env = {**environment, "AGENT_DEADLINE_S": str(deadline_s),
               "AGENT_RESERVE_S": str(min(5.0, deadline_s / 4)),
               "FODEX_MANAGED_PROCESS_GROUP": "1", "TRACK": "rtl",
               "PATH": str(Path(sys.executable).parent) + os.pathsep
                       + environment.get("PATH", os.defpath)}
        env.pop("FODEX_HARD_DEADLINE_MONOTONIC", None)
        with ExitStack() as resources:
            # Only the agent can launch EDA tools. Baseline requests must not leak
            # an otherwise unused scratch directory per service call.
            if mode == "agent":
                scratch = resources.enter_context(tempfile.TemporaryDirectory(
                    prefix="eda-", dir=out_dir.parent))
                env["EDA_TMP"] = str(scratch)
                env["FODEX_HARD_DEADLINE_MONOTONIC"] = str(hard_deadline)
            remaining = hard_deadline - time.monotonic()
            if mode == "agent":
                if remaining <= 0:
                    result = JobResult(-9, True, time.monotonic() - started)
                else:
                    reserve = min(5.0, remaining / 4)
                    env["AGENT_DEADLINE_S"] = str(remaining)
                    env["AGENT_RESERVE_S"] = str(reserve)
                    result = run_job(
                        command, cwd=self.repository, log=out_dir.parent / "worker.log",
                        environment=env, timeout=max(remaining - reserve, 0), grace_s=reserve,
                        hard_timeout=remaining, hard_deadline=hard_deadline,
                        cancelled=self.cancelled)
            else:
                if remaining <= 0:
                    result = JobResult(None, True, time.monotonic() - started)
                else:
                    result = run_job(command, cwd=self.repository, log=out_dir.parent / "worker.log",
                                     environment=env, timeout=max(0.1, remaining - 1.5), grace_s=0.5,
                                     hard_deadline=hard_deadline, cancelled=self.cancelled)
            Workspace(out_dir.parent).write("job-result.json", json.dumps(asdict(result)))
            return result
