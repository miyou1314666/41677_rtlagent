"""Persistent dispatcher is started outside MCP's kill-on-close Windows Job Object."""
from __future__ import annotations

import json
import os
from pathlib import Path
import sys
import time

import anyio
import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from fodex_trylo.config import Config
from fodex_trylo.dispatcher_process import dispatcher_status, process_alive, start_dispatcher
from fodex_trylo.service import Service


def stop_owned_dispatcher(config: Config, pid: int):
    (config.runtime_root / "dispatcher.stop").write_text("test cleanup", encoding="utf-8")
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline and process_alive(pid):
        time.sleep(0.05)
    assert not process_alive(pid), "The test's own dispatcher did not stop"


def make_config(tmp_path):
    path = tmp_path / "mock.json"
    path.write_text(json.dumps({"backend": "mock", "runtime_root": "runtime"}), encoding="utf-8")
    return Config.load(path)


def test_job_owned_service_queues_without_spawning_child(tmp_path, monkeypatch):
    config = make_config(tmp_path)
    monkeypatch.setattr("fodex_trylo.service.can_spawn_independently", lambda: False)
    monkeypatch.setattr("fodex_trylo.service.spawn_ephemeral", lambda *args: pytest.fail("Spawned Job-owned worker"))
    result = Service(config).submit("mock only", "job-contained", deadline_s=30)
    assert result["status"] == "queued"
    assert result["dispatcher_ready"] is False
    assert "independent terminal" in result["dispatcher_note"]
    assert not (config.runtime_root / result["job_id"] / "output").exists()


def test_independent_dispatcher_survives_mcp_session_close(tmp_path):
    config = make_config(tmp_path)
    daemon = start_dispatcher(config)
    pid = daemon["dispatcher_pid"]
    record = json.loads((config.runtime_root / "dispatcher.json").read_text(encoding="utf-8"))

    async def submit_and_close():
        parameters = StdioServerParameters(command=sys.executable, args=[
            "-B", "-m", "fodex_trylo.commands.app", "serve", "--config", str(config.path)],
            env={**os.environ})
        async with stdio_client(parameters) as streams:
            async with ClientSession(*streams) as session:
                await session.initialize()
                reply = await session.call_tool("fodex_submit", {
                    "prompt": "transport fixture only", "nonce": "close-immediately", "deadline_s": 30})
                assert not reply.isError
                result = reply.structuredContent
                assert result["dispatcher_ready"] is True
                assert result["dispatcher_pid"] == pid
                return result["job_id"]

    async def query_in_new_session(identifier):
        parameters = StdioServerParameters(command=sys.executable, args=[
            "-B", "-m", "fodex_trylo.commands.app", "serve", "--config", str(config.path)],
            env={**os.environ})
        async with stdio_client(parameters) as streams:
            async with ClientSession(*streams) as session:
                await session.initialize()
                for _ in range(100):
                    reply = await session.call_tool("fodex_status", {"job_id": identifier})
                    result = reply.structuredContent
                    if result["status"] not in ("queued", "running"):
                        assert result["status"] == "completed"
                        assert result["mock"] is True
                        assert "MOCK ONLY" in result["solution"]
                        assert result["official_level"] is None
                        assert result["dispatcher_pid"] == pid
                        return
                    await anyio.sleep(0.05)
                pytest.fail("Mock task failed to finish after MCP reconnect")

    try:
        assert record["mcp_owned"] is False
        identifier = anyio.run(submit_and_close)
        assert process_alive(pid)
        health = dispatcher_status(config.runtime_root)
        assert health["dispatcher_ready"] is True, {
            "health": health, "now": time.time(),
            "heartbeat": (config.runtime_root / "dispatcher.json").read_text(encoding="utf-8"),
        }
        anyio.run(query_in_new_session, identifier)
        assert process_alive(pid)
    finally:
        stop_owned_dispatcher(config, pid)


def test_persistent_dispatcher_recovers_durably_queued_mock_request(tmp_path, monkeypatch):
    config = make_config(tmp_path)
    with monkeypatch.context() as context:
        context.setattr("fodex_trylo.service.can_spawn_independently", lambda: False)
        result = Service(config).submit("fixture", "queued-before-start", deadline_s=30)
    assert result["status"] == "queued"
    daemon = start_dispatcher(config)
    try:
        until = time.monotonic() + 10
        service = Service(config)
        while time.monotonic() < until:
            actual = service.status(result["job_id"])
            if actual["status"] == "completed":
                assert actual["candidate_available"] is True
                assert actual["mock"] is True
                return
            time.sleep(0.05)
        pytest.fail("Queued mock request was not processed")
    finally:
        stop_owned_dispatcher(config, daemon["dispatcher_pid"])


def test_interrupted_running_job_blocks_restart_without_reexecution(tmp_path, monkeypatch, caplog):
    from fodex_trylo.store import Store
    from fodex_trylo.worker import dispatch
    config = make_config(tmp_path)
    monkeypatch.setattr("fodex_trylo.service.can_spawn_independently", lambda: False)
    service = Service(config)
    interrupted = service.submit("fixture", "interrupted", deadline_s=30)
    queued = service.submit("fixture", "queued", deadline_s=30)
    store = Store(config.runtime_root)
    store.update(interrupted["job_id"], "running")
    monkeypatch.setattr("fodex_trylo.backend.run", lambda *args: pytest.fail("Executed with an unconfirmed earlier process"))
    dispatch(config, persistent=True)
    assert store.get(interrupted["job_id"])["status"] == "running"
    assert store.get(queued["job_id"])["status"] == "queued"
    assert not (config.runtime_root / "dispatcher.json").exists()
    assert "interrupted running task" in caplog.text
