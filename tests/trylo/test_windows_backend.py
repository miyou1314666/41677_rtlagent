"""Actual Windows process trees with a synthetic engine; no models or EDA."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

import pytest

from fodex_trylo import backend
from fodex_trylo.config import Config
from fodex_trylo.dispatcher_process import process_alive
from fodex_trylo.workspace import JobWorkspace

pytestmark = pytest.mark.skipif(os.name != "nt", reason="Actual Windows process containment")


def make_job(tmp_path, mode="exit"):
    engine = tmp_path / "引擎 with spaces"
    (engine / "agent").mkdir(parents=True)
    (engine / "agent/__init__.py").write_text("")
    shutil.copyfile(Path(__file__).parent / "fixtures/engine_main.py", engine / "agent/main.py")
    vivado = tmp_path / "synthetic tools/bin"
    vivado.mkdir(parents=True)
    for tool in ("vivado", "xvlog", "xelab", "xsim"):
        (vivado / (tool + ".bat")).write_text("@exit /b 99\n")
    path = tmp_path / "windows.json"
    path.write_text(json.dumps({"backend": "windows", "runtime_root": "runtime",
                                "results_root": "results", "fodex_root": str(engine),
                                "engine_python": sys.executable, "vivado_root": str(vivado.parent),
                                "environment": {"LLM_BASE_URL": "http://127.0.0.1:1/v1", "MODEL_NAME": "fixture"}}))
    config = Config.load(path)
    folder = config.runtime_root / ("a" * 32)
    JobWorkspace(folder).prepare(mode, "", config.snapshot())
    return config, folder


def wait_pids(folder, timeout=8):
    until = time.monotonic() + timeout
    while time.monotonic() < until:
        try:
            return json.loads((folder / "output/pids.json").read_text())
        except (OSError, ValueError):
            time.sleep(0.02)
    pytest.fail("Synthetic engine did not start")


def assert_gone(pids):
    until = time.monotonic() + 5
    while time.monotonic() < until:
        if not any(process_alive(pid) for pid in pids.values()):
            return
        time.sleep(0.02)
    pytest.fail(f"Live descendants remain: {pids}")


def test_cli_runs_native_and_cleans_remaining_child_after_normal_exit(tmp_path):
    config, folder = make_job(tmp_path)
    assert backend.run(config, folder, 10) == 0
    pids = wait_pids(folder)
    assert_gone(pids)
    observed = json.loads((folder / "output/observed.json").read_text())
    assert observed["backend"] == "native"
    assert observed["bytecode_disabled"] is True
    assert Path(observed["review"]) == folder / "experience-review"
    assert Path(observed["scratch"]) == folder / "scratch"
    assert not list(config.fodex_root.rglob("__pycache__"))
    assert json.loads((folder / "supervision.json").read_text())["windows_cleanup"] == "confirmed"


def test_deadline_kills_engine_and_its_actual_descendant(tmp_path):
    config, folder = make_job(tmp_path, "wait")
    started = time.monotonic()
    # The deadline includes Python startup. Allow the fixture to create the child
    # before timeout, including on hosts busy installing/checking dependencies.
    assert backend.run(config, folder, 8) == 124
    assert time.monotonic() - started < 14
    assert_gone(wait_pids(folder))
    record = json.loads((folder / "supervision.json").read_text())
    assert record["stop_reason"] == "deadline"
    assert record["windows_cleanup"] == "confirmed"


def test_cancellation_kills_the_same_job_without_resubmission(tmp_path):
    config, folder = make_job(tmp_path, "wait")
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(backend.run, config, folder, 30)
        pids = wait_pids(folder)
        (folder / "cancel.request").write_text("user")
        assert future.result(timeout=8) == 124
    assert_gone(pids)
    assert json.loads((folder / "supervision.json").read_text())["stop_reason"] == "cancelled"


def test_owner_exit_closes_job_and_kills_engine_and_descendant(tmp_path):
    config, folder = make_job(tmp_path, "wait")
    code = ("from pathlib import Path; from fodex_trylo.config import Config; "
            "from fodex_trylo.backend import run; import sys; "
            "run(Config.load(Path(sys.argv[1])), Path(sys.argv[2]), 60)")
    owner = subprocess.Popen([sys.executable, "-B", "-c", code, str(config.path), str(folder)],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    pids = {}
    try:
        pids = wait_pids(folder)
        owner.kill()
        owner.wait(timeout=5)
        assert_gone(pids)
    finally:
        if owner.poll() is None:
            owner.kill()
            owner.wait(timeout=5)


def test_expired_task_never_starts_engine(tmp_path):
    config, folder = make_job(tmp_path)
    assert backend.run(config, folder, 10, deadline_epoch=time.time() - 1) == 124
    assert not (folder / "output").exists()


def test_mcp_runs_windows_cli_and_returns_unchanged_synthetic_source(tmp_path):
    import anyio
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client
    from fodex_trylo.dispatcher_process import start_dispatcher
    config, _ = make_job(tmp_path)
    dispatcher = start_dispatcher(config)

    async def scenario():
        params = StdioServerParameters(command=sys.executable, args=[
            "-B", "-m", "fodex_trylo.commands.app", "serve", "--config", str(config.path)],
            env={**os.environ})
        async with stdio_client(params) as streams:
            async with ClientSession(*streams) as session:
                await session.initialize()
                tools = await session.list_tools()
                assert {tool.name for tool in tools.tools} == {"fodex_health", "fodex_submit", "fodex_status"}
                reply = await session.call_tool("fodex_submit", {
                    "prompt": "exit", "nonce": "windows-cli-fixture", "deadline_s": 30})
                assert not reply.isError
                job_id = reply.structuredContent["job_id"]
                until = time.monotonic() + 30
                while time.monotonic() < until:
                    status = await session.call_tool("fodex_status", {"job_id": job_id, "wait_seconds": 3})
                    assert not status.isError
                    data = status.structuredContent
                    if data["terminal"] and (data["status"] != "completed" or data.get("publication_status") == "published"):
                        break
                    # A status call can return immediately during a heartbeat replacement.
                    # Bound by real time, rather than exhausting ten calls in under a second.
                    await anyio.sleep(0.05)
                assert data["status"] == "completed", data
                assert data["backend"] == "windows"
                assert data["official_level"] is None
                assert data["functional_correctness"] == "not_verified"
                job = config.runtime_root / job_id
                assert data["solution"] == (job / "output/solution.v").read_text(encoding="utf-8")
                assert "SYNTHETIC PROCESS FIXTURE" in data["solution"]
                assert data["results_directory"] is not None
                assert (job / "input/prompt.txt").read_bytes() == b"exit"
                assert_gone(wait_pids(job))
                again = await session.call_tool("fodex_submit", {
                    "prompt": "exit", "nonce": "windows-cli-fixture", "deadline_s": 30})
                assert again.structuredContent["job_id"] == job_id
    try:
        anyio.run(scenario)
    finally:
        (config.runtime_root / "dispatcher.stop").write_text("test cleanup")
        until = time.monotonic() + 8
        while process_alive(dispatcher["dispatcher_pid"]) and time.monotonic() < until:
            time.sleep(0.05)
        assert not process_alive(dispatcher["dispatcher_pid"])
