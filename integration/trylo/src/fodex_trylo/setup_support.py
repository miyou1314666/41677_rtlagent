"""Per-workspace Windows setup state, discovery and dependency preparation.

This module stays stdlib-only so the first-run UI works before installation.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from urllib.parse import urlsplit

DEFAULT_URL = "https://cn-beijing.maas.qianwenaiapi.com/compatible-mode/v1"
DEFAULT_MODEL = "qwen3.8-27b"
ENGINE_REQUIREMENTS = {"pyslang": "12.0.0", "nanobind-backend": "1.0.0",
                       "transformers": "5.20.1", "tokenizers": "0.23.3", "Jinja2": "3.1.6"}


def hidden_flags() -> int:
    return getattr(subprocess, "CREATE_NO_WINDOW", 0)


def state_root(workspace: Path) -> Path:
    base = os.environ.get("LOCALAPPDATA")
    if not base and os.name == "nt":
        # Trylo deliberately forwards a minimal environment to MCP servers.
        # Resolve this user's actual folder via Windows instead of requiring an env copy.
        import ctypes
        from ctypes import wintypes
        shell = ctypes.WinDLL("shell32", use_last_error=True)
        shell.SHGetFolderPathW.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR]
        shell.SHGetFolderPathW.restype = ctypes.c_long
        buffer = ctypes.create_unicode_buffer(32768)
        if shell.SHGetFolderPathW(None, 0x1C, None, 0, buffer) == 0:
            base = buffer.value
    if not base:
        raise ValueError("Windows LOCALAPPDATA is not available")
    identity = hashlib.sha256(str(workspace.resolve()).casefold().encode("utf-8")).hexdigest()[:16]
    root = Path(base).resolve() / "FodexTrylo" / identity
    if root.is_relative_to(workspace.resolve()) or workspace.resolve().is_relative_to(root):
        raise ValueError("Local state must be outside the source workspace")
    return root


def write_json(path: Path, value: dict):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


def probe_python(python: Path) -> dict:
    code = ("import sys,json,importlib.metadata as m; names=" + repr(list(ENGINE_REQUIREMENTS) + ["mcp", "typer"]) +
            "; found={};\nfor n in names:\n try: found[n]=m.version(n)\n except m.PackageNotFoundError: found[n]=None\n"
            "print(json.dumps({'version':list(sys.version_info[:3]),'packages':found}))")
    result = subprocess.run([str(python), "-B", "-c", code], capture_output=True,
                            text=True, encoding="utf-8", timeout=20, creationflags=hidden_flags())
    if result.returncode:
        raise ValueError("Cannot run the selected Python")
    try:
        value = json.loads(result.stdout)
        if not (3, 11) <= tuple(value["version"][:2]) < (3, 14):
            raise ValueError("Select Windows Python 3.11, 3.12 or 3.13")
        return value
    except (ValueError, KeyError, TypeError) as error:
        raise ValueError("Select a working Windows Python 3.11–3.13 executable") from error


def dependencies_ready(probe: dict) -> bool:
    packages = probe["packages"]
    try:
        mcp_major = int(packages["mcp"].split(".")[0])
        typer_parts = tuple(int(v) for v in packages["typer"].split(".")[:2])
    except (KeyError, TypeError, ValueError, AttributeError):
        return False
    return (all(packages.get(name) == version for name, version in ENGINE_REQUIREMENTS.items())
            and mcp_major == 1 and (0, 15) <= typer_parts < (1, 0))


def discover(workspace: Path) -> dict:
    executable = Path(sys.executable)
    if executable.name.lower() == "pythonw.exe" and executable.with_name("python.exe").is_file():
        executable = executable.with_name("python.exe")
    result = {"python": str(executable), "vivado": "", "trylo": "",
              "url": DEFAULT_URL, "model": DEFAULT_MODEL, "compatibility": "qwen_budget"}
    vivado = os.environ.get("FODEX_VIVADO_ROOT") or os.environ.get("XILINX_VIVADO")
    command = shutil.which("vivado.bat")
    if vivado:
        result["vivado"] = vivado
    elif command:
        result["vivado"] = str(Path(command).parent.parent)
    if not result["vivado"] and os.name == "nt":
        import ctypes
        for letter in "CDEFGHIJKLMNOPQRSTUVWXYZ":
            drive = f"{letter}:/"
            if ctypes.windll.kernel32.GetDriveTypeW(drive) != 3:
                continue
            for relative in ("AMD/vivado", "AMD/Vivado", "Xilinx/Vivado", "AMDDesignTools"):
                base = Path(drive) / relative
                if not base.is_dir():
                    continue
                for version in sorted(base.iterdir(), reverse=True):
                    for candidate in (version, version / "Vivado"):
                        if (candidate / "bin/vivado.bat").is_file():
                            result["vivado"] = str(candidate)
                            break
                    if result["vivado"]:
                        break
                if result["vivado"]:
                    break
            if result["vivado"]:
                break
    # Read only ordinary installation metadata, not credentials, user settings or chat data.
    if os.name == "nt":
        import winreg
        for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
            for branch in (r"Software\Microsoft\Windows\CurrentVersion\Uninstall",
                           r"Software\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"):
                try:
                    with winreg.OpenKey(hive, branch) as parent:
                        for index in range(winreg.QueryInfoKey(parent)[0]):
                            try:
                                with winreg.OpenKey(parent, winreg.EnumKey(parent, index)) as key:
                                    name = str(winreg.QueryValueEx(key, "DisplayName")[0])
                                    if "trylo" not in name.lower():
                                        continue
                                    result["trylo"] = str(winreg.QueryValueEx(key, "InstallLocation")[0])
                            except OSError:
                                continue
                except OSError:
                    continue
    saved = state_root(workspace) / "settings.json"
    if saved.is_file():
        try:
            value = json.loads(saved.read_text(encoding="utf-8"))
            if isinstance(value, dict):
                result.update({key: value[key] for key in result if isinstance(value.get(key), str)})
        except (OSError, ValueError):
            pass
    for name in ("python", "vivado", "trylo"):
        result[name] = result[name].strip().strip('"')
    return result


def validate(settings: dict, workspace: Path) -> dict:
    keys = {"python", "vivado", "trylo", "url", "model", "compatibility"}
    if set(settings) != keys or any(not isinstance(v, str) or not v.strip() for v in settings.values()):
        raise ValueError("请填写全部配置；密钥不属于保存配置。")
    value = {key: text.strip() for key, text in settings.items()}
    for name in ("python", "vivado", "trylo"):
        value[name] = str(Path(os.path.expandvars(value[name].strip('"'))).expanduser().resolve())
    if not Path(value["python"]).is_file():
        raise ValueError("请选择有效的 python.exe。")
    for tool in ("vivado", "xvlog", "xelab", "xsim"):
        if not (Path(value["vivado"]) / "bin" / (tool + ".bat")).is_file():
            raise ValueError("Vivado 目录应包含 bin 下的 vivado/xvlog/xelab/xsim.bat。")
    for component in ("runtime/node/win-x64/node.exe", "cli/dist/cmd/trylo/main.js"):
        if not (Path(value["trylo"]) / component).is_file():
            raise ValueError("Trylo 目录缺少内置 Node 或 CLI，请选择完整安装目录。")
    url = urlsplit(value["url"])
    if url.scheme != "https" or not url.hostname or url.username or url.password or url.query or url.fragment:
        raise ValueError("模型地址需要 HTTPS，且不能含密钥、用户名或查询参数。")
    value["url"] = value["url"].rstrip("/")
    if value["compatibility"] not in ("qwen_budget", "openai"):
        raise ValueError("Unsupported provider compatibility")
    if not (workspace / "agent/main.py").is_file():
        raise ValueError("当前目录缺少 Fodex agent/main.py。")
    probe_python(Path(value["python"]))
    return value


def prepare_python(settings: dict, workspace: Path, notify=lambda text: None) -> Path:
    chosen = Path(settings["python"])
    if dependencies_ready(probe_python(chosen)):
        notify("Python 依赖已齐全，复用所选环境。")
        return chosen
    # First-run bootstrap uses pip's Poetry build backend, so teammates need no Poetry installation.
    root = state_root(workspace)
    python = root / "venv/Scripts/python.exe"
    if python.is_file() and dependencies_ready(probe_python(python)):
        return python
    notify("首次准备独立 Python 环境和依赖，需要联网下载；不下载模型权重。")
    root.mkdir(parents=True, exist_ok=True)
    with (root / "install.log").open("ab") as log:
        if not python.is_file():
            subprocess.run([str(chosen), "-B", "-m", "venv", str(root / "venv")],
                           stdout=log, stderr=log, check=True, timeout=120, creationflags=hidden_flags())
        subprocess.run([str(python), "-B", "-m", "pip", "install", "--disable-pip-version-check",
                        "--no-compile", str(workspace / "integration/trylo") + "[engine]"],
                       stdout=log, stderr=log, check=True, timeout=1200, creationflags=hidden_flags())
    if not dependencies_ready(probe_python(python)):
        raise RuntimeError("依赖版本检查未通过，请查看用户目录中的 install.log。")
    return python


def connector_config(settings: dict, workspace: Path, python: Path, *, endpoint: str | None = None) -> dict:
    root = state_root(workspace)
    return {"backend": "windows", "fodex_root": str(workspace.resolve()),
            "runtime_root": str(root / "runtime"), "results_root": str(root / "results"),
            "engine_python": str(python), "vivado_root": settings["vivado"], "auto_setup": True,
            "environment": {"LLM_BASE_URL": endpoint or settings["url"], "MODEL_NAME": settings["model"],
                            "LLM_STREAM": "1", "LLM_ENABLE_THINKING": "1", "AGENT_SKILLS": "on"}}
