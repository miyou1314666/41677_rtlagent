"""Durable job admission; SQLite gives concurrent MCP processes one nonce owner."""
from __future__ import annotations

from contextlib import contextmanager
import hashlib
import json
from pathlib import Path
import sqlite3
import time
import uuid

from fodex_trylo.workspace import JobWorkspace


class Store:
    def __init__(self, root: Path):
        self.root = root
        root.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("""CREATE TABLE IF NOT EXISTS jobs (
                id TEXT PRIMARY KEY, nonce TEXT UNIQUE NOT NULL, fingerprint TEXT NOT NULL,
                status TEXT NOT NULL, created REAL NOT NULL, deadline REAL NOT NULL,
                error TEXT, backend TEXT NOT NULL)""")
            fields = {row["name"] for row in db.execute("PRAGMA table_info(jobs)")}
            for name, definition in (("title", "TEXT NOT NULL DEFAULT ''"),
                                     ("result_dir", "TEXT"), ("result_error", "TEXT")):
                if name not in fields:
                    db.execute(f"ALTER TABLE jobs ADD COLUMN {name} {definition}")

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.root / "jobs.sqlite3", timeout=30)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    def admit(self, nonce: str, prompt: str, interface: str, deadline_s: int, backend: str,
              configuration: dict, title: str = ""):
        # Output location and human labels are publication metadata, not solving controls.
        controls = {key: value for key, value in configuration.items() if key not in ("results_root", "auto_setup")}
        content = {"prompt": prompt, "interface": interface, "deadline_s": deadline_s,
                   "backend": backend, "configuration": controls}
        fingerprint = hashlib.sha256(json.dumps(content, sort_keys=True).encode()).hexdigest()
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT rowid AS sequence, * FROM jobs WHERE nonce=?", (nonce,)).fetchone()
            if row:
                if row["fingerprint"] != fingerprint:
                    raise ValueError("nonce already belongs to a different request")
                return dict(row), False
            identifier, now = uuid.uuid4().hex, time.time()
            folder = self.root / identifier
            JobWorkspace(folder).prepare(prompt, interface, configuration)
            db.execute("""INSERT INTO jobs (id, nonce, fingerprint, status, created, deadline, error, backend, title)
                          VALUES (?, ?, ?, 'queued', ?, ?, NULL, ?, ?)""",
                       (identifier, nonce, fingerprint, now, now + deadline_s, backend, title))
            return dict(db.execute("SELECT rowid AS sequence, * FROM jobs WHERE id=?", (identifier,)).fetchone()), True

    def get(self, identifier: str):
        if len(identifier) != 32 or any(c not in "0123456789abcdef" for c in identifier):
            raise ValueError("Invalid job_id")
        with self.connect() as db:
            row = db.execute("SELECT rowid AS sequence, * FROM jobs WHERE id=?", (identifier,)).fetchone()
        if row is None:
            raise ValueError("Unknown job_id")
        return dict(row)

    def update(self, identifier: str, status: str, error: str | None = None):
        with self.connect() as db:
            db.execute("UPDATE jobs SET status=?, error=? WHERE id=?", (status, error, identifier))

    def list_jobs(self):
        with self.connect() as db:
            return [dict(row) for row in db.execute("SELECT rowid AS sequence, * FROM jobs ORDER BY created")]

    def record_publication(self, identifier: str, directory: Path | None, error: str | None = None):
        with self.connect() as db:
            # A failed concurrent attempt must not clear another publisher's success.
            db.execute("UPDATE jobs SET result_dir=COALESCE(?, result_dir), result_error=? WHERE id=?",
                       (str(directory) if directory else None, error, identifier))

    def set_title(self, identifier: str, title: str):
        with self.connect() as db:
            db.execute("UPDATE jobs SET title=? WHERE id=? AND result_dir IS NULL", (title, identifier))

    def next_queued(self):
        with self.connect() as db:
            row = db.execute("SELECT id FROM jobs WHERE status='queued' ORDER BY created LIMIT 1").fetchone()
        return row[0] if row else None
