"""Native Vivado batch execution with retained evidence and fail-closed gates."""

from collections import deque
import csv
import hashlib
import io
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import tempfile
import time

from agent.tools.execution import native
from agent.tools.execution.base import CommandExecutor


# Vivado EDA 核心套件清单与报错正则
TOOLS = ("vivado", "xvlog", "xelab", "xsim")
ERROR_LINE = re.compile(r"^\s*(?:ERROR|FATAL|CRITICAL WARNING)\s*:", re.MULTILINE | re.IGNORECASE)
IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\Z")

# 板级特定 DRC 规则白名单：未约束引脚与电压，在无物理引脚演示时仅记录不阻断
BOARD_CHECKS = {"NSTD-1", "UCIO-1", "CFGBVS-1"}
MAX_RETAINED_WARNINGS = 100


def latch_guard(allow_latches: bool) -> str:
    """Share the explicit synthesis latch policy across verification paths."""
    if not isinstance(allow_latches, bool):
        raise ValueError("allow_latches must be an explicit boolean policy")
    if allow_latches:
        return ""
    return '''
    if {[llength [get_cells -hierarchical -quiet -filter {REF_NAME =~ LD*}]] > 0} {error "Latches require explicit design review. Assign every combinational next-state signal on every path; default retained next state to current state before conditional overrides, and keep stored state in its clocked owner"}'''


# 解析 DRC 报告表格，结构化提取规则与违规计数
def read_drc(path):
    """Read the report summary table, retaining the original report as evidence."""
    findings = []
    content = path.read_text(encoding="utf-8", errors="replace")
    count = re.search(r"Checks found:\s*(\d+)", content)
    if "Report DRC" not in content or count is None:
        raise ValueError("Unrecognized DRC report format; inspect the report before claiming success")
    for row in csv.reader(io.StringIO(content), delimiter="|"):
        if len(row) == 6 and row[4].strip().isdigit():
            findings.append({"rule": row[1].strip(), "severity": row[2].strip(),
                             "description": row[3].strip(), "count": int(row[4])})
    if int(count.group(1)) > 0 and not findings:
        raise ValueError("DRC violations were reported but could not be parsed")
    return findings


# 探测本地可用 Vivado 工具链（校验 vivado/xvlog/xelab/xsim 全部存在）
def discover_tools(root=None, *, use_environment=True, search_path=None):
    """Find a complete, single-install toolchain; never execute a .bat on Linux."""
    system = platform.system()
    if system not in ("Windows", "Linux"):
        raise ValueError(f"Unsupported system: {system}")
    suffix = ".bat" if system == "Windows" else ""
    supplied = root if root is not None else (
        os.environ.get("FODEX_VIVADO_ROOT") if use_environment else None)
    candidates = []
    if supplied:
        base = Path(supplied).expanduser().resolve()
        candidates = [base, base / "bin", base / "Vivado" / "bin"]
        if base.is_dir():
            candidates.extend(sorted(base.glob("*/Vivado/bin")))
        matches = []
        for candidate in candidates:
            if all((candidate / (name + suffix)).is_file() for name in TOOLS):
                if candidate not in matches:
                    matches.append(candidate)
        if len(matches) > 1:
            raise ValueError("Multiple Vivado installs found; specify one version's Vivado directory")
        if matches:
            selected = matches[0]
        elif system == "Windows":
            raise ValueError(f"No complete Windows Vivado installation under {base}")
        else:
            selected = None
    else:
        selected = None
    if selected is None:
        executable = shutil.which("vivado" + suffix, path=search_path)
        if executable:
            selected = Path(executable).resolve().parent
        if selected is None or not all((selected / (n + suffix)).is_file() for n in TOOLS):
            raise ValueError(
                "No complete native Vivado installation. Set FODEX_VIVADO_ROOT. "
                "Linux-to-Windows/WSL execution is not implemented by this runner."
            )
    tools = {name: str(selected / (name + suffix)) for name in TOOLS}
    if system == "Linux" and not all(os.access(p, os.X_OK) for p in tools.values()):
        raise ValueError("Native Vivado tools must be executable")
    return tools


def tcl_quote(value):
    value = str(value)
    for char in ("\\", '"', "$", "[", "]"):
        value = value.replace(char, "\\" + char)
    return '"' + value.replace("\n", "\\n").replace("\r", "\\r") + '"'


def tcl_error_handler(stage):
    """Retain catch options in the stage log without interpreting their cause."""
    return f'''puts stderr "ERROR: $message"
puts stderr "FODEX_TCL_STAGE={stage}"
if {{[dict exists $options -errorcode]}} {{
    puts stderr "FODEX_TCL_ERRORCODE=[dict get $options -errorcode]"
}}
if {{[dict exists $options -errorinfo]}} {{
    puts stderr "FODEX_TCL_ERRORINFO_BEGIN"
    puts stderr [dict get $options -errorinfo]
    puts stderr "FODEX_TCL_ERRORINFO_END"
}}
exit 1'''


_FILESYSTEM_ERROR = re.compile(
    r"^[ \t]*(?:ERROR|FATAL)[ \t]*:[ \t]*(?:ERROR[ \t]*:[ \t]*)?"
    r"(?:\[[^\]\r\n]+\][ \t]*)?"
    r"(?:failed to create directory\b"
    r"|(?:could not|cannot|unable to) (?:create|make) (?:directory|folder)\b"
    r"|(?:could not|couldn't|cannot|unable to) (?:open|write|create) .+:[ \t]*"
    r"(?:permission denied|read-only file system|no space left on device)[ \t]*$)",
    re.I | re.M)


def filesystem_error(log):
    """Recognize explicit OS file-operation diagnostics, not RTL identifiers."""
    match = _FILESYSTEM_ERROR.search(log)
    if match is None:
        return None
    start = log.rfind("\n", 0, match.start()) + 1
    end = log.find("\n", match.end())
    return {"line": log.count("\n", 0, match.start()) + 1,
            "text": log[start:end if end >= 0 else len(log)].strip()}


_TCL_RESOURCE_ERROR = re.compile(
    r"^FODEX_TCL_STAGE=(preflight|synthesize)\r?\n"
    r"FODEX_TCL_ERRORCODE=POSIX (EACCES|EPERM|EROFS|ENOSPC|EDQUOT)"
    r"(?:[ \t]+[^\r\n]*)?\r?\nFODEX_TCL_ERRORINFO_BEGIN\r?$", re.M)


def tcl_resource_error(log, stage):
    """Use only the matching catch header and explicit resource errno subset.

    No Tcl evaluation or inference from stack text. Missing input files and
    unknown error codes retain their existing attribution and repair policy.
    """
    if not isinstance(log, str) or stage not in ("preflight", "synthesize"):
        return None
    for match in _TCL_RESOURCE_ERROR.finditer(log):
        if match[1] == stage:
            return {"stage": stage, "error_code": match[2],
                    "line": log.count("\n", 0, match.start()) + 2,
                    "text": match[0]}
    return None


def _write(path, text):
    path.write_text(text, encoding="utf-8", newline="\n")


def _retain_stage_log(path, marker, limit, *, stage=None):
    """Decide from the complete log before retaining bounded head/tail evidence."""
    first_error, first_check, marker_found = None, None, False
    first_filesystem_error = None
    resource_error = None
    recent = deque(maxlen=3)
    warnings, warning_count = [], 0
    with path.open("rb") as stream:
        for number, raw in enumerate(stream, 1):
            line = raw.decode("utf-8", errors="replace")
            recent.append(line.rstrip("\r\n"))
            if resource_error is None and recent[-1] == "FODEX_TCL_ERRORINFO_BEGIN":
                resource_error = tcl_resource_error("\n".join(recent), stage)
                if resource_error:
                    resource_error["line"] = number - 1
            if first_error is None and ERROR_LINE.search(line):
                first_error = {"line": number, "text": line.rstrip()}
            if first_check is None and "FODEX_CHECK id=" in line:
                first_check = {"line": number, "text": line.rstrip()}
            if first_filesystem_error is None and filesystem_error(line):
                first_filesystem_error = {"line": number, "text": line.rstrip()}
            marker_found |= marker is not None and line.strip() == marker
            if "WARNING:" in line:
                warning_count += 1
                if len(warnings) < MAX_RETAINED_WARNINGS:
                    warnings.append(line.rstrip())
    size = path.stat().st_size
    retained = [[0, size]]
    if size > limit:
        annotation = b"\n[FODEX LOG TRUNCATED; verdict scanned full log]\n"
        available = limit - len(annotation)
        head_size = available * 9 // 10
        tail_size = available - head_size
        with path.open("rb") as stream:
            head = stream.read(head_size)
            stream.seek(size - tail_size)
            tail = stream.read(tail_size)
        path.write_bytes(head + annotation + tail)
        retained = [[0, head_size], [size-tail_size, size]]
    return {"first_error": first_error, "first_check": first_check,
            "filesystem_error": first_filesystem_error,
            "tcl_resource_error": resource_error,
            "marker_found": marker_found, "warnings": warnings,
            "warning_count": warning_count,
            "warnings_truncated": warning_count > MAX_RETAINED_WARNINGS,
            "log_truncated": size > limit, "original_log_bytes": size,
            "retained_byte_intervals": retained}


# 单子阶段调度：执行具体命令并根据退出码、超时与报错正则判定结果
def run_stage(name, executable, args, workdir, timeout,
              execute_command: CommandExecutor = native.execute,
              *, pass_marker=None, max_log_bytes=None, retain_content: bool = False):
    command = native.command(executable, args)
    log = workdir / f"{name}.console.log"
    result = execute_command([executable, *args], cwd=workdir, log=log, timeout=timeout)
    if max_log_bytes is not None:
        metadata = _retain_stage_log(log, pass_marker, max_log_bytes, stage=name)
        error_found = metadata["first_error"] is not None or metadata["tcl_resource_error"] is not None
        content = log.read_text(encoding="utf-8", errors="replace") if retain_content else None
    else:
        content = log.read_text(encoding="utf-8", errors="replace")
        metadata = {}
        metadata["tcl_resource_error"] = tcl_resource_error(content, name)
        error_found = bool(ERROR_LINE.search(content)) or metadata["tcl_resource_error"] is not None
        metadata["filesystem_error"] = filesystem_error(content)
        warning_lines = [line for line in content.splitlines() if "WARNING:" in line]
        metadata.update({"warnings": warning_lines[:MAX_RETAINED_WARNINGS],
                         "warning_count": len(warning_lines),
                         "warnings_truncated": len(warning_lines) > MAX_RETAINED_WARNINGS})
    record = {
        "name": name, "command": command, "cwd": str(workdir), "log": str(log),
        "returncode": result.returncode, "timed_out": result.timed_out,
        "cleanup_error": result.cleanup_error,
        "duration_seconds": round(result.elapsed_s, 3),
        "success": result.returncode == 0 and not result.timed_out and not result.cleanup_error
                   and not error_found,
        **metadata,
    }
    if retain_content:
        record["_console_content"] = content
    return record


# 完整设计验证流水线：预检 -> 源码编译 -> 仿真细化 -> 行为仿真 -> 逻辑综合
def run_flow(*, rtl, testbench, top, tb_top, part, constraints=(),
             vivado_root=None, timeout=180, pass_marker="FODEX_TB_PASS",
             total_timeout=None, required_version=None,
             allow_latches=False, use_environment=True, search_path=None,
             scratch=None, max_log_bytes=None,
             executor: CommandExecutor = native.execute):
    """Run preflight -> compile -> elaborate -> simulate -> synthesize, once.

    Source files are standalone Verilog/SystemVerilog. Include files, external
    memories, IP, and custom libraries require an explicit extension of this API.
    """
    if scratch is None and use_environment:
        scratch = os.environ.get("EDA_TMP")
    if scratch:
        Path(scratch).mkdir(parents=True, exist_ok=True)
    workdir = Path(tempfile.mkdtemp(prefix="fodex-vivado-", dir=scratch))
    deadline = time.monotonic() + total_timeout if total_timeout is not None else None
    report = {"schema_version": 1, "success": False, "status": "running",
              "workdir": str(workdir), "top": top, "tb_top": tb_top, "part": part,
              "platform": platform.platform(), "stages": [], "inputs": [],
              "scope": "behavioral simulation and synthesis only; no implementation/bitstream",
              "policy": {"allow_latches": bool(allow_latches)}}
    summary = workdir / "result.json"

    def save():
        _write(summary, json.dumps(report, indent=2, ensure_ascii=False) + "\n")

    def stage(name, tool, args, marker=None, artifacts=()):
        report["current_stage"] = name
        save()
        allowance = min(timeout, deadline - time.monotonic()) if deadline is not None else timeout
        if allowance <= 0:
            raise RuntimeError("Total verification wall clock timeout")
        options = ({"pass_marker": marker, "max_log_bytes": max_log_bytes}
                   if max_log_bytes is not None else {})
        record = run_stage(name, tools[tool], args, workdir, allowance,
                           execute_command=executor, retain_content=True, **options)
        # Patched/custom stage runners may not implement the private handoff;
        # retain the existing compatibility fallback for those integrations.
        content = record.pop("_console_content", None)
        if content is None:
            content = Path(record["log"]).read_text(encoding="utf-8", errors="replace")
        missing = [p for p in artifacts if not (workdir / p).is_file()
                   or (workdir / p).stat().st_size == 0]
        marker_ok = marker is None or record.get("marker_found",
                    marker in [line.strip() for line in content.splitlines()])
        record["missing_artifacts"] = missing
        record["marker_found"] = marker_ok
        record["success"] = bool(record["success"] and marker_ok and not missing)
        report["stages"].append(record)
        save()
        if not record["success"]:
            raise RuntimeError(f"{name} failed; see {record['log']}")
        return content

    try:
        # 输入参数合法性与命名规范严格检查
        if not all(IDENTIFIER.fullmatch(x) for x in (top, tb_top)) or top == tb_top:
            raise ValueError("Distinct simple RTL and testbench top identifiers are required")
        if not re.fullmatch(r"[A-Za-z0-9_-]+", part):
            raise ValueError("An explicit FPGA part name is required")
        if timeout <= 0 or timeout > 3600:
            raise ValueError("Per-stage timeout must be between 1 and 3600 seconds")
        if max_log_bytes is not None and (type(max_log_bytes) is not int or max_log_bytes < 1000):
            raise ValueError("Log retention budget must be an integer of at least 1000 bytes")
        if total_timeout is not None and not 0 < total_timeout <= 3600:
            raise ValueError("Total timeout must be positive and at most 3600 seconds")
        if not re.fullmatch(r"[A-Za-z0-9_]+", pass_marker):
            raise ValueError("Pass marker must be a nonempty alphanumeric/underscore token")
        if not isinstance(allow_latches, bool):
            raise ValueError("allow_latches must be an explicit boolean policy")
        if not rtl or not testbench:
            raise ValueError("Separate RTL and testbench sources are required")
        tools = discover_tools(vivado_root, use_environment=use_environment,
                               search_path=search_path)
        report["tools"] = tools
        staged = {}
        seen = set()
        # 复制并暂存设计源码、测试台与约束文件至沙箱目录，同步记录 SHA-256 签名
        for kind, files in (("rtl", rtl), ("tb", testbench), ("xdc", constraints)):
            staged[kind] = []
            for index, filename in enumerate(files):
                source = Path(filename).expanduser().resolve(strict=True)
                if source in seen:
                    raise ValueError("Source appears more than once or in both RTL and testbench")
                seen.add(source)
                suffix = source.suffix.lower()
                allowed = (".xdc",) if kind == "xdc" else (".v", ".sv")
                if suffix not in allowed:
                    raise ValueError(f"Unsupported {kind} source: {source}")
                data = source.read_bytes()
                content = data.decode("utf-8-sig")
                if kind != "xdc" and re.search(r'`include\b|\$readmem[bh]\b', content):
                    raise ValueError("Includes/external memory files need an explicit dependency manifest")
                name = f"{kind}_{index}{suffix}"
                _write(workdir / name, content)
                staged[kind].append(name)
                report["inputs"].append({"role": kind, "path": str(source), "staged": name,
                                         "sha256": hashlib.sha256(data).hexdigest()})

        # --- 阶段 1: 预检 (preflight) - 探测 Vivado 版本并确认目标 FPGA 器件 (part) 存在 ---
        preflight = f'''if {{[catch {{
    puts "FODEX_VERSION=[version -short]"
    if {{[llength [get_parts -quiet {tcl_quote(part)}]] != 1}} {{error "Requested part is not installed"}}
    puts "FODEX_PREFLIGHT_PASS"
}} message options]}} {{
{tcl_error_handler('preflight')}
}}
exit 0
'''
        _write(workdir / "preflight.tcl", preflight)
        version_log = stage("preflight", "vivado", ["-mode", "batch", "-nojournal", "-nolog",
                            "-notrace", "-source", "preflight.tcl"], "FODEX_PREFLIGHT_PASS")
        version_match = re.search(r"^FODEX_VERSION=(.+)$", version_log, re.MULTILINE)
        report["vivado_version"] = version_match.group(1).strip() if version_match else "unknown"
        if required_version and report["vivado_version"] != required_version:
            raise RuntimeError("Required Vivado version is " + required_version)

        # --- 阶段 2: 源码编译 (compile) - 调用 xvlog 编译 RTL 和测试台 ---
        stage("compile", "xvlog", ["-sv", *staged["rtl"], *staged["tb"]])

        # --- 阶段 3: 设计细化 (elaborate) - 调用 xelab 构建仿真快照 ---
        stage("elaborate", "xelab", [tb_top, "-s", "fodex_sim", "-debug", "typical",
                                     "-timescale", "1ps/1ps"])

        # --- 阶段 4: 行为仿真 (simulate) - 运行 xsim，导出波形，校验通过标记 ---
        _write(workdir / "simulate.tcl", f"log_wave -r /\n"
               f"open_vcd simulation.vcd\n"
               f"log_vcd -level 1 /{tb_top}/*\n"
               f"run all\nclose_vcd\nquit\n")
        stage("simulate", "xsim", ["fodex_sim", "-tclbatch", "simulate.tcl", "-onerror", "quit",
                                   "-wdb", "simulation.wdb"], pass_marker,
              ["simulation.wdb", "simulation.vcd"])

        # --- 阶段 5: 逻辑综合 (synthesize) - 执行综合，排查锁存器、黑盒与引脚 DRC ---
        reads = "\n".join(f"read_verilog -sv {tcl_quote(p)}" for p in staged["rtl"])
        reads += "\n" + "\n".join(f"read_xdc {tcl_quote(p)}" for p in staged["xdc"])
        latch_gate = latch_guard(allow_latches)
        synth = f'''if {{[catch {{
    set_param general.maxThreads 2
    {reads}
    synth_design -top {tcl_quote(top)} -part {tcl_quote(part)}
    if {{[llength [get_cells -hierarchical -quiet]] == 0}} {{error "Synthesis produced an empty design"}}
    if {{[llength [get_cells -hierarchical -quiet -filter {{IS_BLACKBOX == 1}}]] > 0}} {{error "Unresolved black boxes"}}
    {latch_gate}
    report_utilization -file utilization.rpt
    report_timing_summary -file timing_summary.rpt
    report_drc -file drc.rpt
    write_verilog -force synthesized.v
    write_checkpoint -force synthesized.dcp
    puts "FODEX_SYNTH_PASS"
}} message options]}} {{
{tcl_error_handler('synthesize')}
}}
exit 0
'''
        _write(workdir / "synthesize.tcl", synth)
        artifacts = ["utilization.rpt", "timing_summary.rpt", "drc.rpt", "synthesized.v", "synthesized.dcp"]
        stage("synthesize", "vivado", ["-mode", "batch", "-nojournal", "-nolog", "-notrace",
                                       "-source", "synthesize.tcl"], "FODEX_SYNTH_PASS", artifacts)

        report["drc_findings"] = read_drc(workdir / "drc.rpt")
        report["deferred_board_checks"] = [f for f in report["drc_findings"] if f["rule"] in BOARD_CHECKS]
        blocking = [f for f in report["drc_findings"]
                    if f["severity"] in ("Error", "Critical Warning") and f["rule"] not in BOARD_CHECKS]
        if blocking:
            report["stages"][-1]["success"] = False
            raise RuntimeError(f"Blocking synthesis DRC findings: {blocking}")
        report["artifacts"] = {p: str(workdir / p) for p in ["simulation.wdb", "simulation.vcd", *artifacts]}
        report["success"] = True
        report["status"] = "passed_with_drc_findings" if report["drc_findings"] else "passed"
        report["timing_closure"] = "not_verified"
        report["bitstream_ready"] = False
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        report["status"] = "failed"
        report["error"] = str(exc)
    finally:
        report["result_file"] = str(summary)
        save()
    return report
