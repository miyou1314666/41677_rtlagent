"""Legacy single-file xvlog compilation, owned by the core Vivado tools."""

import os
import platform
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory

from agent.tools.execution import native


def _result(success, returncode, stdout, stderr):
    return {
        "success": success,
        "returncode": returncode,
        "stdout": stdout,
        "stderr": stderr,
    }


def _find_xvlog(system):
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
    """Normalize RTL and run xvlog; this does not verify simulation or synthesis."""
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
        scratch = os.environ.get("EDA_TMP")
        if scratch:
            Path(scratch).mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(prefix="fodex_xvlog_", dir=scratch) as workdir:
            workdir = Path(workdir)
            output = workdir / "stdout.log"
            errors = workdir / "stderr.log"
            completed = native.execute(
                [xvlog, "-sv", str(source_path)], cwd=workdir,
                log=output, stderr_log=errors, timeout=120,
            )
            stdout = output.read_text(encoding="utf-8", errors="replace")
            stderr = errors.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        return _result(False, None, "", f"Failed to run xvlog: {exc}")
    if completed.timed_out:
        message = "xvlog timed out after 120 seconds"
        if completed.cleanup_error:
            message += f"; cleanup failed: {completed.cleanup_error}"
        return _result(False, None, stdout, message)
    return _result(completed.returncode == 0, completed.returncode, stdout, stderr)
