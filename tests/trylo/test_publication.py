"""Application integration checks with synthetic tasks, no model or EDA dependencies."""
from dataclasses import replace
import hashlib
import json
from pathlib import Path
import sqlite3
import time

import pytest
from typer.testing import CliRunner

from fodex_trylo.commands.app import app
from fodex_trylo.config import Config
from fodex_trylo.service import Service
from fodex_trylo.store import Store
from fodex_trylo.worker import dispatch


@pytest.fixture
def config(tmp_path):
    path = tmp_path / "mock.json"
    path.write_text(json.dumps({"backend": "mock", "runtime_root": "runtime",
                                "results_root": "deliveries"}), encoding="utf-8")
    return Config.load(path)


def admit(config, nonce="task", title="独立任务"):
    service = Service(config)
    row, _ = service.store.admit(nonce, "synthetic requirement", "", 30, "mock", config.snapshot(), title)
    return service, row


def test_legacy_schema_and_nonce_survive_delivery_settings(config):
    config.runtime_root.mkdir()
    old = config.snapshot()
    old.pop("results_root")
    old.pop("auto_setup", None)
    content = {"prompt": "legacy", "interface": "", "deadline_s": 30,
               "backend": "mock", "configuration": old}
    fingerprint = hashlib.sha256(json.dumps(content, sort_keys=True).encode()).hexdigest()
    identifier = "a" * 32
    with sqlite3.connect(config.runtime_root / "jobs.sqlite3") as db:
        db.execute("CREATE TABLE jobs (id TEXT PRIMARY KEY, nonce TEXT UNIQUE NOT NULL, fingerprint TEXT NOT NULL, "
                   "status TEXT NOT NULL, created REAL NOT NULL, deadline REAL NOT NULL, error TEXT, backend TEXT NOT NULL)")
        db.execute("INSERT INTO jobs VALUES (?, ?, ?, 'completed', ?, ?, NULL, 'mock')",
                   (identifier, "old", fingerprint, time.time(), time.time() + 30))
    store = Store(config.runtime_root)
    changed = replace(config, results_root=config.results_root / "new").snapshot()
    row, created = store.admit("old", "legacy", "", 30, "mock", changed, "新显示名")
    assert not created and row["id"] == identifier
    assert row["sequence"] == 1 and row["title"] == ""
    assert row["result_dir"] is None and row["result_error"] is None
    assert row["fingerprint"] == fingerprint
    assert not (config.runtime_root / identifier).exists()
    with pytest.raises(ValueError, match="different request"):
        store.admit("old", "changed requirement", "", 30, "mock", changed)


@pytest.mark.parametrize("code,status", [(0, "completed"), (7, "failed"), (124, "timed_out")])
def test_all_backend_terminal_results_are_published(config, monkeypatch, code, status):
    service, row = admit(config)
    monkeypatch.setattr("fodex_trylo.worker.backend.run", lambda *args: code)
    dispatch(config)
    result = service.status(row["id"])
    assert result["status"] == status
    assert result["publication_status"] == "published"
    directory = Path(result["results_directory"])
    assert directory.parent == config.results_root
    assert (directory / "data/input/prompt.txt").read_text(encoding="utf-8") == "synthetic requirement"
    assert result["functional_correctness"] == "not_verified"


@pytest.mark.parametrize("kind", ["expired", "backend_exception", "launch_failure"])
def test_nonstandard_terminal_paths_publish_without_execution_retry(config, monkeypatch, kind):
    calls = []
    def unavailable(*args):
        calls.append(1)
        raise OSError("synthetic launch failure")
    monkeypatch.setattr("fodex_trylo.worker.backend.run", unavailable)
    if kind == "launch_failure":
        monkeypatch.setattr("fodex_trylo.service.can_spawn_independently", lambda: True)
        monkeypatch.setattr("fodex_trylo.service.spawn_ephemeral", unavailable)
        service = Service(config)
        result = service.submit("synthetic requirement", "task", title="启动失败")
    else:
        service, row = admit(config)
        if kind == "expired":
            with service.store.connect() as db:
                db.execute("UPDATE jobs SET deadline=?", (time.time() - 1,))
        dispatch(config)
        result = service.status(row["id"])
    assert result["status"] == ("timed_out" if kind == "expired" else "failed")
    assert result["publication_status"] == "published"
    assert len(calls) == (0 if kind == "expired" else 1)


def test_failed_publication_preserves_execution_and_retries_only_delivery(config, monkeypatch):
    service, row = admit(config)
    calls = []
    monkeypatch.setattr("fodex_trylo.worker.backend.run", lambda *args: calls.append(1) or 0)
    config.results_root.mkdir()
    (config.results_root / "README.md").write_text("user notes", encoding="utf-8")
    dispatch(config)
    result = service.status(row["id"])
    assert result["status"] == "completed" and result["error"] is None
    assert result["publication_status"] == "failed" and "FileExistsError" in result["result_error"]
    (config.results_root / "README.md").rename(config.results_root / "user-notes.md")
    restored = service.publish(row["id"])
    assert restored["status"] == "completed" and restored["publication_status"] == "published"
    assert restored["result_error"] is None and calls == [1]
    assert (config.results_root / "user-notes.md").read_text() == "user notes"


def test_results_cli_and_display_title_are_stable(config):
    service, row = admit(config)
    service.store.update(row["id"], "failed", "synthetic failure")
    runner = CliRunner()
    published = runner.invoke(app, ["results", "publish", row["id"], "--title", "历史任务", "--config", str(config.path)])
    assert published.exit_code == 0, published.output
    status = json.loads(published.output)
    assert "历史任务" in status["results_directory"]
    listed = runner.invoke(app, ["results", "list", "--config", str(config.path)])
    assert listed.exit_code == 0
    assert json.loads(listed.output)[0]["title"] == "历史任务"
    assert runner.invoke(app, ["results", "sync", "--config", str(config.path)]).exit_code == 0
    assert runner.invoke(app, ["results", "publish", row["id"], "--title", "改名", "--config", str(config.path)]).exit_code != 0


def test_republication_error_retains_last_successful_delivery(config):
    service, row = admit(config)
    service.store.update(row["id"], "completed")
    original = service.publish(row["id"])
    (config.results_root / "README.md").write_text("user-managed index", encoding="utf-8")
    failed = service.publish(row["id"])
    assert failed["status"] == "completed" and failed["error"] is None
    assert failed["publication_status"] == "failed" and failed["result_error"]
    assert failed["results_directory"] == original["results_directory"]
    assert Path(failed["results_directory"]).is_dir()
    assert (config.results_root / "README.md").read_text() == "user-managed index"


def test_changing_delivery_default_does_not_move_an_existing_result(config):
    service, row = admit(config)
    service.store.update(row["id"], "completed")
    original = service.publish(row["id"])
    note = Path(original["results_directory"]) / "用户说明.txt"
    note.write_text("保留用户交付修改", encoding="utf-8")
    changed = replace(config, results_root=config.results_root.parent / "new-results")
    again = Service(changed).publish(row["id"])
    assert again["publication_status"] == "published"
    assert again["results_directory"] == original["results_directory"]
    assert note.read_text(encoding="utf-8") == "保留用户交付修改"
    assert not changed.results_root.exists()


def test_stale_failed_publisher_cannot_clear_concurrent_success(config, monkeypatch):
    service, row = admit(config)
    service.store.update(row["id"], "completed")
    destination = config.results_root / "published-by-another-process"
    destination.mkdir(parents=True)
    def interleave(*args):
        # This success occurs after the coordinator has read its original row.
        service.store.record_publication(row["id"], destination)
        raise OSError("synthetic competing index failure")
    monkeypatch.setattr("fodex_trylo.results.ResultPublisher.publish", interleave)
    result = service.publish(row["id"])
    assert result["status"] == "completed" and result["publication_status"] == "failed"
    assert result["results_directory"] == str(destination)
    assert "competing index failure" in result["result_error"]


def test_delivery_root_protects_original_engine(config, tmp_path):
    settings = json.loads(config.path.read_text())
    settings.update(fodex_root=str(tmp_path / "original"), results_root=str(tmp_path / "original/results"))
    config.path.write_text(json.dumps(settings), encoding="utf-8")
    with pytest.raises(ValueError, match="outside"):
        Config.load(config.path)
    assert not (tmp_path / "original").exists()
