"""Setup orchestration. No model calls, clipboard reads or engine imports."""
from __future__ import annotations

import json
import os
from pathlib import Path
import queue
import shutil
import subprocess
import sys
import tempfile
import threading
import time

from fodex_trylo.setup_support import (connector_config, hidden_flags, prepare_python,
                                       state_root, validate, write_json)


def session_status(workspace: Path) -> dict:
    from fodex_trylo.dispatcher_process import dispatcher_status
    root = state_root(workspace)
    status = dispatcher_status(root / "runtime")
    try:
        session = json.loads((root / "session.json").read_text(encoding="utf-8"))
        status["session_ready"] = status.get("dispatcher_pid") == session["pid"] and status["dispatcher_ready"]
        status["settings_digest"] = session["settings_digest"]
    except (OSError, ValueError, KeyError):
        status["session_ready"] = False
    return status


def cli(settings: dict, arguments: list[str], *, cwd: Path, environment=None) -> dict:
    install = Path(settings["trylo"])
    command = [str(install / "runtime/node/win-x64/node.exe"),
               str(install / "cli/dist/cmd/trylo/main.js"), *arguments]
    result = subprocess.run(command, cwd=cwd, env=environment, capture_output=True, text=True,
                            encoding="utf-8", errors="replace", timeout=45, creationflags=hidden_flags())
    if result.returncode:
        # Do not echo arbitrary CLI responses: unrelated MCP entries may contain private fields.
        raise RuntimeError("Trylo MCP 注册或检查失败，请检查安装路径和现有 fodex 注册。")
    if arguments[:2] == ["mcp", "status"]:
        return json.loads(result.stdout)
    return {}


def register(settings: dict, workspace: Path, config_path: Path, notify=lambda text: None):
    root = state_root(workspace)
    registry = workspace / ".trylo/mcp-servers.json"
    command = [settings["python"], "-B", "-m", "fodex_trylo.commands.app", "serve", "--config", str(config_path)]
    package = str(workspace / "integration/trylo/src")
    entry = None
    if registry.is_file():
        existing = json.loads(registry.read_text(encoding="utf-8-sig"))
        entry = next((s for s in existing.get("servers", []) if s.get("name") == "fodex"), None)
    if entry and (entry.get("command") != command[0] or entry.get("args") != command[1:]
                  or entry.get("env", {}).get("PYTHONPATH") != package):
        if "fodex_trylo.commands.app" not in entry.get("args", []):
            raise RuntimeError("当前已有不同用途的 fodex 注册，未覆盖。请先在 Trylo 中检查。")
        backup = root / ("mcp-registry-backup-" + str(time.time_ns()) + ".json")
        backup.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(registry, backup)
        cli(settings, ["mcp", "remove", "fodex", "--scope", "project"], cwd=workspace)
        entry = None
    if entry is None:
        cli(settings, ["mcp", "add", "fodex", "--scope", "project",
                       "--env", "PYTHONPATH=" + package, "--env", "PYTHONDONTWRITEBYTECODE=1",
                       "--", *command], cwd=workspace)
    # Machine-specific registry must stay local; the competition root .gitignore stays unchanged.
    ignore = workspace / ".trylo/.gitignore"
    content = ignore.read_text(encoding="utf-8") if ignore.exists() else ""
    rule = "/mcp-servers.json"
    if rule not in content.splitlines():
        ignore.write_text(content + ("\n" if content and not content.endswith("\n") else "") + rule + "\n", encoding="utf-8")
    # Probe only this connector, not every unrelated user MCP server.
    with tempfile.TemporaryDirectory(prefix="fodex-mcp-check-") as folder:
        temporary = Path(folder)
        env = {**os.environ, "TRYLO_HOME": str(temporary / "user")}
        for name in ("TRYLO_MCP_RUNTIME_REGISTRY", "TRYLO_MCP_RUNTIME_MODE"):
            env.pop(name, None)
        cli(settings, ["mcp", "add", "fodex", "--scope", "project", "--env", "PYTHONPATH=" + package,
                       "--env", "PYTHONDONTWRITEBYTECODE=1", "--", *command], cwd=temporary, environment=env)
        for attempt in range(3):
            status = cli(settings, ["mcp", "status", "--json"], cwd=temporary, environment=env)
            if any(item.get("name") == "fodex" and item.get("tools") == 3 for item in status.get("connected", [])):
                break
            if attempt < 2:
                notify("MCP 连接尚未就绪，正在重新检查；不会提交题目。")
        else:
            raise RuntimeError("Trylo 未识别到三个 Fodex MCP 工具。")
    notify("MCP 已连接，三个 Fodex 工具可用。请在 Trylo 新建 Code 会话或重新连接工具。")


def configure(settings: dict, workspace: Path, notify=lambda text: None) -> dict:
    from fodex_trylo.demo_service import settings_digest
    value = validate(settings, workspace)
    previous = session_status(workspace)
    if previous["session_ready"]:
        if previous.get("settings_digest") != settings_digest(value):
            raise RuntimeError("服务正在运行。请先停止服务，再修改配置。")
        from fodex_trylo.on_demand import task_action
        task_action(workspace, value["python"], "Install")
        config_path = state_root(workspace) / "connector.json"
        saved = json.loads(config_path.read_text(encoding="utf-8"))
        if not saved.get("auto_setup"):
            write_json(config_path, {**saved, "auto_setup": True})
        register(value, workspace, state_root(workspace) / "connector.json", notify)
        return value
    python = prepare_python(value, workspace, notify)
    value["python"] = str(python)
    from fodex_trylo.on_demand import task_action
    task_action(workspace, value["python"], "Install")
    root = state_root(workspace)
    write_json(root / "settings.json", value)
    write_json(root / "connector.json", connector_config(value, workspace, python))
    register(value, workspace, root / "connector.json", notify)
    return value


def start_session(settings: dict, workspace: Path, key: str, *, timeout=30) -> dict:
    ready = session_status(workspace)
    if ready["session_ready"]:
        return {**ready, "already_running": True}
    if not key or len(key) > 4000 or any(not 33 <= ord(c) <= 126 for c in key):
        raise ValueError("请粘贴有效的纯 API 密钥，不包含空白或换行。")
    from fodex_trylo.dispatcher_process import independent_creation_flags
    root = state_root(workspace)
    env = {**os.environ, "PYTHONPATH": str(workspace / "integration/trylo/src"),
           "PYTHONDONTWRITEBYTECODE": "1", "PYTHONUTF8": "1"}
    for name in ("LLM_API_KEY", "SILICONFLOW_API_KEY", "AMD_API_KEY"):
        env.pop(name, None)
    # The venv console launcher can allocate a console for its real interpreter
    # even when its parent was detached. Keep pipe-based IPC with a GUI launcher.
    executable = Path(settings["python"])
    windowless = executable.with_name("pythonw.exe")
    if os.name == "nt" and windowless.is_file():
        executable = windowless
    with (root / "session.stderr.log").open("ab") as log:
        process = subprocess.Popen([str(executable), "-B", "-m", "fodex_trylo.demo_service",
                                    "--workspace", str(workspace)], env=env,
                                   stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log,
                                   creationflags=independent_creation_flags())
    messages = queue.Queue()

    def read_ack():
        try:
            messages.put(process.stdout.readline(8192))
        except OSError:
            messages.put(b"")

    threading.Thread(target=read_ack, daemon=True).start()
    try:
        process.stdin.write((key + "\n").encode("utf-8"))
        process.stdin.close()
        key = ""
        ack = json.loads(messages.get(timeout=timeout))
        if ack.get("session_ready") is not True:
            raise RuntimeError("服务未就绪。请检查本机运行目录中的中断任务和进程清理记录。")
        return ack
    except (ValueError, OSError, queue.Empty, RuntimeError):
        process.kill()
        process.wait(timeout=5)
        raise RuntimeError("Fodex 服务启动失败；密钥未保存，请检查配置或本机 session.stderr.log。") from None
    finally:
        key = ""
        if not process.stdin.closed:
            process.stdin.close()
        process.stdout.close()


def request_stop(workspace: Path):
    root = state_root(workspace)
    (root / "runtime").mkdir(parents=True, exist_ok=True)
    (root / "runtime/dispatcher.stop").write_text("user", encoding="utf-8")
