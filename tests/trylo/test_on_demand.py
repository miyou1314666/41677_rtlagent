from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import time

import pytest

from fodex_trylo.config import Config
from fodex_trylo.service import Service
from fodex_trylo.on_demand import StartupCoordinator, StartupRequests, SingleSetupWindow


@pytest.fixture
def coordinator(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "user-data"))
    workspace = tmp_path / "source"
    workspace.mkdir()
    config_file = tmp_path / "mock.json"
    config_file.write_text(json.dumps({"backend": "mock", "runtime_root": str(tmp_path / "runtime"),
                                      "fodex_root": str(workspace)}))
    service = Service(Config.load(config_file))
    monkeypatch.setattr("fodex_trylo.service.can_spawn_independently", lambda: False)
    monkeypatch.setattr(service, "health", lambda: {"dispatcher_ready": False})
    return StartupCoordinator(service)


def test_no_admission_before_user_starts_service_and_prompt_is_verbatim(coordinator, monkeypatch):
    calls = []
    monkeypatch.setattr("fodex_trylo.on_demand.task_action", lambda *args: calls.append(args))
    prompt = "完整原题\r\nmodule TopModule(input clk, output q);\n不改写接口或时序。"
    first = coordinator.submit(prompt, "same", 30, "演示")
    again = coordinator.submit(prompt, "same", 30, "演示")
    assert first["status"] == "awaiting_setup" and not first["terminal"]
    assert first["job_id"] == again["job_id"]
    assert len(calls) == 1
    assert coordinator.service.store.list_jobs() == []
    assert coordinator.requests.find(first["job_id"])["prompt"] == prompt
    with pytest.raises(ValueError):
        coordinator.submit("changed", "same", 30, "演示")


def test_cancel_never_submits_or_reopens_window(coordinator, monkeypatch):
    calls = []
    monkeypatch.setattr("fodex_trylo.on_demand.task_action", lambda *args: calls.append(args))
    result = coordinator.submit("original", "cancel", 30)
    coordinator.requests.cancel_waiting()
    cancelled = coordinator.status(result["job_id"])
    assert cancelled["status"] == "startup_cancelled" and cancelled["terminal"]
    assert cancelled["task_not_submitted"] is True
    assert coordinator.submit("original", "cancel", 30)["job_id"] == result["job_id"]
    assert coordinator.service.store.list_jobs() == [] and len(calls) == 1


def test_resume_submits_original_once_and_keeps_public_id(coordinator, monkeypatch):
    monkeypatch.setattr("fodex_trylo.on_demand.task_action", lambda *args: None)
    result = coordinator.submit("original\n题目", "resume", 30)
    monkeypatch.setattr(coordinator.service, "health", lambda: {"dispatcher_ready": True})
    for _ in range(3):
        coordinator.requests.resume(coordinator.service)
    jobs = coordinator.service.store.list_jobs()
    assert len(jobs) == 1
    status = coordinator.status(result["job_id"])
    assert status["job_id"] == result["job_id"]
    assert status["engine_job_id"] == jobs[0]["id"]
    prompt_file = coordinator.service.config.runtime_root / jobs[0]["id"] / "input/prompt.txt"
    assert prompt_file.read_bytes() == "original\n题目".encode("utf-8")
    assert 29 < jobs[0]["deadline"] - jobs[0]["created"] <= 30


def test_concurrent_resume_does_not_duplicate_admission(coordinator, monkeypatch):
    monkeypatch.setattr("fodex_trylo.on_demand.task_action", lambda *args: None)
    coordinator.submit("one", "concurrent", 30)
    monkeypatch.setattr(coordinator.service, "health", lambda: {"dispatcher_ready": True})
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(lambda _: coordinator.requests.resume(coordinator.service), range(4)))
    assert len(coordinator.service.store.list_jobs()) == 1


def test_ready_service_does_not_open_window(coordinator, monkeypatch):
    monkeypatch.setattr(coordinator.service, "health", lambda: {"dispatcher_ready": True})
    monkeypatch.setattr("fodex_trylo.on_demand.task_action", lambda *args: pytest.fail("Unnecessary window"))
    result = coordinator.submit("ready", "ready", 30)
    assert result["status"] == "queued"
    assert len(coordinator.service.store.list_jobs()) == 1


def test_launcher_failure_is_terminal_without_solver_admission(coordinator, monkeypatch):
    def fail(*args):
        raise RuntimeError("not installed")
    monkeypatch.setattr("fodex_trylo.on_demand.task_action", fail)
    result = coordinator.submit("original", "failed", 30)
    assert result["status"] == "startup_unavailable" and result["terminal"]
    assert coordinator.service.store.list_jobs() == []


def test_auto_setup_flag_is_not_a_new_solving_request(coordinator):
    config = coordinator.service.config
    first, created = coordinator.service.store.admit("metadata", "original", "", 30, "mock", config.snapshot())
    changed = {**config.snapshot(), "auto_setup": True}
    again, created = coordinator.service.store.admit("metadata", "original", "", 30, "mock", changed)
    assert first["id"] == again["id"] and not created


@pytest.mark.skipif(os.name != "nt", reason="Tk cancellation entry")
def test_closing_configuration_window_cancels_waiting_requests(tmp_path, monkeypatch):
    import subprocess
    import sys
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "user"))
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    requests = StartupRequests(workspace)
    row, _ = requests.defer("original", "close-window", 30, "")
    code = ("from pathlib import Path; import sys; from fodex_trylo.setup_gui import SetupWindow; "
            "w=SetupWindow(Path(sys.argv[1]),on_demand=True); w.root.withdraw(); w.close()")
    result = subprocess.run([sys.executable, "-B", "-c", code, str(workspace)], capture_output=True, timeout=30)
    assert result.returncode == 0, result.stderr.decode("utf-8", errors="replace")
    assert requests.find(row["id"])["state"] == "cancelled"


def test_heartbeat_read_race_does_not_trigger_false_unavailable(tmp_path, monkeypatch):
    from fodex_trylo.dispatcher_process import dispatcher_status
    record = tmp_path / "dispatcher.json"
    record.write_text(json.dumps({"pid": os.getpid(), "heartbeat_epoch": time.time()}))
    original = Path.read_text
    calls = []
    def read(path, *args, **kwargs):
        if path == record:
            calls.append(path)
            if len(calls) == 1:
                raise PermissionError("synthetic atomic-replace race")
        return original(path, *args, **kwargs)
    monkeypatch.setattr(Path, "read_text", read)
    assert dispatcher_status(tmp_path)["dispatcher_ready"] is True
    assert len(calls) == 2


@pytest.mark.skipif(os.name != "nt", reason="Windows user-folder resolution")
def test_minimal_mcp_environment_resolves_real_user_state(tmp_path, monkeypatch):
    from fodex_trylo.setup_support import state_root
    expected = state_root(tmp_path / "workspace")
    monkeypatch.delenv("LOCALAPPDATA", raising=False)
    assert state_root(tmp_path / "workspace") == expected


@pytest.mark.parametrize("prompt,nonce,seconds", [("", "n", 30), ("p", "", 30), ("p", "n", True), ("p", "n", 1)])
def test_invalid_requests_do_not_open_window(coordinator, monkeypatch, prompt, nonce, seconds):
    monkeypatch.setattr("fodex_trylo.on_demand.task_action", lambda *args: pytest.fail("Invalid request opened UI"))
    with pytest.raises(ValueError):
        coordinator.submit(prompt, nonce, seconds)


@pytest.mark.skipif(os.name != "nt", reason="Windows named UI instance")
def test_only_one_window_instance_owns_workspace(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "user"))
    with SingleSetupWindow(tmp_path / "workspace") as first:
        assert first
        with SingleSetupWindow(tmp_path / "workspace") as second:
            assert not second
    with SingleSetupWindow(tmp_path / "workspace") as third:
        assert third


@pytest.mark.skipif(os.name != "nt", reason="Actual Windows task scheduler boundary")
def test_task_scheduler_window_survives_mcp_like_owner_job_exit(tmp_path, monkeypatch):
    import shutil
    import subprocess
    import sys
    from fodex_trylo.on_demand import task_action
    from fodex_trylo.windows_process import WindowsJob
    from fodex_trylo.dispatcher_process import process_alive
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "user"))
    workspace = tmp_path / "fixture workspace"
    scripts = workspace / "integration/trylo/scripts"
    scripts.mkdir(parents=True)
    source = Path(__file__).resolve().parents[2] / "integration/trylo/scripts/on-demand-task.ps1"
    shutil.copyfile(source, scripts / source.name)
    launcher = workspace / "integration/trylo/launch.py"
    marker = tmp_path / "scheduled-ui.json"
    launcher.write_text("import os,time,json\nfrom pathlib import Path\n"
                        f"Path({str(marker)!r}).write_text(json.dumps({{'pid':os.getpid()}}))\n"
                        "time.sleep(30)\n", encoding="utf-8")
    pid = None
    task_action(workspace, sys.executable, "Install")
    try:
        # The launcher is called inside a kill-on-close Job, like an MCP server.
        code = ("from pathlib import Path; from fodex_trylo.on_demand import task_action; "
                "import sys; task_action(Path(sys.argv[1]),sys.executable,'Run')")
        # MCP preserves SYSTEMROOT on Windows; Python's socket provider needs it.
        minimal_env = {name: os.environ[name] for name in ("PATH", "PYTHONPATH", "LOCALAPPDATA", "SYSTEMROOT") if name in os.environ}
        minimal_env["FODEX_TRYLO_MCP_SESSION"] = "1"
        with WindowsJob() as job, (tmp_path / "caller.log").open("wb") as log:
            job.launch([sys.executable, "-B", "-c", code, str(workspace)], cwd=tmp_path,
                       environment=minimal_env, log=log)
            until = time.monotonic() + 20
            while not marker.is_file() and time.monotonic() < until:
                time.sleep(0.05)
            assert marker.is_file(), (tmp_path / "caller.log").read_text(errors="replace")
            pid = json.loads(marker.read_text())["pid"]
            assert job.stop()
        assert process_alive(pid), "Scheduled UI was incorrectly owned by the MCP caller's Job"
        assert task_action(workspace, sys.executable, "Status")["State"] == "Running"
    finally:
        if pid and process_alive(pid):
            subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, timeout=10)
        task_action(workspace, sys.executable, "Remove")


@pytest.mark.skipif(os.name != "nt", reason="Actual scheduled setup and Windows MCP handoff")
def test_first_mcp_call_resumes_after_scheduled_setup_and_survives_disconnect(tmp_path, monkeypatch):
    import anyio
    import shutil
    import sys
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client
    from test_windows_backend import make_job
    from fodex_trylo import on_demand
    from fodex_trylo.setup_support import state_root, write_json, connector_config
    from fodex_trylo.setup_actions import request_stop, session_status
    from fodex_trylo.dispatcher_process import process_alive
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "user-data"))
    config, _ = make_job(tmp_path)
    workspace = config.fodex_root
    package = workspace / "integration/trylo/src/fodex_trylo"
    shutil.copytree(Path(on_demand.__file__).parent, package, ignore=shutil.ignore_patterns("__pycache__"))
    scripts = workspace / "integration/trylo/scripts"
    scripts.mkdir(parents=True)
    source = Path(__file__).resolve().parents[2] / "integration/trylo/scripts/on-demand-task.ps1"
    shutil.copyfile(source, scripts / source.name)
    settings = {"python": sys.executable, "vivado": config.vivado_root, "trylo": str(tmp_path),
                "url": "https://fixture.invalid/v1", "model": "fixture", "compatibility": "qwen_budget"}
    root = state_root(workspace)
    write_json(root / "settings.json", settings)
    write_json(root / "connector.json", connector_config(settings, workspace, Path(sys.executable)))
    marker = tmp_path / "setup-finished.json"
    launcher = workspace / "integration/trylo/launch.py"
    # Synthetic GUI acceptance; production uses the masked Tk field. No real provider is contacted.
    launcher.write_text("from pathlib import Path\nimport sys,os,json\n"
        f"os.environ['LOCALAPPDATA']={str(tmp_path / 'user-data')!r}\n"
        f"sys.path.insert(0,{str(package.parent)!r})\n"
        "from fodex_trylo.setup_actions import start_session\n"
        "from fodex_trylo.on_demand import StartupRequests\n"
        "from fodex_trylo.setup_support import state_root\n"
        "from fodex_trylo.config import Config\nfrom fodex_trylo.service import Service\n"
        f"workspace=Path({str(workspace)!r})\n"
        "root=state_root(workspace)\n"
        "settings=json.loads((root/'settings.json').read_text(encoding='utf-8'))\n"
        "try:\n"
        " result=start_session(settings,workspace,'synthetic-not-a-real-key')\n"
        " StartupRequests(workspace).resume(Service(Config.load(root/'connector.json')))\n"
        f" Path({str(marker)!r}).write_text(json.dumps({{'ready':True,'mcp_owned':os.environ.get('FODEX_TRYLO_MCP_SESSION')}}))\n"
        "except Exception as error:\n"
        f" Path({str(marker)!r}).write_text(json.dumps({{'error':str(error)}}))\n", encoding="utf-8")
    on_demand.task_action(workspace, sys.executable, "Install")

    async def scenario():
        parameters = StdioServerParameters(command=sys.executable, args=[
            "-B", "-m", "fodex_trylo.commands.app", "serve", "--config", str(root / "connector.json")],
            env={**os.environ, "PYTHONPATH": str(package.parent)})
        async with stdio_client(parameters) as streams:
            async with ClientSession(*streams) as session:
                await session.initialize()
                reply = await session.call_tool("fodex_submit", {"prompt": "exit", "nonce": "first-call", "deadline_s": 30})
                assert not reply.isError
                identifier = reply.structuredContent["job_id"]
                until = time.monotonic() + 120
                while time.monotonic() < until:
                    reply = await session.call_tool("fodex_status", {"job_id": identifier, "wait_seconds": 3})
                    assert not reply.isError
                    result = reply.structuredContent
                    if result.get("terminal") and result.get("publication_status") == "published":
                        break
                assert result["status"] == "completed", (result, marker.read_text() if marker.exists() else "no setup marker")
                assert result["job_id"] == identifier
                assert "SYNTHETIC PROCESS FIXTURE" in result["solution"]
                assert result["official_level"] is None
                assert StartupRequests(workspace).find(identifier)["job_id"] == result["engine_job_id"]
    pid = None
    try:
        anyio.run(scenario)
        record = json.loads((root / "session.json").read_text())
        pid = record["pid"]
        assert process_alive(pid) and session_status(workspace)["session_ready"]
        assert json.loads(marker.read_text()) == {"ready": True, "mcp_owned": None}
    finally:
        request_stop(workspace)
        if pid is None and (root / "session.json").exists():
            pid = json.loads((root / "session.json").read_text())["pid"]
        if pid:
            until = time.monotonic() + 10
            while process_alive(pid) and time.monotonic() < until:
                time.sleep(0.05)
            assert not process_alive(pid)
        on_demand.task_action(workspace, sys.executable, "Remove")
