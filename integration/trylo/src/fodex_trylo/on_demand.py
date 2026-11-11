"""Deferred MCP admission and user-owned Windows setup activation."""
from __future__ import annotations

import asyncio
from contextlib import contextmanager
import hashlib
import json
from pathlib import Path
import sqlite3
import subprocess
import time
import uuid

from fodex_trylo.setup_support import hidden_flags, state_root


def task_action(workspace: Path, python: str, action: str) -> dict:
    identity = hashlib.sha256(str(state_root(workspace)).casefold().encode("utf-8")).hexdigest()[:16]
    task_name = "FodexTrylo-Setup-" + identity
    if action == "Run":
        state_root(workspace).mkdir(parents=True, exist_ok=True)
        (state_root(workspace) / "show-setup.request").touch()
    result = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                             "-File", str(workspace / "integration/trylo/scripts/on-demand-task.ps1"),
                             "-Action", action, "-TaskName", task_name, "-Workspace", str(workspace),
                             "-Python", python], capture_output=True, text=True, encoding="utf-8",
                            errors="replace", timeout=30, creationflags=hidden_flags())
    if result.returncode:
        raise RuntimeError("按需启动任务未就绪，请运行一次 Fodex 配置入口安装或检查当前用户权限。")
    return json.loads(result.stdout)


class StartupRequests:
    def __init__(self, workspace: Path):
        self.workspace = workspace.resolve()
        self.path = state_root(workspace) / "startup.sqlite3"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS requests (
                id TEXT PRIMARY KEY, nonce TEXT UNIQUE NOT NULL, fingerprint TEXT NOT NULL,
                prompt TEXT NOT NULL, title TEXT NOT NULL, deadline_s INTEGER NOT NULL,
                state TEXT NOT NULL, job_id TEXT, created REAL NOT NULL)""")

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path, timeout=30)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    def find(self, identifier: str):
        with self.connect() as db:
            row = db.execute("SELECT * FROM requests WHERE id=?", (identifier,)).fetchone()
            return dict(row) if row else None

    def by_nonce(self, nonce: str):
        with self.connect() as db:
            row = db.execute("SELECT * FROM requests WHERE nonce=?", (nonce,)).fetchone()
            return dict(row) if row else None

    def defer(self, prompt: str, nonce: str, deadline_s: int, title: str):
        fingerprint = hashlib.sha256(json.dumps([prompt, nonce, deadline_s, title], ensure_ascii=False).encode()).hexdigest()
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM requests WHERE nonce=?", (nonce,)).fetchone()
            if row:
                if row["fingerprint"] != fingerprint:
                    raise ValueError("nonce already belongs to a different startup request")
                return dict(row), False
            identifier = uuid.uuid4().hex
            db.execute("INSERT INTO requests VALUES (?, ?, ?, ?, ?, ?, 'waiting', NULL, ?)",
                       (identifier, nonce, fingerprint, prompt, title, deadline_s, time.time()))
            return dict(db.execute("SELECT * FROM requests WHERE id=?", (identifier,)).fetchone()), True

    def cancel_waiting(self):
        with self.connect() as db:
            db.execute("UPDATE requests SET state='cancelled' WHERE state='waiting'")

    def pending_count(self):
        with self.connect() as db:
            return db.execute("SELECT COUNT(*) FROM requests WHERE state='waiting'").fetchone()[0]

    def fail(self, identifier):
        with self.connect() as db:
            db.execute("UPDATE requests SET state='unavailable' WHERE id=? AND state='waiting'", (identifier,))

    def resume(self, service):
        if not service.health().get("dispatcher_ready"):
            return
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            for row in db.execute("SELECT * FROM requests WHERE state='waiting' ORDER BY created").fetchall():
                # Recover an admission committed before a previous startup transaction was interrupted.
                with service.store.connect() as jobs:
                    existing = jobs.execute("SELECT id, created, deadline FROM jobs WHERE nonce=?", (row["nonce"],)).fetchone()
                if existing:
                    from fodex_trylo.workspace import JobWorkspace
                    workspace = JobWorkspace(service.config.runtime_root / existing["id"])
                    saved = json.loads(workspace.config_file.read_text(encoding="utf-8"))
                    if ((workspace.input / "prompt.txt").read_bytes() != row["prompt"].encode("utf-8")
                            or (workspace.input / "interface.txt").read_bytes() != b""
                            or saved.get("fodex_root") != str(self.workspace)
                            or abs(existing["deadline"] - existing["created"] - row["deadline_s"]) > 0.01):
                        raise ValueError("Existing job nonce has a different original requirement")
                    identifier = existing["id"]
                else:
                    result = service.submit(row["prompt"], row["nonce"], "", row["deadline_s"], row["title"])
                    identifier = result["job_id"]
                db.execute("UPDATE requests SET state='submitted', job_id=? WHERE id=?", (identifier, row["id"]))


class StartupCoordinator:
    def __init__(self, service):
        self.service = service
        self.requests = StartupRequests(service.config.fodex_root)

    def submit(self, prompt, nonce, deadline_s=900, title=""):
        # Validate before opening a window or recording a requirement.
        for value, maximum in ((prompt, 100000), (nonce, 512), (title, 128)):
            if not isinstance(value, str) or len(value) > maximum:
                raise ValueError("Invalid startup request")
            value.encode("utf-8")
        if not prompt.strip() or not nonce.strip() or type(deadline_s) is not int or not 2 <= deadline_s <= 3600:
            raise ValueError("Invalid startup request")
        existing = self.requests.by_nonce(nonce)
        if not existing and self.service.health().get("dispatcher_ready"):
            return self.service.submit(prompt, nonce, "", deadline_s, title)
        row, created = self.requests.defer(prompt, nonce, deadline_s, title)
        if created and not self.service.health().get("dispatcher_ready"):
            try:
                task_action(self.service.config.fodex_root, self.service.config.engine_python, "Run")
            except (OSError, RuntimeError, subprocess.SubprocessError, ValueError):
                self.requests.fail(row["id"])
        return self.status(row["id"])

    def status(self, identifier):
        self.requests.resume(self.service)
        row = self.requests.find(identifier)
        if row is None:
            raise ValueError("Unknown startup request")
        if row["state"] == "submitted":
            result = self.service.status(row["job_id"])
            return {**result, "job_id": identifier, "engine_job_id": row["job_id"], "startup_request_id": identifier}
        terminal = row["state"] != "waiting"
        return {"job_id": identifier, "startup_request_id": identifier,
                "status": "awaiting_setup" if not terminal else "startup_" + row["state"],
                "terminal": terminal, "task_not_submitted": True, "solution": "", "official_level": None,
                "functional_correctness": "not_verified", "mock": self.service.config.backend == "mock",
                "next_action": "call_fodex_status_again" if not terminal else "display_result",
                "message": ("Fodex 配置窗口已请求打开。请在窗口输入密钥并启动；原题已保留，不要重新提交。" if not terminal else
                            "已取消启动，题目未执行。" if row["state"] == "cancelled" else
                            "按需启动未就绪，请运行一次工作区的 Fodex 配置入口；题目未执行。")}

    async def wait_status(self, identifier, wait_seconds=20):
        if type(wait_seconds) is not int or not 0 <= wait_seconds <= 25:
            raise ValueError("wait_seconds must be an integer between 0 and 25")
        loop = asyncio.get_running_loop()
        until = loop.time() + wait_seconds
        while True:
            result = await asyncio.to_thread(self.status, identifier)
            if result.get("engine_job_id"):
                value = await self.service.wait_status(result["engine_job_id"], max(0, int(until - loop.time())))
                return {**value, "job_id": identifier, "engine_job_id": result["engine_job_id"], "startup_request_id": identifier}
            if result["terminal"] or loop.time() >= until:
                return result
            await asyncio.sleep(min(0.3, until - loop.time()))


class SingleSetupWindow:
    """Cooperate with the user's own setup window; never change an MCP Job Object."""
    def __init__(self, workspace):
        self.name = "Local\\FodexTrylo.Setup." + state_root(workspace).name
        self.handle = None
        self.owned = False

    def __enter__(self):
        import ctypes
        from ctypes import wintypes
        self.kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        self.kernel.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
        self.kernel.CreateMutexW.restype = wintypes.HANDLE
        self.kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        self.kernel.ReleaseMutex.argtypes = [wintypes.HANDLE]
        self.handle = self.kernel.CreateMutexW(None, True, self.name)
        if not self.handle:
            raise ctypes.WinError(ctypes.get_last_error())
        self.owned = ctypes.get_last_error() != 183
        return self.owned

    def __exit__(self, *args):
        if self.owned:
            self.kernel.ReleaseMutex(self.handle)
        if self.handle:
            self.kernel.CloseHandle(self.handle)
