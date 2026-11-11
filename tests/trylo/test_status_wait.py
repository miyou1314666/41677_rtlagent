import asyncio

import pytest

from fodex_trylo.service import Service


def fake_service(monkeypatch, states):
    service = object.__new__(Service)
    calls = []
    def status(job_id):
        calls.append(job_id)
        return dict(states[min(len(calls) - 1, len(states) - 1)])
    monkeypatch.setattr(service, "status", status)
    return service, calls


@pytest.mark.parametrize("state", ["completed", "failed", "timed_out"])
def test_terminal_returns_immediately(monkeypatch, state):
    service, calls = fake_service(monkeypatch, [{"status": state, "solution": "original"}])
    result = asyncio.run(service.wait_status("existing"))
    assert result["terminal"] is True
    assert result["solution"] == "original"
    assert result["next_action"] == "display_result"
    assert calls == ["existing"]
    assert "polling_note" not in result
    assert "keep waiting" not in result["message"]


def test_wait_observes_same_job_completion(monkeypatch):
    service, calls = fake_service(monkeypatch, [
        {"status": "running", "dispatcher_ready": True},
        {"status": "completed", "solution": "RTL"},
    ])
    result = asyncio.run(service.wait_status("same", 2))
    assert result["terminal"] is True
    assert calls == ["same", "same"]


def test_wait_expiry_is_not_job_timeout(monkeypatch):
    service, _ = fake_service(monkeypatch, [{"status": "running", "dispatcher_ready": True}])
    result = asyncio.run(service.wait_status("same", 1))
    assert result["status"] == "running"
    assert result["terminal"] is False
    assert result["next_action"] == "call_fodex_status_again"


def test_dispatcher_unavailable_returns_without_wait(monkeypatch):
    service, calls = fake_service(monkeypatch, [{"status": "queued", "dispatcher_ready": False}])
    result = asyncio.run(service.wait_status("same"))
    assert result["next_action"] == "check_dispatcher"
    assert calls == ["same"]


@pytest.mark.parametrize("value", [-1, 26, True, 0.5])
def test_invalid_wait_does_not_query(monkeypatch, value):
    service, calls = fake_service(monkeypatch, [])
    with pytest.raises(ValueError):
        asyncio.run(service.wait_status("same", value))
    assert calls == []


def test_cancelled_wait_leaves_job_untouched(monkeypatch):
    service, calls = fake_service(monkeypatch, [{"status": "running", "dispatcher_ready": True}])
    async def scenario():
        task = asyncio.create_task(service.wait_status("same"))
        await asyncio.sleep(0.05)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        return await service.wait_status("same", 0)
    result = asyncio.run(scenario())
    assert result["status"] == "running"
    assert set(calls) == {"same"}


def test_wait_includes_archive_completion(monkeypatch):
    service, calls = fake_service(monkeypatch, [
        {"status": "completed", "publication_status": "pending", "dispatcher_ready": True},
        {"status": "completed", "publication_status": "published", "results_directory": "archive"},
    ])
    result = asyncio.run(service.wait_status("same", 2))
    assert result["results_directory"] == "archive"
    assert len(calls) == 2


def test_pending_archive_does_not_hide_solution_on_immediate_query(monkeypatch):
    service, _ = fake_service(monkeypatch, [{"status": "completed", "publication_status": "pending", "solution": "RTL"}])
    result = asyncio.run(service.wait_status("same", 0))
    assert result["solution"] == "RTL"
    assert result["terminal"] is True


def test_progress_ignores_partial_line_and_private_fields(tmp_path):
    from fodex_trylo.outcome import read_progress
    output = tmp_path / "output"
    output.mkdir()
    (output / "trace.jsonl").write_text(
        '{"seq": 4, "ts": 123, "tool":"model", "event":"started", "prompt":"PRIVATE", "response":"PRIVATE"}\n'
        '{"seq": 5', encoding="utf-8")
    assert read_progress(tmp_path) == {"sequence": 4, "event_epoch": 123, "tool": "model", "event": "started"}
    assert read_progress(tmp_path / "missing") == {}


def test_progress_reads_bounded_tail(tmp_path):
    from fodex_trylo.outcome import read_progress
    output = tmp_path / "output"
    output.mkdir()
    (output / "trace.jsonl").write_bytes(b'x' * 100000 + b'\n{"seq":9,"tool":"vivado","event":"result"}\n')
    assert read_progress(tmp_path)["sequence"] == 9


def test_real_status_times_and_saved_code_during_publication(tmp_path):
    import json
    from fodex_trylo.config import Config
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"backend":"mock", "runtime_root":"runtime"}), encoding="utf-8")
    service = Service(Config.load(path))
    row, _ = service.store.admit("test", "p", "", 30, "mock", service.config.snapshot())
    result = service.status(row["id"])
    assert 0 <= result["elapsed_since_submission_s"] < 5
    assert 0 < result["remaining_task_budget_s"] <= 30
    assert result["last_engine_event"] == {}
    output = service.config.runtime_root / row["id"] / "output"
    output.mkdir(exist_ok=True)
    (output / "solution.v").write_text("module TopModule; endmodule", encoding="utf-8")
    service.store.update(row["id"], "completed")
    result = service.status(row["id"])
    assert result["publication_status"] == "pending"
    assert result["solution_path"] == str(output / "solution.v")
    assert "already saved" in result["delivery_note"]
