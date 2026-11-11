"""Independent dispatcher lifecycle. MCP-owned Windows Job Objects are never escaped."""
from __future__ import annotations

import ctypes
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import uuid

from fodex_trylo.config import Config


def in_windows_job() -> bool:
    if os.name != "nt":
        return False
    from ctypes import wintypes
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.GetCurrentProcess.restype = wintypes.HANDLE
    kernel.IsProcessInJob.argtypes = [wintypes.HANDLE, wintypes.HANDLE, ctypes.POINTER(wintypes.BOOL)]
    kernel.IsProcessInJob.restype = wintypes.BOOL
    result = wintypes.BOOL()
    if not kernel.IsProcessInJob(kernel.GetCurrentProcess(), None, ctypes.byref(result)):
        # Fail closed: an unknown containment state cannot establish independence.
        return True
    return bool(result.value)


def process_alive(pid: int) -> bool:
    if os.name != "nt":
        try:
            os.kill(pid, 0)
            return True
        except (OSError, ValueError):
            return False
    from ctypes import wintypes
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    kernel.GetExitCodeProcess.restype = wintypes.BOOL
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = kernel.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return False
    try:
        code = wintypes.DWORD()
        return bool(kernel.GetExitCodeProcess(handle, ctypes.byref(code))) and code.value == 259
    finally:
        kernel.CloseHandle(handle)


def independent_creation_flags() -> int:
    """Use only breakaway permissions already granted by the caller's Job Object."""
    if os.environ.get("FODEX_TRYLO_MCP_SESSION") == "1":
        raise RuntimeError("Start the dispatcher from an independent terminal outside the MCP session")
    if os.name != "nt":
        return 0
    base = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
    if not in_windows_job():
        return base
    try:
        import win32job
        limits = win32job.QueryInformationJobObject(None, win32job.JobObjectExtendedLimitInformation)
        flags = limits["BasicLimitInformation"]["LimitFlags"]
        if flags & win32job.JOB_OBJECT_LIMIT_SILENT_BREAKAWAY_OK:
            return base
        if flags & win32job.JOB_OBJECT_LIMIT_BREAKAWAY_OK:
            return base | subprocess.CREATE_BREAKAWAY_FROM_JOB
    except Exception:
        pass
    raise RuntimeError("Start the dispatcher from an independent Windows terminal outside the MCP session")


def can_spawn_independently() -> bool:
    try:
        independent_creation_flags()
        return True
    except RuntimeError:
        return False


def dispatcher_status(root: Path) -> dict:
    unavailable = {"dispatcher_ready": False}
    if (root / "cleanup-unconfirmed.json").exists():
        return {**unavailable, "dispatcher_note": "Process cleanup is unconfirmed; inspect this runtime before restarting"}
    for attempt in range(3):
        try:
            record = json.loads((root / "dispatcher.json").read_text(encoding="utf-8"))
            pid, stamp = record["pid"], record["heartbeat_epoch"]
            if type(pid) is not int or type(stamp) not in (float, int):
                return unavailable
            if not 0 <= time.time() - stamp <= 5 or not process_alive(pid):
                return unavailable
            return {"dispatcher_ready": True, "dispatcher_pid": pid}
        except (OSError, ValueError, KeyError, TypeError):
            # Windows may momentarily deny reading while the writer replaces the heartbeat.
            # Do not open a second startup UI because of that single read race.
            if attempt < 2:
                time.sleep(0.02)
    return unavailable


def spawn_ephemeral(config_path: Path) -> None:
    """Preserve standalone CLI behavior only where its process is not MCP Job-owned."""
    flags = independent_creation_flags()
    subprocess.Popen([sys.executable, "-B", "-m", "fodex_trylo.worker", str(config_path)],
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     creationflags=flags, start_new_session=os.name != "nt")


def start_dispatcher(config: Config, *, startup_timeout_s: float = 15) -> dict:
    """Start outside MCP; may immediately execute already queued tasks in this runtime."""
    flags = independent_creation_flags()
    ready = dispatcher_status(config.runtime_root)
    if ready["dispatcher_ready"]:
        return ready
    if (config.runtime_root / "cleanup-unconfirmed.json").exists():
        raise RuntimeError("Process cleanup is unconfirmed; inspect the runtime before starting")
    config.runtime_root.mkdir(parents=True, exist_ok=True)
    (config.runtime_root / "dispatcher.stop").unlink(missing_ok=True)
    token = uuid.uuid4().hex
    with (config.runtime_root / "dispatcher.log").open("ab") as log:
        process = subprocess.Popen([sys.executable, "-B", "-m", "fodex_trylo.worker", str(config.path), "--persistent", "--launcher-token", token],
                                   stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                                   creationflags=flags, start_new_session=os.name != "nt")
    deadline = time.monotonic() + startup_timeout_s
    while time.monotonic() < deadline:
        ready = dispatcher_status(config.runtime_root)
        if ready["dispatcher_ready"]:
            record = json.loads((config.runtime_root / "dispatcher.json").read_text(encoding="utf-8"))
            if record.get("launcher_token") != token:
                # A concurrent launcher won the runtime lock; our waiting helper has no task ownership.
                process.terminate()
                process.wait(timeout=5)
            return ready
        if process.poll() is not None:
            raise RuntimeError("Dispatcher exited during startup; inspect local dispatcher.log")
        time.sleep(0.05)
    process.terminate()
    process.wait(timeout=5)
    raise RuntimeError("Dispatcher startup was not confirmed")
