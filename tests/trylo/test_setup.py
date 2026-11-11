import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

import pytest

from fodex_trylo import setup_support as support
from fodex_trylo import setup_actions as actions


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "user-data"))
    root = tmp_path / "workspace with spaces"
    (root / "agent").mkdir(parents=True)
    (root / "agent/main.py").write_text("# fixture")
    return root


def make_settings(tmp_path):
    tools = tmp_path / "Vivado fixture/bin"
    tools.mkdir(parents=True)
    for name in ("vivado", "xvlog", "xelab", "xsim"):
        (tools / (name + ".bat")).write_text("@exit /b 99")
    install = tmp_path / "Trylo fixture"
    for name in ("runtime/node/win-x64/node.exe", "cli/dist/cmd/trylo/main.js"):
        p = install / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("fixture")
    return {"python": sys.executable, "vivado": str(tools.parent), "trylo": str(install),
            "url": "https://fixture.invalid/v1", "model": "fixture", "compatibility": "qwen_budget"}


def test_user_state_is_separate_per_workspace_and_outside_source(workspace):
    first = support.state_root(workspace)
    assert not first.is_relative_to(workspace)
    assert support.state_root(workspace) == first
    assert support.state_root(workspace.parent / "another") != first


def test_setup_validates_tools_and_does_not_save_key(workspace, tmp_path):
    settings = make_settings(tmp_path)
    actual = support.validate(settings, workspace)
    assert actual["model"] == "fixture"
    with pytest.raises(ValueError):
        support.validate({**settings, "key": "synthetic-secret"}, workspace)
    with pytest.raises(ValueError):
        support.validate({**settings, "url": "https://host.invalid/v1?key=synthetic"}, workspace)
    Path(settings["vivado"], "bin/xsim.bat").unlink()
    with pytest.raises(ValueError, match="Vivado"):
        support.validate(settings, workspace)


def test_configuration_registers_only_nonsecret_settings(workspace, tmp_path, monkeypatch):
    settings = make_settings(tmp_path)
    monkeypatch.setattr(actions, "prepare_python", lambda *args: Path(sys.executable))
    monkeypatch.setattr("fodex_trylo.on_demand.task_action", lambda *args: {"Installed": True})
    registered = []
    monkeypatch.setattr(actions, "register", lambda *args: registered.append(args))
    actual = actions.configure(settings, workspace)
    root = support.state_root(workspace)
    saved = json.loads((root / "settings.json").read_text(encoding="utf-8"))
    assert saved == actual
    assert set(saved) == {"python", "vivado", "trylo", "url", "model", "compatibility"}
    config = json.loads((root / "connector.json").read_text(encoding="utf-8"))
    assert config["fodex_root"] == str(workspace)
    assert Path(config["runtime_root"]).parent == root
    assert "LLM_API_KEY" not in config["environment"]
    assert registered and not (workspace / "config/local.json").exists()


def test_registration_preserves_unrelated_servers_and_uses_pythonpath(workspace, tmp_path, monkeypatch):
    settings = make_settings(tmp_path)
    registry = workspace / ".trylo/mcp-servers.json"
    registry.parent.mkdir()
    original = {"servers": [{"name": "other", "args": []},
                            {"name": "fodex", "command": "old", "args": ["fodex_trylo.commands.app"]}]}
    registry.write_text(json.dumps(original))
    calls = []

    def cli(settings, args, **kwargs):
        calls.append(args)
        if args[:2] == ["mcp", "status"]:
            return {"connected": [{"name": "fodex", "tools": 3}], "failed": []}
        return {}
    monkeypatch.setattr(actions, "cli", cli)
    actions.register(settings, workspace, tmp_path / "connector.json")
    backups = list(support.state_root(workspace).glob("mcp-registry-backup-*.json"))
    assert len(backups) == 1 and json.loads(backups[0].read_text()) == original
    assert ["mcp", "remove", "fodex", "--scope", "project"] in calls
    assert not any("other" in args for args in calls)
    additions = [args for args in calls if args[:2] == ["mcp", "add"]]
    assert all("PYTHONPATH=" + str(workspace / "integration/trylo/src") in args for args in additions)
    assert "/mcp-servers.json" in (registry.parent / ".gitignore").read_text()


def test_unknown_fodex_registration_is_not_overwritten(workspace, tmp_path, monkeypatch):
    settings = make_settings(tmp_path)
    registry = workspace / ".trylo/mcp-servers.json"
    registry.parent.mkdir()
    registry.write_text(json.dumps({"servers": [{"name": "fodex", "command": "other", "args": []}]}))
    monkeypatch.setattr(actions, "cli", lambda *args, **kw: pytest.fail("Changed an unrelated server"))
    with pytest.raises(RuntimeError, match="未覆盖"):
        actions.register(settings, workspace, tmp_path / "connector.json")


def test_mcp_admission_refreshes_gateway_endpoint_but_keeps_runtime(tmp_path, monkeypatch):
    from fodex_trylo.config import Config
    from fodex_trylo.service import Service
    path = tmp_path / "mock.json"
    value = {"backend": "mock", "runtime_root": str(tmp_path / "runtime"),
             "environment": {"LLM_BASE_URL": "http://127.0.0.1:10001/v1"}}
    support.write_json(path, value)
    service = Service(Config.load(path))
    monkeypatch.setattr("fodex_trylo.service.can_spawn_independently", lambda: False)
    value["environment"]["LLM_BASE_URL"] = "http://127.0.0.1:10002/v1"
    support.write_json(path, value)
    result = service.submit("fixture", "gateway-reconnected", deadline_s=30)
    saved = json.loads((tmp_path / "runtime" / result["job_id"] / "config.json").read_text())
    assert saved["environment"]["LLM_BASE_URL"] == "http://127.0.0.1:10002/v1"
    value["runtime_root"] = str(tmp_path / "other-runtime")
    support.write_json(path, value)
    with pytest.raises(ValueError, match="reconnect"):
        service.submit("fixture", "another-job", deadline_s=30)


@pytest.mark.skipif(os.name != "nt", reason="Windows persistent service")
def test_real_native_service_accepts_key_by_pipe_and_leaves_no_secret_on_disk(tmp_path, monkeypatch):
    from test_windows_backend import make_job, assert_gone, wait_pids
    from fodex_trylo.service import Service
    from fodex_trylo.config import Config
    from fodex_trylo.dispatcher_process import process_alive
    config, _ = make_job(tmp_path)
    workspace = config.fodex_root
    shutil.copytree(Path(actions.__file__).parent, workspace / "integration/trylo/src/fodex_trylo",
                    ignore=shutil.ignore_patterns("__pycache__"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "user-data"))
    root = support.state_root(workspace)
    settings = {"python": sys.executable, "vivado": config.vivado_root, "trylo": str(tmp_path),
                "url": "https://fixture.invalid/v1", "model": "fixture", "compatibility": "qwen_budget"}
    support.write_json(root / "settings.json", settings)
    key = "synthetic-setup-key-never-a-real-key"
    result = actions.start_session(settings, workspace, key)
    pid = result["pid"]
    try:
        assert result["session_ready"] is True
        import ctypes
        from ctypes import wintypes
        user = ctypes.WinDLL("user32")
        visible = []
        callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

        @callback_type
        def inspect_window(handle, _):
            owner = wintypes.DWORD()
            user.GetWindowThreadProcessId(handle, ctypes.byref(owner))
            if owner.value == pid and user.IsWindowVisible(handle):
                visible.append(handle)
            return True

        user.EnumWindows(inspect_window, 0)
        assert not visible, "The background service opened a visible window"
        assert actions.session_status(workspace)["session_ready"] is True
        service = Service(Config.load(root / "connector.json"))
        submitted = service.submit("exit", "setup-native-fixture", deadline_s=30)
        until = time.monotonic() + 15
        while time.monotonic() < until:
            actual = service.status(submitted["job_id"])
            if actual["status"] == "completed" and actual["publication_status"] == "published":
                break
            time.sleep(0.05)
        assert actual["status"] == "completed", actual
        assert "SYNTHETIC PROCESS FIXTURE" in actual["solution"]
        assert_gone(wait_pids(service.config.runtime_root / submitted["job_id"]))
    finally:
        actions.request_stop(workspace)
        until = time.monotonic() + 10
        while process_alive(pid) and time.monotonic() < until:
            time.sleep(0.05)
        assert not process_alive(pid)
    # Scan after the owner closes mandatory Windows byte-range locks; scan every file.
    assert all(key.encode() not in p.read_bytes() for p in root.rglob("*") if p.is_file())


@pytest.mark.skipif(os.name != "nt", reason="Tk Windows UI")
def test_setup_window_masks_key_and_requires_key_before_start(workspace):
    # Like the actual launcher, each window owns a fresh Tcl/Tk interpreter process.
    code = ("from pathlib import Path; import sys; from fodex_trylo.setup_gui import SetupWindow; "
            "w=SetupWindow(Path(sys.argv[1])); w.root.withdraw(); "
            "assert w.key_entry.cget('show'); w.begin(True); "
            "assert not w.busy and '\\u5bc6\\u94a5' in w.status.get(); w.root.destroy()")
    result = subprocess.run([sys.executable, "-B", "-c", code, str(workspace)],
                            capture_output=True, timeout=30)
    assert result.returncode == 0, result.stderr.decode("utf-8", errors="replace")
    assert not (support.state_root(workspace) / "settings.json").exists()


@pytest.mark.skipif(os.name != "nt", reason="Tk Windows UI")
@pytest.mark.parametrize("event,closed", [("started", True), ("status", False), ("done", False)])
def test_setup_closes_only_after_successful_start(workspace, event, closed):
    code = """
from pathlib import Path
import sys
from fodex_trylo.setup_gui import SetupWindow
w=SetupWindow(Path(sys.argv[1]), on_demand=True)
w.root.withdraw()
w.events.put((sys.argv[2], 'saved or failed; not started'))
w.drain()
try:
    exists=bool(w.root.winfo_exists())
except Exception:
    exists=False
assert exists != (sys.argv[3]=='True')
if exists:
    w.root.destroy()
"""
    result = subprocess.run([sys.executable, "-B", "-c", code, str(workspace), event, str(closed)],
                            capture_output=True, timeout=30)
    assert result.returncode == 0, result.stderr.decode("utf-8", errors="replace")


@pytest.mark.skipif(os.name != "nt", reason="Windows PowerShell bootstrap")
def test_chinese_launcher_parses_in_windows_powershell_51(tmp_path):
    launcher = Path(__file__).resolve().parents[2] / "integration/trylo/scripts/start.ps1"
    wrapper = tmp_path / "parse.ps1"
    wrapper.write_text("param([string]$Target)\n$t=$null; $e=$null\n"
                       "[System.Management.Automation.Language.Parser]::ParseFile($Target,[ref]$t,[ref]$e) | Out-Null\n"
                       "if ($e.Count) { exit 1 }\n", encoding="utf-8-sig")
    result = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                             "-File", str(wrapper), str(launcher)], capture_output=True, timeout=15)
    assert result.returncode == 0
