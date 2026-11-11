"""One serialized dispatcher per runtime root, independent of MCP session lifetime."""
from __future__ import annotations

import os
from pathlib import Path
import sys
import json
import threading
import time
import logging
from logging.handlers import RotatingFileHandler

from fodex_trylo import backend
from fodex_trylo.config import Config
from fodex_trylo.store import Store
from fodex_trylo.locking import file_lock
from fodex_trylo.publication import publish_result
from fodex_trylo.workspace import JobWorkspace

logger = logging.getLogger(__name__)


def dispatcher_lock(root: Path):
    return file_lock(root / "dispatcher.lock")


def dispatch(config: Config, *, persistent: bool = False, launcher_token: str | None = None):
    store = Store(config.runtime_root)
    with dispatcher_lock(config.runtime_root) as acquired:
        if not acquired:
            return
        if (config.runtime_root / "cleanup-unconfirmed.json").exists():
            logger.error("dispatcher blocked: process cleanup is unconfirmed")
            return
        if any(row["status"] == "running" for row in store.list_jobs()):
            logger.error("dispatcher blocked: interrupted running task requires process inspection; no task retried")
            return
        heartbeat_stop = threading.Event()
        from fodex_trylo.dispatcher_process import in_windows_job
        windows_job_owned = in_windows_job()
        logger.info("dispatcher started pid=%s persistent=%s windows_job_owned=%s", os.getpid(), persistent, windows_job_owned)

        def heartbeat():
            while not heartbeat_stop.is_set():
                record = {"pid": os.getpid(), "heartbeat_epoch": time.time(), "windows_job_owned": windows_job_owned,
                          "mcp_owned": os.environ.get("FODEX_TRYLO_MCP_SESSION") == "1", "launcher_token": launcher_token}
                temporary = config.runtime_root / f"dispatcher-{os.getpid()}.tmp"
                try:
                    temporary.write_text(json.dumps(record), encoding="utf-8")
                    temporary.replace(config.runtime_root / "dispatcher.json")
                except OSError:
                    pass
                heartbeat_stop.wait(0.5)

        if persistent:
            heartbeat_thread = threading.Thread(target=heartbeat, daemon=True)
            heartbeat_thread.start()
        try:
            dispatch_locked(config, store, persistent=persistent)
        finally:
            logger.info("dispatcher stopping pid=%s", os.getpid())
            if persistent:
                heartbeat_stop.set()
                heartbeat_thread.join(timeout=2)
                try:
                    record = json.loads((config.runtime_root / "dispatcher.json").read_text(encoding="utf-8"))
                    if record.get("pid") == os.getpid():
                        (config.runtime_root / "dispatcher.json").unlink(missing_ok=True)
                except (OSError, ValueError):
                    pass


def dispatch_locked(config: Config, store: Store, *, persistent: bool):
    idle_since = time.monotonic()
    while persistent or time.monotonic() - idle_since < 2:
        if (config.runtime_root / "cleanup-unconfirmed.json").exists():
            logger.error("dispatcher blocked: process cleanup is unconfirmed")
            return
        if persistent and (config.runtime_root / "dispatcher.stop").exists():
            logger.info("dispatcher stop requested")
            return
        identifier = store.next_queued()
        if identifier is None:
            time.sleep(0.05)
            continue
        idle_since = time.monotonic()
        row = store.get(identifier)
        remaining = int(row["deadline"] - time.time())
        if remaining < 2:
            store.update(identifier, "timed_out", "Deadline expired while queued")
            publish_result(config, store, identifier)
            continue
        store.update(identifier, "running")
        job_config = config
        result = None
        try:
            job_config = Config.load(JobWorkspace(config.runtime_root / identifier).config_file)
            result = backend.run(job_config, config.runtime_root / identifier, remaining, row["deadline"])
            status = "completed" if result == 0 else "timed_out" if result == 124 else "failed"
            error = ("Windows cleanup unconfirmed; this runtime is paused pending a process check"
                     if result == backend.CLEANUP_UNCONFIRMED else
                     None if result == 0 else f"Backend exit code {result}; inspect local process.log")
            store.update(identifier, status, error)
        except Exception as error:
            store.update(identifier, "failed", f"{type(error).__name__}; inspect backend configuration")
        # Delivery I/O is a separate phase, outside the execution failure handler.
        publish_result(job_config, store, identifier)
        if result == backend.CLEANUP_UNCONFIRMED:
            return


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("config", type=Path)
    parser.add_argument("--persistent", action="store_true")
    parser.add_argument("--launcher-token")
    arguments = parser.parse_args()
    config = Config.load(arguments.config)
    config.runtime_root.mkdir(parents=True, exist_ok=True)
    handler = RotatingFileHandler(config.runtime_root / "worker-lifecycle.log", maxBytes=1_000_000,
                                  backupCount=3, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    try:
        dispatch(config, persistent=arguments.persistent, launcher_token=arguments.launcher_token)
    except BaseException as error:
        logger.error("dispatcher exited unexpectedly pid=%s exception=%s", os.getpid(), type(error).__name__)
        raise
