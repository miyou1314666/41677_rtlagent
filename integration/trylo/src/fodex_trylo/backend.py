"""Connector-owned execution policy; invoke the unchanged Fodex CLI."""
from __future__ import annotations

import json
import os
from pathlib import Path
import time

from fodex_trylo.config import Config
from fodex_trylo.workspace import JobWorkspace

CLEANUP_UNCONFIRMED = 125


def engine_command(config: Config, folder: Path) -> list[str]:
    workspace = JobWorkspace(folder)
    return [config.engine_python, "-B", "-m", "agent.main", "--input", str(workspace.input),
            "--output", str(workspace.output), "--experience-review-root", str(workspace.review)]


def engine_environment(config: Config, folder: Path, deadline_epoch: float) -> dict[str, str]:
    remaining = max(0, deadline_epoch - time.time())
    env = {**os.environ, **config.environment,
           "PYTHONDONTWRITEBYTECODE": "1", "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8",
           "FODEX_VIVADO_BACKEND": "native", "FODEX_VIVADO_ROOT": config.vivado_root,
           "AGENT_DEADLINE_S": str(remaining),
           "FODEX_HARD_DEADLINE_MONOTONIC": str(time.monotonic() + remaining),
           "EDA_TMP": str(folder / "scratch"), "TMP": str(folder / "scratch"),
           "TEMP": str(folder / "scratch"), "FODEX_EXPERIENCE_REVIEW_ROOT": str(folder / "experience-review")}
    # Parent shells may run another engine/environment; they cannot redirect this CLI's imports.
    for name in ("PYTHONPATH", "PYTHONHOME", "FODEX_OFFICIAL_RUN", "FODEX_MANAGED_PROCESS_GROUP",
                 "FODEX_WINDOWS_PYTHON", "FODEX_WINDOWS_VIVADO_ROOT"):
        env.pop(name, None)
    # Credentials, if needed, are inherited from the launching terminal, never serialized.
    return env


def record(folder: Path, **values):
    temporary = folder / "supervision.tmp"
    temporary.write_text(json.dumps(values, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(folder / "supervision.json")


def run(config: Config, folder: Path, seconds: int, deadline_epoch: float | None = None) -> int:
    deadline = time.time() + seconds if deadline_epoch is None else deadline_epoch
    monotonic_deadline = time.monotonic() + max(0, min(seconds, deadline - time.time()))
    if deadline <= time.time() or (folder / "cancel.request").exists():
        return 124
    workspace = JobWorkspace(folder)
    workspace.output.mkdir(exist_ok=True)
    if config.backend == "mock":
        workspace.solution.write_text(
            "// MOCK ONLY: transport demo, not a solution to the submitted requirement.\n"
            "module TopModule(input wire a, output wire y);\nassign y = a;\nendmodule\n", encoding="utf-8")
        workspace.report.write_text(json.dumps({"mock": True, "stop_reason": "mock_transport_demo",
                                               "official_level": None, "verification": "not_run"}), encoding="utf-8")
        return 0
    from fodex_trylo.windows_process import WindowsJob
    (folder / "scratch").mkdir(exist_ok=True)
    result, cleanup = 125, False
    error_type = None
    stop_reason = "process_exited"
    started = False
    pid = None
    try:
        with WindowsJob() as job, (folder / "process.log").open("wb") as log:
            try:
                # Use the queued deadline, not a new per-process allowance.
                environment = engine_environment(config, folder, deadline)
                if time.monotonic() >= monotonic_deadline:
                    result = 124
                    stop_reason = "deadline_before_start"
                else:
                    job.launch(engine_command(config, folder), cwd=config.fodex_root,
                               environment=environment, log=log)
                    started, pid = True, job.pid
                    while True:
                        result = job.poll()
                        if result is not None:
                            break
                        cancelled = (folder / "cancel.request").exists()
                        if time.monotonic() >= monotonic_deadline or cancelled:
                            result = 124
                            stop_reason = "cancelled" if cancelled else "deadline"
                            break
                        time.sleep(min(0.05, max(0, monotonic_deadline - time.monotonic())))
            finally:
                # Close-of-owner also kills this job if dispatch is terminated unexpectedly.
                cleanup = job.stop()
    except OSError as error:
        error_type = type(error).__name__
        result = 1
        stop_reason = "execution_error"
    finally:
        record(folder, backend="windows", agent_started=started, pid=pid, return_code=result,
               deadline_epoch=deadline, stop_reason=stop_reason, error_type=error_type,
               windows_cleanup="confirmed" if cleanup else "unconfirmed")
        if not cleanup:
            (folder.parent / "cleanup-unconfirmed.json").write_text(json.dumps({
                "job_id": folder.name, "backend": "windows", "reason": "cleanup_not_confirmed",
                "pid": pid}), encoding="utf-8")
    return result if cleanup else CLEANUP_UNCONFIRMED
