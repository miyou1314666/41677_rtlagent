"""DUT-only Vivado checks. No hidden testbench and no official L-level verdict."""

from dataclasses import asdict
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
import time

from agent.tools.types import Status, ToolResult
from agent.tools.rtl import code_tokens
from agent.tools.rtl_structure import assignment_scope_feedback
from agent.tools.execution import native
from agent.tools.vivado.flow import (ERROR_LINE, IDENTIFIER, tcl_quote, discover_tools,
                                     filesystem_error, tcl_error_handler, tcl_resource_error,
                                     latch_guard)


PART = "xczu3eg-sbva484-1-e"

_DIAGNOSTIC_CODE = re.compile(r"\[[A-Za-z][A-Za-z0-9_ ]*\d+-\d+\]")
_WARNING = re.compile(r"^\s*(?:CRITICAL )?WARNING\s*:", re.I)
_IMPORTANT_FALLBACK = re.compile(
    r"\b(?:failed|failure|timeout|timed out|crashed|abnormal termination)\b"
    r"|FODEX_\w*FAIL", re.I)
_COMMAND_FAILURE = re.compile(
    r"(?:ERROR\s*:\s*)+\[Common\s+17-69\]\s*Command failed"
    r"(?:\s*:\s*(?:Vivado\s+)?Synthesis failed)?\.?", re.I)
_LOCATION_PATTERNS = (
    re.compile(
        r'["\'](?P<file>[^"\'\r\n]+?\.(?:sv|svh|v|vh))["\']'
        r'\s+Line\s+(?P<line>\d+)\b', re.I),
    re.compile(
        r"\[(?P<file>(?:[A-Za-z]:)?[^\[\]\r\n]+?\."
        r"(?:sv|svh|v|vh|xdc|tcl)):(?P<line>\d+)(?::(?P<column>\d+))?\]", re.I),
    re.compile(
        r"(?:^|[\s\[(])(?P<file>(?:[A-Za-z]:)?[^\s\[\]():]+?\."
        r"(?:sv|svh|v|vh|xdc|tcl)):(?P<line>\d+)(?::(?P<column>\d+))?", re.I),
    re.compile(
        r"(?:^|[\s\[])(?P<file>(?:[A-Za-z]:)?[^\s\[\]():]+?\."
        r"(?:sv|svh|v|vh|xdc|tcl))\((?P<line>\d+)\)", re.I),
)


def _unique(values):
    return list(dict.fromkeys(
        value for value in values if value is not None and value != ""))


def _location_from_line(line: str) -> dict | None:
    for pattern in _LOCATION_PATTERNS:
        match = pattern.search(line)
        if match:
            location = {"file": match.group("file").strip(" '\""),
                        "line": int(match.group("line"))}
            column = match.groupdict().get("column")
            if column is not None and int(column) > 0:
                location["column"] = int(column)
            return location
    return None


def _shorten_line(line: str, limit: int) -> tuple[str, bool]:
    text = line.strip()
    if len(text) <= limit:
        return text, False
    marker = " ... "
    if limit <= len(marker):
        return text[:limit], True
    head = (limit - len(marker)) // 2
    tail = limit - len(marker) - head
    return text[:head] + marker + text[-tail:], True


def _expected_actual(lines: list[str], preferred: list[int]
                     ) -> tuple[str | None, str | None, list[int]]:
    expected = actual = None
    evidence = []
    ordered = _unique(preferred)
    combined = re.compile(
        r"\bexpected\b\s*(?::|=)?\s*(?P<expected>.+?)\s*"
        r"(?:,|;|\bbut\b)?\s*\b(?:got|actual)\b\s*(?::|=)?\s*"
        r"(?P<actual>.+?)(?:\s+\[[^]]+\])?\s*$", re.I)
    for index in ordered:
        match = combined.search(lines[index])
        if match:
            return (_shorten_line(match.group("expected"), 500)[0],
                    _shorten_line(match.group("actual"), 500)[0], [index])
    for index in ordered:
        if expected is None:
            match = re.search(r"\bexpected\b\s*[:=]\s*(.+)$", lines[index], re.I)
            if match:
                expected = _shorten_line(match.group(1), 500)[0]
                evidence.append(index)
        if actual is None:
            match = re.search(r"\bactual\b\s*[:=]\s*(.+)$", lines[index], re.I)
            if match:
                actual = _shorten_line(match.group(1), 500)[0]
                evidence.append(index)
        if expected is not None and actual is not None:
            break
    return expected, actual, _unique(evidence)


def _primary_record(lines: list[str], primary: int, limit: int) -> dict:
    """Bind metadata only to this message and explicit adjacent continuations.

    Nearby errors, warnings and progress messages are not missing metadata for
    the first error. Unknown prose remains in the archived diagnostic summary.
    """
    indices = [primary]
    for index in range(primary + 1, min(len(lines), primary + 5)):
        line = lines[index]
        if (_DIAGNOSTIC_CODE.search(line)
                or re.match(r"\s*(?:ERROR|FATAL|CRITICAL WARNING|WARNING|INFO|NOTE)\s*:",
                            line, re.I)):
            break
        # Recognize explicit simulator/checker fields, never arbitrary proximity.
        if not re.match(r"\s*(?:expected|actual|got|time|iteration|process|scope|file|line)\s*[:=]",
                        line, re.I):
            break
        indices.append(index)
    location = _location_from_line(lines[primary])
    # A File: continuation is a location only when the primary has none.
    if location is None:
        location = next((_location_from_line(lines[index]) for index in indices[1:]
                         if re.match(r"\s*file\s*:", lines[index], re.I)), None)
    expected, actual, _ = _expected_actual(lines, indices)
    summary, truncated = _pack_lines(lines, indices, limit)
    return {"summary": summary,
            "diagnostic_codes": _unique(_DIAGNOSTIC_CODE.findall(lines[primary])),
            "location": location, "expected": expected, "actual": actual,
            "log_lines": [index + 1 for index in indices], "truncated": truncated}


def diagnostic_messages(log: str, stage: str | None) -> list[dict]:
    """Retain native messages and explicit continuations, without choosing causes."""
    lines = log.splitlines()
    caught = _tcl_diagnostic_index(lines, stage)
    messages = []
    current = None
    for index, line in enumerate(lines):
        text = line.strip()
        severity = re.match(r"^(ERROR|FATAL|CRITICAL WARNING|WARNING|NOTE)\s*:", text, re.I)
        body = re.sub(r"^(?:" + severity[1] + r"\s*:\s*)+", "", text, flags=re.I) if severity else text
        code = _DIAGNOSTIC_CODE.match(body)
        codes = [code[0]] if code else []
        note = re.match(r"^(?:NOTE|expected|actual|got|time|iteration|process|scope|file|line)\s*[:=]",
                        text, re.I)
        if current is not None and note and not codes:
            detail = {"message": text, "location": _location_from_line(text)}
            current["notes"].append(detail)
            if (current["location"] is None and re.match(r"file\s*:", text, re.I)
                    and not any(re.match(r"NOTE\s*:", item["message"], re.I)
                                for item in current["notes"])):
                current["location"] = detail["location"]
        elif severity or index == caught:
            level = severity.group(1).lower().replace(" ", "_") if severity else "error"
            current = {"stage": stage, "severity": level,
                       "diagnostic_codes": codes, "message": text,
                       "location": _location_from_line(text), "notes": [],
                       "log_lines": [index + 1]}
            messages.append(current)
        elif (current is not None and text and line[:1].isspace() and not codes
              and not re.match(r"(?:INFO\s*:|FODEX_|#|while executing|invoked from within)",
                               text, re.I)):
            detail = current["notes"][-1] if current["notes"] else current
            detail["message"] += "\n" + line.rstrip()
            if detail["location"] is None:
                detail["location"] = _location_from_line(text)
        else:
            current = None
    # A repeated message with different notes or locations is a distinct record.
    unique = {}
    for message in messages:
        notes = []
        for note in message["notes"]:
            if note not in notes:
                notes.append(note)
        message["notes"] = notes
        identity = {name: value for name, value in message.items() if name != "log_lines"}
        identity["message"] = re.sub(r"^(?:" + message["severity"].replace("_", " ") + r"\s*:\s*)+",
                                     "", message["message"], flags=re.I)
        key = json.dumps(identity, sort_keys=True)
        if key in unique:
            unique[key]["log_lines"].extend(message["log_lines"])
        else:
            unique[key] = message
    return list(unique.values())


def _tcl_diagnostic_index(lines: list[str], stage: str | None) -> int | None:
    """Accept a coded cause only from a complete catch for this tool stage.

    Arbitrary Tcl prose or stack commands do not establish an RTL error. No
    source location is required: synthesis can diagnose a net without a file.
    """
    if stage is None:
        return None
    family = {"compile": "VRFC", "elaborate": "(?:VRFC|XSIM)",
              "synthesize": "Synth"}.get(stage)
    if family is None:
        return None
    coded_cause = re.compile(r"^\[" + family + r"\s+\d+-\d+\]\s+\S", re.I)
    for index, line in enumerate(lines):
        if line != f"FODEX_TCL_STAGE={stage}":
            continue
        begin = index + 1
        if begin < len(lines) and lines[begin].startswith("FODEX_TCL_ERRORCODE="):
            begin += 1
        if begin + 1 >= len(lines) or lines[begin] != "FODEX_TCL_ERRORINFO_BEGIN":
            continue
        end = begin + 2
        while end < len(lines) and not lines[end].startswith("FODEX_TCL_"):
            end += 1
        if (end < len(lines) and lines[end] == "FODEX_TCL_ERRORINFO_END"
                and coded_cause.match(lines[begin + 1].strip())):
            return begin + 1
    return None


def _related_warning_indices(lines: list[str], primary: int,
                             primary_codes: list[str], limit: int = 2) -> list[int]:
    causal = lines[primary]
    signal_terms = re.findall(r"['\"]([A-Za-z_][A-Za-z0-9_$]*)['\"]", causal)
    signal_terms.extend(re.findall(
        r"\b(?:signal|port|net|variable|identifier|module)\s+"
        r"['\"]?([A-Za-z_][A-Za-z0-9_$]*)", causal, re.I))
    terms = _unique(term.lower() for term in signal_terms if len(term) > 1)
    codes = {code.lower() for code in primary_codes}
    selected = []
    for index, line in enumerate(lines):
        if index == primary or not _WARNING.search(line):
            continue
        lowered = line.lower()
        if any(term in lowered for term in terms) or any(code in lowered for code in codes):
            selected.append(index)
            if len(selected) == limit:
                break
    return selected


def _pack_lines(lines: list[str], indices: list[int], limit: int) -> tuple[str, bool]:
    selected = []
    seen = set()
    truncated = False
    for index in indices:
        if index in seen or not lines[index].strip():
            continue
        seen.add(index)
        available = limit - sum(len(item) for item in selected) - len(selected)
        if available <= 0:
            truncated = True
            continue
        line, shortened = _shorten_line(lines[index], min(800, available))
        if not line:
            continue
        if len(line) > available:
            truncated = True
            continue
        selected.append(line)
        truncated = truncated or shortened
    marker = "[additional diagnostics omitted; see full log]"
    if truncated and selected and len("\n".join(selected)) + 1 + len(marker) <= limit:
        selected.append(marker)
    return "\n".join(selected), truncated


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


def _process_exit_record(returncode: int | None) -> dict:
    """Retain OS termination evidence separately from RTL diagnostics."""
    record = {"returncode": returncode, "kind": "exit"}
    if returncode is None:
        return {**record, "kind": "unknown"}
    if -128 < returncode < 0:
        return {**record, "kind": "signal", "signal": -returncode}
    code = returncode & 0xFFFFFFFF
    if code >= 0xC0000000 or code in (0x80000003, 0x80000004):
        record.update(kind="windows_exception", hex_code=f"0x{code:08X}")
        if code == 0xC0000374:
            record["name"] = "STATUS_HEAP_CORRUPTION"
    return record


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
def diagnostic_record(log: str, limit: int = 2000, *, stage: str | None = None) -> dict:
    """Select causal diagnostics by priority while the full log remains evidence."""
    if not isinstance(limit, int) or isinstance(limit, bool) or limit <= 0:
        raise ValueError("diagnostic character limit must be a positive integer")
    lines = log.splitlines()
    error_indices = [index for index, line in enumerate(lines)
                     if ERROR_LINE.search(line)]
    # A command-failed wrapper reports the outcome, not its cause. Preserve it
    # in the summary but select an actual error when the full log provides one.
    causal_indices = [index for index in error_indices
                      if not _COMMAND_FAILURE.fullmatch(lines[index].strip())]
    tcl_cause = _tcl_diagnostic_index(lines, stage)
    if tcl_cause is not None:
        causal_indices = sorted(_unique([*causal_indices, tcl_cause]))
    fallback_indices = [index for index, line in enumerate(lines)
                        if not line.lstrip().startswith(("#", "//"))
                        and (license_failure(line) or (
                            _IMPORTANT_FALLBACK.search(line)
                            and not re.match(r"^\s*(?:INFO|NOTE)\s*:", line, re.I)))]
    warning_indices = [index for index, line in enumerate(lines) if _WARNING.search(line)]
    primary = next(iter(causal_indices or error_indices or fallback_indices or warning_indices), None)

    if primary is None:
        candidates = [index for index, line in enumerate(lines) if line.strip()][-20:]
        summary, truncated = _pack_lines(lines, candidates, limit)
        return {"schema_version": 1, "stage": stage, "summary": summary,
                "primary": None,
                "diagnostic_codes": [], "location": None,
                "expected": None, "actual": None, "warnings": [],
                "truncated": truncated}

    primary_record = _primary_record(lines, primary, limit)
    primary_codes = _DIAGNOSTIC_CODE.findall(lines[primary])
    related_warnings = _related_warning_indices(lines, primary, primary_codes)

    candidates = [primary]
    candidates.extend(index for index in error_indices[:4] if index != primary)
    for index in range(max(0, primary - 2), min(len(lines), primary + 3)):
        if not _WARNING.search(lines[index]) or index in related_warnings:
            candidates.append(index)
    candidates.extend(index - 1 for index in primary_record["log_lines"])
    candidates.extend(related_warnings)
    candidates.extend(index for index in range(max(0, len(lines) - 8), len(lines))
                      if not _WARNING.search(lines[index]) or index == primary
                      or index in related_warnings)
    summary, truncated = _pack_lines(lines, candidates, limit)
    return {"schema_version": 1, "stage": stage, "summary": summary,
            "primary": primary_record,
            "diagnostic_codes": primary_record["diagnostic_codes"],
            "location": primary_record["location"],
            "expected": primary_record["expected"], "actual": primary_record["actual"],
            "warnings": [lines[index].strip() for index in _unique([
                *([primary] if _WARNING.search(lines[primary]) else []),
                *related_warnings])],
            "truncated": truncated}


def summarize(log: str, limit: int = 2000, *, stage: str | None = None) -> str:
    return diagnostic_record(log, limit, stage=stage)["summary"]


def _candidate_compile_diagnostic(details: dict, staged_source: Path) -> bool:
    """Require one compiler diagnostic to identify the staged candidate itself."""
    primary = details.get("primary") or {}
    location = primary.get("location") or {}
    filename = location.get("file")
    line = location.get("line")
    if (not isinstance(filename, str) or not filename
            or not isinstance(line, int) or isinstance(line, bool) or line <= 0
            or not ERROR_LINE.search(primary.get("summary", ""))
            or not any(re.fullmatch(r"\[(?:VRFC|XSIM)\s+\d+-\d+\]", code, re.I)
                       for code in primary.get("diagnostic_codes", []))):
        return False
    return _candidate_location(location, staged_source)


def _candidate_location(location: dict | None, staged_source: Path) -> bool:
    if not location:
        return False
    filename, line = location.get("file"), location.get("line")
    if not filename or type(line) is not int or line <= 0:
        return False
    path = Path(filename)
    if not path.is_absolute():
        path = staged_source.parent / path
    try:
        return path.resolve() == staged_source.resolve()
    except (OSError, ValueError):
        return False


def _bind_source_location(record: dict, staged_source: Path, source: str | None) -> None:
    """Bind only physical lines of the exact staged input, never a basename match."""
    location = record.get("location")
    if (source is not None and _candidate_location(location, staged_source)
            and location["line"] <= len(re.findall(r"[^\r\n]*(?:\r\n|\r|\n)|[^\r\n]+$", source))
            and not re.search(r"`line(?![A-Za-z0-9_$])", code_tokens(source))):
        record["source_sha256"] = hashlib.sha256(source.encode("utf-8")).hexdigest()


def _rtl_failure_evidence(log: str, stage: str, staged_source: Path,
                          source: str | None = None) -> list[dict]:
    """Find HDL diagnostics in the actual failed invocation, before truncation.

    Severity alone and arbitrary diagnostic families do not establish ownership.
    Located messages must refer to the staged input. A small location-free HDL
    grammar covers syntax and design-object errors; other messages remain unknown.
    No task identifiers or specific diagnostic numbers participate in this rule.
    """
    family = {"compile": "VRFC", "elaborate": "(?:VRFC|XSIM)",
              "synthesize": "(?:VRFC|Synth)"}.get(stage)
    if family is None:
        return []
    coded = re.compile(r"^(?:(?:ERROR|FATAL|CRITICAL WARNING)\s*:\s*)*"
                       r"\[" + family + r"\s+\d+-\d+\]\s+\S", re.I)
    unlocated_hdl = re.compile(
        r"\b(?:syntax error|invalid RTL|multi[- ]driven net|unresolved reference"
        r"|undefined system (?:function|task)|is not declared)\b", re.I)
    lines = log.splitlines()
    caught = _tcl_diagnostic_index(lines, stage)
    evidence = []
    for index, line in enumerate(lines):
        if not (ERROR_LINE.search(line) or index == caught) or not coded.match(line.strip()):
            continue
        primary = _primary_record(lines, index, 2000)
        location = primary.get("location")
        if location:
            if not _candidate_location(location, staged_source):
                continue
        elif not unlocated_hdl.search(line):
            continue
        issue = {"owner": "candidate", "kind": "rtl_diagnostic", **primary}
        _bind_source_location(issue, staged_source, source)
        if "source_sha256" in issue:
            if (not evidence and stage == "compile"
                    and re.search(r"\bsyntax error\b", primary["summary"], re.I)):
                detail = assignment_scope_feedback(source, location["line"])
                if detail is not None:
                    issue["repair_detail"] = detail
        evidence.append(issue)
    return evidence


# 调度 Vivado 对候选代码执行语法预检、xvlog 编译、xelab 分析与轻量综合
def verify_candidate(source: Path, *, top: str, timeout: float, part: str = PART,
                     required_version: str = "2026.1", vivado_root=None,
                     use_environment=True, search_path=None, scratch=None,
                     verification_scope: str = "full", timing_report: bool = False,
                     allow_latches: bool = False) -> ToolResult:
    """Run a shared-deadline plan; partial compilation never confirms an interface."""
    if verification_scope not in ("full", "compile_elaborate"):
        raise ValueError("verification_scope must be full or compile_elaborate")
    if type(timing_report) is not bool or (timing_report and verification_scope != "full"):
        raise ValueError("timing_report requires a boolean and full verification scope")
    if (not isinstance(top, str) or not IDENTIFIER.fullmatch(top) or timeout <= 0
            or not isinstance(required_version, str) or not isinstance(part, str)
            or not re.fullmatch(r"[A-Za-z0-9_.-]+", required_version)
            or not re.fullmatch(r"[A-Za-z0-9_-]+", part)):
        raise ValueError("Simple top/version/part identifiers and positive timeout required")
    latch_gate = latch_guard(allow_latches)
    capability = availability(vivado_root=vivado_root, use_environment=use_environment,
                              search_path=search_path)
    if capability.status != "passed":
        return capability
    code = source.read_text(encoding="utf-8")
    # 注释里提到 include/readmem 不算读取外部文件，只有实际使用这些语句才需要检查。
    if re.search(r'`include\b|\$readmem[bh]\b', code_tokens(code)):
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
    report = {"schema_version": 1, "success": False, "stages": records, "diagnostics": [],
              "current_stage": "preflight", "part": part, "top": top,
              "workdir": str(work), "result_file": str(work / "result.json"),
              "inputs": [{"role": "rtl", "path": str(source), "staged": "solution.sv",
                          "sha256": hashlib.sha256(source.read_bytes()).hexdigest()}],
              "scope": "DUT-only compilation, elaboration and synthesis; functional correctness unverified",
              "official_level": None, "simulation": "not_run",
              "policy": {"allow_latches": allow_latches},
              "timing_report_requested": timing_report, "timing_closure": "not_verified"}
    if verification_scope == "compile_elaborate":
        report.update(
            verification_scope=verification_scope,
            compile_elaborate_passed=False,
            scope="DUT-only compilation and elaboration diagnostics; public interface "
                  "and functional correctness unverified; synthesis not run")

    def finish(status: Status, diagnostic: str, retryable: bool = False,
               details: dict | None = None):
        report.update(status=status, success=status == "passed", error=diagnostic)
        if status != "passed":
            details = details or diagnostic_record(
                diagnostic, stage=report.get("current_stage"))
            details["summary"] = diagnostic
            report["diagnostic"] = details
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
}} message options]}} {{
{tcl_error_handler('preflight')}
}}
exit 0
'''
    timing_commands = '''set clocks [get_ports -quiet -filter {DIRECTION == IN && (NAME == clk || NAME == clock)}]
foreach port $clocks {create_clock -period 5.000 $port}
report_timing_summary -file timing_summary.rpt
''' if timing_report else ""
    synthesis = f'''if {{[catch {{
set_param general.maxThreads 2
read_verilog -sv solution.sv
synth_design -top {tcl_quote(top)} -part {tcl_quote(part)} -mode out_of_context
{latch_gate}
report_utilization -file utilization.rpt
{timing_commands}write_checkpoint -force synthesized.dcp
puts "FODEX_SYNTH_PASS"
}} message options]}} {{
{tcl_error_handler('synthesize')}
}}
exit 0
'''
    (work / "preflight.tcl").write_text(preflight, encoding="utf-8")
    stages = [
        ("preflight", "vivado", ["-mode", "batch", "-nojournal", "-nolog", "-source", "preflight.tcl"],
         "FODEX_PREFLIGHT_PASS", []),
        ("compile", "xvlog", ["-sv", "solution.sv"], None, []),
        ("elaborate", "xelab", [top, "-s", "fodex_candidate", "-timescale", "1ps/1ps"], None, []),
    ]
    if verification_scope == "full":
        (work / "synthesize.tcl").write_text(synthesis, encoding="utf-8")
        stages.append(
            ("synthesize", "vivado", ["-mode", "batch", "-nojournal", "-nolog", "-source", "synthesize.tcl"],
             "FODEX_SYNTH_PASS", ["synthesized.dcp", "utilization.rpt"]
             + (["timing_summary.rpt"] if timing_report else [])))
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
        if name in {"compile", "elaborate", "synthesize"}:
            messages = diagnostic_messages(log, name)
            for message in messages:
                for detail in [message, *message["notes"]]:
                    _bind_source_location(detail, work / "solution.sv", code)
            report["diagnostics"].extend(messages)
        marker_ok = marker is None or marker in [line.strip() for line in log.splitlines()]
        artifacts_ok = all((work / item).is_file() and (work / item).stat().st_size for item in artifacts)
        resource_error = tcl_resource_error(log, name)
        license_error = license_failure(log)
        ok = (result.returncode == 0 and not result.timed_out and not result.cleanup_error
              and not ERROR_LINE.search(log) and not resource_error and not license_error
              and marker_ok and artifacts_ok)
        record = {**asdict(result), "name": name, "success": bool(ok),
                  "command": [tools[executable], *arguments], "marker_found": marker_ok}
        file_error = filesystem_error(log)
        if file_error:
            record["filesystem_error"] = file_error
        if resource_error:
            record["tcl_resource_error"] = resource_error
        records.append(record)
        if not ok:
            details = diagnostic_record(log, stage=name)
            details["source_ref"] = str(result.log)
            process_exit = _process_exit_record(result.returncode)
            details["process_exit"] = process_exit
            if resource_error:
                details["tcl_resource_error"] = resource_error
            has_error = bool(ERROR_LINE.search(log))
            process_failure = process_exit["kind"] != "exit"
            diagnostic = details["summary"]
            if result.timed_out:
                process_exit["kind"] = "timeout"
                message = f"{name} exceeded the verification time budget"
            elif result.cleanup_error:
                message = f"{name} process cleanup failed: {result.cleanup_error}"
            elif process_failure:
                exit_code = process_exit.get("hex_code", str(result.returncode))
                exception = process_exit.get("name")
                message = (f"{name} process terminated abnormally with exit code "
                           f"{result.returncode} ({exit_code}"
                           + (f" {exception}" if exception else "") + ")")
            elif not has_error and not license_error:
                message = (f"{name} exited with code {result.returncode} without an error diagnostic"
                           if result.returncode else
                           f"{name} did not produce the required verification evidence")
            else:
                message = ""
            if message:
                diagnostic = message + ("\nRecent tool output:\n" + diagnostic if diagnostic else "")
                if not has_error:
                    # Keep progress/INFO codes in context, not in the causal
                    # metadata consumed by the existing observation interface.
                    details["primary"] = {
                        "summary": message, "diagnostic_codes": [], "location": None,
                        "expected": None, "actual": None, "log_lines": [],
                        "truncated": False}
                    details.update(diagnostic_codes=[], location=None,
                                   expected=None, actual=None)
            diagnostic = diagnostic or f"{name} failed without diagnostic output"
            diagnostic, shortened = _shorten_line(diagnostic, 2000)
            details["truncated"] = details.get("truncated", False) or shortened
            details["summary"] = diagnostic
            # Recorded Vivado timing-database exception, not an RTL diagnosis.
            # Require the native wrapper and exact inner signature together.
            internal_exception = name == "synthesize" and bool(re.search(
                r"^ERROR:\s+\[Timing 38-244\]\s+Caught exception 'ERROR:\s+"
                r"\[Common 17-49\]\s+Internal Data Exception: HDDMProto::readMessage failed\b",
                log, re.M))
            environment = (name == "preflight" or result.timed_out or result.cleanup_error
                           or license_error or file_error or resource_error
                           or process_failure or internal_exception or not has_error)
            rtl_issues = _rtl_failure_evidence(log, name, work / "solution.sv", source=code)
            execution_issues = []
            for kind, present in (
                    ("preflight", name == "preflight"),
                    ("license", license_error),
                    ("filesystem", file_error or resource_error),
                    ("internal_exception", internal_exception),
                    ("process_termination", process_failure),
                    ("cleanup", result.cleanup_error)):
                if present:
                    execution_issues.append({"owner": "environment", "kind": kind})
            # An interruption is an execution state, not a claim about the RTL.
            execution_state = ("timed_out" if result.timed_out else
                               "cleanup_failed" if result.cleanup_error else
                               "terminated" if process_failure else "completed")
            repairable = bool(rtl_issues) and not (
                name == "preflight" or result.timed_out or result.cleanup_error or process_failure)
            category = ("rtl" if repairable else "execution" if execution_issues else
                        "rtl" if rtl_issues else "unknown")
            details["classification"] = {
                "category": category, "execution_state": execution_state,
                "issues": [*rtl_issues, *execution_issues]}
            if not environment and not rtl_issues:
                details["failure_kind"] = "unexplained_command_failure"
                return finish("unknown", diagnostic, details=details)
            if repairable:
                # Select the supported cause even when unrelated tool prose
                # preceded it. Mixed evidence remains in classification/issues.
                details["primary"] = {
                    key: value for key, value in rtl_issues[0].items()
                    if key not in ("owner", "kind")}
            if (verification_scope == "compile_elaborate" and repairable
                    and not _candidate_compile_diagnostic(details, work / "solution.sv")):
                return finish(
                    "unknown", diagnostic, details=details)
            return finish("failed" if repairable else "unavailable" if environment else "failed",
                          diagnostic, repairable, details)
        if name == "preflight":
            # The preflight Tcl exits successfully only after exact-version validation.
            report["vivado_version"] = required_version
    if verification_scope == "compile_elaborate":
        report["compile_elaborate_passed"] = True
        return finish(
            "unknown", "DUT compiled and elaborated; public interface remains unconfirmed; "
            "synthesis and functional tests were not run")
    return finish("passed", "DUT compiled, elaborated and synthesized; no functional test was run")
