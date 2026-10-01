"""Execute host-selected argv without a shell, retaining full output on disk."""

from pathlib import Path
from contextlib import nullcontext
import os
import platform
import signal
import subprocess
import time

from agent.tools.execution.base import ProcessResult


def command(executable, args):
    """Preserve the existing Windows batch quoting checks."""
    argv = [executable, *args]
    if platform.system() == "Windows" and Path(executable).suffix.lower() in (".bat", ".cmd"):
        if any(any(c in str(arg) for c in '%!^&|<>"\r\n') for arg in argv):
            raise ValueError("Unsupported cmd metacharacter in command/path")
        prefix = subprocess.list2cmdline([os.environ.get("COMSPEC", "cmd.exe"), "/d", "/s", "/c"])
        return prefix + ' "' + " ".join('"' + str(arg) + '"' for arg in argv) + '"'
    return argv


def _stop(process: subprocess.Popen, isolated: bool) -> str | None:
    if os.name == "nt":
        try:
            result = subprocess.run(
                ["taskkill", "/PID", str(process.pid), "/T", "/F"],
                capture_output=True, text=True, timeout=5,
            )
            error = None if result.returncode == 0 else (
                f"taskkill returned {result.returncode}: {(result.stderr or result.stdout).strip()}")
        except (OSError, subprocess.TimeoutExpired) as exc:
            error = f"taskkill failed: {exc}"
        if process.poll() is None:
            process.kill()
            if error is None:
                error = "taskkill returned success but the direct process was still running"
    elif isolated:
        error = None
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    else:
        error = None
        if process.poll() is None:
            process.kill()
    process.wait(timeout=5)
    return error


def execute(argv: list[str], *, cwd: Path, log: Path, timeout: float,
            stderr_log: Path | None = None) -> ProcessResult:
    """A timeout or cancellation kills the process group, not only its wrapper."""
    if not argv or timeout <= 0:
        raise ValueError("A command and a positive timeout are required")
    started = time.monotonic()
    isolated = os.name != "nt" and os.environ.get("FODEX_MANAGED_PROCESS_GROUP") != "1"
    with log.open("wb") as stream:
        with (stderr_log.open("wb") if stderr_log else nullcontext(stream)) as error_stream:
            process = subprocess.Popen(
                command(argv[0], argv[1:]), cwd=cwd, stdout=stream,
                stderr=error_stream, start_new_session=isolated,
            )
            timed_out = False
            cleanup_error = None
            try:
                process.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                timed_out = True
                cleanup_error = _stop(process, isolated)
            except BaseException:
                _stop(process, isolated)
                raise
    return ProcessResult(process.returncode, timed_out, time.monotonic() - started,
                         str(log), cleanup_error)
