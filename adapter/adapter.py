"""Vivado 跨平台入口。

通用：规范化输入路径、检查文件、统一换行；业务代码只传入本机可访问的文件路径。
待配置：各环境的 Vivado 命令、安装位置及调用参数，不能把某台电脑的路径写死。
"""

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
        # 按本机 Vivado 安装位置或 PATH 配置命令；实现后统一成功/失败返回字段。
        raise NotImplementedError("Windows Vivado adapter is not configured yet")
    if system == "Linux":
        # TODO: Use the Vivado CLI exposed by the official environment.
        # 按实际 Linux/官方环境配置 Vivado 命令；不要沿用 Windows 安装路径。
        # TODO: 处理 Linux 文件权限。
        raise NotImplementedError("Linux Vivado adapter is not configured yet")
    raise OSError(f"Unsupported platform: {system}")