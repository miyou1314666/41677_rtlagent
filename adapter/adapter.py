"""共用 Vivado 接口，需要提交 GitHub；当前仅做单文件 xvlog 编译。

各人通过 FODEX_XVLOG/PATH 配置工具路径，个人脚本放在被忽略的 adapter/local/。
Windows 个人脚本为 adapter/local/setup.ps1，Linux 为 adapter/local/setup.sh。
运行前在项目根目录手动加载脚本，具体命令见 adapter/README.md。
个人配置不上传，也不会自动加载；不要将个人安装路径写死在本文件中。
"""

import os
import platform
import shutil
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory


def _result(success, returncode, stdout, stderr):
    return {
        "success": success,
        "returncode": returncode,
        "stdout": stdout,
        "stderr": stderr,
    }


def _find_xvlog(system):
    # 每台电脑可设置 FODEX_XVLOG 为 xvlog 可执行文件的完整路径。
    configured = os.environ.get("FODEX_XVLOG")
    if configured:
        candidate = Path(configured).expanduser()
        return str(candidate) if candidate.is_file() else None
    names = ("xvlog.bat", "xvlog.exe", "xvlog") if system == "Windows" else ("xvlog",)
    for name in names:
        found = shutil.which(name)
        if found:
            return found
    return None


def run_vivado(verilog_path: str):
    """规范化 RTL 文件并运行 xvlog；返回编译结果，不代表仿真或综合通过。"""
    source_path = Path(str(verilog_path).replace("\\", "/")).expanduser()
    if not source_path.is_file():
        return _result(False, None, "", f"Verilog file not found: {source_path}")
    source_path = source_path.resolve()

    with source_path.open("r", encoding="utf-8", newline="") as source:
        original = source.read()
    normalized = original.replace("\r\n", "\n").replace("\r", "\n")
    if normalized != original:
        with source_path.open("w", encoding="utf-8", newline="\n") as source:
            source.write(normalized)

    system = platform.system()
    if system not in ("Windows", "Linux"):
        return _result(False, None, "", f"Unsupported platform: {system}")
    xvlog = _find_xvlog(system)
    if not xvlog:
        return _result(False, None, "", "xvlog not found; set FODEX_XVLOG or add Vivado bin to PATH")

    try:
        # 独立工作目录避免多名队员或多个任务的 Vivado 中间文件互相覆盖。
        with TemporaryDirectory(prefix="fodex_xvlog_") as workdir:
            completed = subprocess.run(
                [xvlog, "-sv", str(source_path)],
                cwd=workdir,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=120,
                check=False,
            )
    except subprocess.TimeoutExpired as exc:
        output = exc.stdout or ""
        if isinstance(output, bytes):
            output = output.decode("utf-8", errors="replace")
        return _result(False, None, output, "xvlog timed out after 120 seconds")
    except OSError as exc:
        return _result(False, None, "", f"Failed to run xvlog: {exc}")
    return _result(completed.returncode == 0, completed.returncode, completed.stdout, completed.stderr)