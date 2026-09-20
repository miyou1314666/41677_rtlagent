"""Vivado 调用的跨平台入口。"""

import platform
from pathlib import Path


def run_vivado(verilog_path: str):
    """检查并规范化 RTL 文件，再调用对应平台的 Vivado。"""
    source_path = Path(str(verilog_path).replace('\\', '/')).expanduser()
    if not source_path.is_file():
        return {
            "success": False,
            "returncode": None,
            "stdout": "",
            "stderr": f"Verilog file not found: {source_path}",
        }

    with source_path.open('r', encoding='utf-8', newline='') as source:
        original = source.read()
    normalized = original.replace('\r\n', '\n').replace('\r', '\n')
    if normalized != original:
        with source_path.open('w', encoding='utf-8', newline='\n') as source:
            source.write(normalized)

    system = platform.system()
    if system == "Windows":
        # TODO: Call the locally installed Vivado CLI and collect its logs.
        raise NotImplementedError("Windows Vivado adapter is not configured yet")
    if system == "Linux":
        # TODO: Use the Vivado CLI exposed by the official environment.
        # TODO: 处理 Linux 文件权限。
        raise NotImplementedError("Linux Vivado adapter is not configured yet")
    raise OSError(f"Unsupported platform: {system}")