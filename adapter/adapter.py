"""Vivado invocation boundary for local development and the final environment."""

import platform


def run_vivado(verilog_path: str):
    """Run Vivado for one RTL source; command and result contract are pending."""
    system = platform.system()
    if system == "Windows":
        # TODO: Call the locally installed Vivado CLI and collect its logs.
        raise NotImplementedError("Windows Vivado adapter is not configured yet")
    if system == "Linux":
        # TODO: Use the Vivado CLI exposed by the official environment.
        raise NotImplementedError("Linux Vivado adapter is not configured yet")
    raise OSError(f"Unsupported platform: {system}")
