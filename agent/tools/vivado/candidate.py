"""DUT-only Vivado checks. No hidden testbench and no official L-level verdict."""

from dataclasses import asdict
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
import time

from agent.tools.types import ToolResult
from agent.tools.execution import native
from agent.tools.vivado.flow import ERROR_LINE, IDENTIFIER, tcl_quote, discover_tools


PART = "xczu3eg-sbva484-1-e"


# 检查 Vivado 运行日志是否触发许可证（License）获取失败
def license_failure(log: str) -> bool:
    """Recognize license failures without treating RTL identifiers as diagnostics."""
    return bool(re.search(
        r"\b(?:license(?: checkout)?|licensing) (?:failed|failure|denied|expired|missing|error)\b"
        r"|\b(?:no valid|invalid|expired) license\b"
        r"|\blicense (?:is )?not (?:found|available)\b"
        r"|\bvalid license (?:was |is )?not found\b"
        r"|\b(?:cannot|could not|unable to|failed to) "
        r"(?:obtain|acquire|check out) (?:a |the )?license\b", log, re.I))


# 探测本机 Vivado 工具链可用性（自动识别 Linux 原生环境或 Windows 桥接）
def availability(*, vivado_root=None, use_environment=True, search_path=None) -> ToolResult:
    try:
        configured = vivado_root
        if configured is None and use_environment:
            configured = os.environ.get("FODEX_VIVADO_ROOT") or os.environ.get("XILINX_VIVADO")
        tools = discover_tools(configured, use_environment=False, search_path=search_path)
        return ToolResult("passed", "Native tools found; version, part and license not yet verified",
                          evidence={"tools": tools})
    except ValueError as exc:
        return ToolResult("unavailable", str(exc))


# 提取过滤 Vivado 核心错误与警告日志，生成用于大模型反思修复的精炼反馈
def summarize(log: str, limit: int = 2000) -> str:
    lines = log.splitlines()
    relevant = [line for line in lines if re.search(r"error|fatal|warning|license|FODEX_", line, re.I)]
    text = "\n".join(relevant or lines[-20:])
    return text if len(text) <= limit else text[:limit] + "\n[diagnostic truncated; see full log]"


# 调度 Vivado 对候选代码执行语法预检、xvlog 编译、xelab 分析与轻量综合
def verify_candidate(source: Path, *, top: str, timeout: float, part: str = PART,
                     required_version: str = "2026.1", vivado_root=None,
                     use_environment=True, search_path=None, scratch=None) -> ToolResult:
    """Use a shared deadline across preflight, compile, elaborate and synthesis."""
    if (not isinstance(top, str) or not IDENTIFIER.fullmatch(top) or timeout <= 0
            or not isinstance(required_version, str) or not isinstance(part, str)
            or not re.fullmatch(r"[A-Za-z0-9_.-]+", required_version)
            or not re.fullmatch(r"[A-Za-z0-9_-]+", part)):
        raise ValueError("Simple top/version/part identifiers and positive timeout required")
    capability = availability(vivado_root=vivado_root, use_environment=use_environment,
                              search_path=search_path)
    if capability.status != "passed":
        return capability
    code = source.read_text(encoding="utf-8")
    if re.search(r'`include\b|\$readmem[bh]\b', code):
        return ToolResult("unknown", "External RTL dependencies require an explicit manifest")
    if scratch is None and use_environment:
        scratch = os.environ.get("EDA_TMP")
    if scratch:
        Path(scratch).mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix="fodex-candidate-", dir=scratch))
    (work / "solution.sv").write_text(code, encoding="utf-8")
    deadline = time.monotonic() + timeout
    tools = capability.evidence["tools"]
    records = []
    report = {"schema_version": 1, "success": False, "stages": records,
              "current_stage": "preflight", "part": part, "top": top,
              "workdir": str(work), "result_file": str(work / "result.json"),
              "inputs": [{"role": "rtl", "path": str(source), "staged": "solution.sv",
                          "sha256": hashlib.sha256(source.read_bytes()).hexdigest()}],
              "scope": "DUT-only compilation, elaboration and synthesis; functional correctness unverified",
              "official_level": None, "simulation": "not_run"}

    def finish(status: str, diagnostic: str, retryable: bool = False):
        report.update(status=status, success=status == "passed", error=diagnostic)
        report["artifacts"] = {name: str(work / name) for name in
                               ("synthesized.dcp", "utilization.rpt", "timing_summary.rpt")
                               if (work / name).is_file()}
        (work / "result.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
        return ToolResult(status, diagnostic, retryable,
                          {"result_file": report["result_file"], "report": report})

    preflight = f'''if {{[catch {{
if {{[version -short] ne {tcl_quote(required_version)}}} {{error "Required Vivado version mismatch"}}
if {{[llength [get_parts -quiet {tcl_quote(part)}]] != 1}} {{error "Requested part is not installed"}}
puts "FODEX_PREFLIGHT_PASS"
}} message]}} {{puts stderr "ERROR: $message"; exit 1}}
exit 0
'''
    synthesis = f'''if {{[catch {{
set_param general.maxThreads 2
read_verilog -sv solution.sv
synth_design -top {tcl_quote(top)} -part {tcl_quote(part)} -mode out_of_context
set clocks [get_ports -quiet -filter {{DIRECTION == IN && (NAME == clk || NAME == clock)}}]
foreach port $clocks {{create_clock -period 5.000 $port}}
report_utilization -file utilization.rpt
report_timing_summary -file timing_summary.rpt
write_checkpoint -force synthesized.dcp
puts "FODEX_SYNTH_PASS"
}} message]}} {{puts stderr "ERROR: $message"; exit 1}}
exit 0
'''
    (work / "preflight.tcl").write_text(preflight, encoding="utf-8")
    (work / "synthesize.tcl").write_text(synthesis, encoding="utf-8")
    stages = [
        ("preflight", "vivado", ["-mode", "batch", "-nojournal", "-nolog", "-source", "preflight.tcl"],
         "FODEX_PREFLIGHT_PASS", []),
        ("compile", "xvlog", ["-sv", "solution.sv"], None, []),
        ("elaborate", "xelab", [top, "-s", "fodex_candidate", "-timescale", "1ps/1ps"], None, []),
        ("synthesize", "vivado", ["-mode", "batch", "-nojournal", "-nolog", "-source", "synthesize.tcl"],
         "FODEX_SYNTH_PASS", ["synthesized.dcp", "utilization.rpt", "timing_summary.rpt"]),
    ]
    for name, executable, arguments, marker, artifacts in stages:
        report["current_stage"] = name
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return finish("unavailable", "Verification deadline exhausted")
        try:
            result = native.execute([tools[executable], *arguments], cwd=work,
                             log=work / f"{name}.console.log", timeout=remaining)
        except OSError:
            return finish("unavailable", f"Cannot launch {executable}; inspect installation")
        log = Path(result.log).read_text(encoding="utf-8", errors="replace")
        marker_ok = marker is None or marker in [line.strip() for line in log.splitlines()]
        artifacts_ok = all((work / item).is_file() and (work / item).stat().st_size for item in artifacts)
        ok = (result.returncode == 0 and not result.timed_out and not result.cleanup_error
              and not ERROR_LINE.search(log) and marker_ok and artifacts_ok)
        record = {**asdict(result), "name": name, "success": bool(ok),
                  "command": [tools[executable], *arguments], "marker_found": marker_ok}
        records.append(record)
        if not ok:
            diagnostic = summarize(log) or f"{name} failed without diagnostic output"
            environment = (name == "preflight" or result.timed_out or result.cleanup_error
                           or license_failure(log))
            return finish("unavailable" if environment else "failed", diagnostic, not environment)
        if name == "preflight":
            # The preflight Tcl exits successfully only after exact-version validation.
            report["vivado_version"] = required_version
    return finish("passed", "DUT compiled, elaborated and synthesized; no functional test was run")
