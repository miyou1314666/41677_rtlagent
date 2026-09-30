"""Native Vivado batch execution with retained evidence and fail-closed gates."""

import csv
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import signal
import subprocess
import tempfile
import time


TOOLS = ("vivado", "xvlog", "xelab", "xsim")
ERROR_LINE = re.compile(r"^\s*(?:ERROR|FATAL|CRITICAL WARNING)\s*:", re.MULTILINE | re.IGNORECASE)
IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\Z")
BOARD_CHECKS = {"NSTD-1", "UCIO-1", "CFGBVS-1"}


def read_drc(path):
    """Read the report summary table, retaining the original report as evidence."""
    findings = []
    content = path.read_text(encoding="utf-8", errors="replace")
    count = re.search(r"Checks found:\s*(\d+)", content)
    if "Report DRC" not in content or count is None:
        raise ValueError("Unrecognized DRC report format; inspect the report before claiming success")
    with path.open(encoding="utf-8", errors="replace") as stream:
        for row in csv.reader(stream, delimiter="|"):
            if len(row) == 6 and row[4].strip().isdigit():
                findings.append({"rule": row[1].strip(), "severity": row[2].strip(),
                                 "description": row[3].strip(), "count": int(row[4])})
    if int(count.group(1)) > 0 and not findings:
        raise ValueError("DRC violations were reported but could not be parsed")
    return findings


def discover_tools(root=None):
    """Find a complete, single-install toolchain; never execute a .bat on Linux."""
    system = platform.system()
    if system not in ("Windows", "Linux"):
        raise ValueError(f"Unsupported system: {system}")
    suffix = ".bat" if system == "Windows" else ""
    supplied = root or os.environ.get("FODEX_VIVADO_ROOT")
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
        executable = shutil.which("vivado" + suffix)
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


def _tcl(value):
    value = str(value)
    for char in ("\\", '"', "$", "[", "]"):
        value = value.replace(char, "\\" + char)
    return '"' + value.replace("\n", "\\n").replace("\r", "\\r") + '"'


def _write(path, text):
    path.write_text(text, encoding="utf-8", newline="\n")


def _command(executable, args):
    command = [executable, *args]
    if platform.system() == "Windows" and Path(executable).suffix.lower() in (".bat", ".cmd"):
        # cmd expands percent/bang and interprets metacharacters even in batch calls.
        if any(any(c in str(arg) for c in '%!^&|<>"\r\n') for arg in command):
            raise ValueError("Unsupported cmd metacharacter in command/path")
        prefix = subprocess.list2cmdline([os.environ.get("COMSPEC", "cmd.exe"), "/d", "/s", "/c"])
        # Supply a raw Windows command line: list2cmdline would backslash-escape
        # these quotes, but cmd.exe does not use C runtime quote parsing.
        return prefix + ' "' + " ".join('"' + str(arg) + '"' for arg in command) + '"'
    return command


def run_stage(name, executable, args, workdir, timeout):
    command = _command(executable, args)
    log = workdir / f"{name}.console.log"
    started = time.monotonic()
    timed_out = False
    cleanup_error = None
    with log.open("wb") as output:
        proc = subprocess.Popen(command, cwd=workdir, stdout=output, stderr=subprocess.STDOUT,
                                start_new_session=platform.system() != "Windows")
        try:
            returncode = proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            timed_out = True
            if platform.system() == "Windows":
                try:
                    killed = subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                                            capture_output=True, text=True, timeout=5)
                    if killed.returncode != 0:
                        cleanup_error = (f"taskkill returned {killed.returncode}: "
                                         f"{(killed.stderr or killed.stdout).strip()}")
                except (OSError, subprocess.TimeoutExpired) as exc:
                    cleanup_error = f"taskkill failed: {exc}"
                if proc.poll() is None:
                    proc.kill()
                    if cleanup_error is None:
                        cleanup_error = "taskkill returned success but the direct process was still running"
            else:
                os.killpg(proc.pid, signal.SIGKILL)
            proc.wait(timeout=5)
            returncode = proc.returncode
    content = log.read_text(encoding="utf-8", errors="replace")
    return {
        "name": name, "command": command, "cwd": str(workdir), "log": str(log),
        "returncode": returncode, "timed_out": timed_out,
        "cleanup_error": cleanup_error,
        "duration_seconds": round(time.monotonic() - started, 3),
        "success": returncode == 0 and not timed_out and not ERROR_LINE.search(content),
        "warnings": [line for line in content.splitlines() if "WARNING:" in line],
    }


def run_flow(*, rtl, testbench, top, tb_top, part, constraints=(),
             vivado_root=None, timeout=180, pass_marker="FODEX_TB_PASS"):
    """Run preflight -> compile -> elaborate -> simulate -> synthesize, once.

    Source files are standalone Verilog/SystemVerilog. Include files, external
    memories, IP, and custom libraries require an explicit extension of this API.
    """
    workdir = Path(tempfile.mkdtemp(prefix="fodex-vivado-"))
    report = {"schema_version": 1, "success": False, "status": "running",
              "workdir": str(workdir), "top": top, "tb_top": tb_top, "part": part,
              "platform": platform.platform(), "stages": [], "inputs": [],
              "scope": "behavioral simulation and synthesis only; no implementation/bitstream"}
    summary = workdir / "result.json"

    def save():
        _write(summary, json.dumps(report, indent=2, ensure_ascii=False) + "\n")

    def stage(name, tool, args, marker=None, artifacts=()):
        report["current_stage"] = name
        save()
        record = run_stage(name, tools[tool], args, workdir, timeout)
        content = Path(record["log"]).read_text(encoding="utf-8", errors="replace")
        missing = [p for p in artifacts if not (workdir / p).is_file()
                   or (workdir / p).stat().st_size == 0]
        marker_ok = marker is None or marker in [line.strip() for line in content.splitlines()]
        record["missing_artifacts"] = missing
        record["marker_found"] = marker_ok
        record["success"] = bool(record["success"] and marker_ok and not missing)
        report["stages"].append(record)
        save()
        if not record["success"]:
            raise RuntimeError(f"{name} failed; see {record['log']}")
        return content

    try:
        if not all(IDENTIFIER.fullmatch(x) for x in (top, tb_top)) or top == tb_top:
            raise ValueError("Distinct simple RTL and testbench top identifiers are required")
        if not re.fullmatch(r"[A-Za-z0-9_-]+", part):
            raise ValueError("An explicit FPGA part name is required")
        if timeout <= 0 or timeout > 3600:
            raise ValueError("Per-stage timeout must be between 1 and 3600 seconds")
        if not re.fullmatch(r"[A-Za-z0-9_]+", pass_marker):
            raise ValueError("Pass marker must be a nonempty alphanumeric/underscore token")
        if not rtl or not testbench:
            raise ValueError("Separate RTL and testbench sources are required")
        tools = discover_tools(vivado_root)
        report["tools"] = tools
        staged = {}
        seen = set()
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

        preflight = f'''if {{[catch {{
    puts "FODEX_VERSION=[version -short]"
    if {{[llength [get_parts -quiet {_tcl(part)}]] != 1}} {{error "Requested part is not installed"}}
    puts "FODEX_PREFLIGHT_PASS"
}} message]}} {{puts stderr "ERROR: $message"; exit 1}}
exit 0
'''
        _write(workdir / "preflight.tcl", preflight)
        version_log = stage("preflight", "vivado", ["-mode", "batch", "-nojournal", "-nolog",
                            "-notrace", "-source", "preflight.tcl"], "FODEX_PREFLIGHT_PASS")
        version_match = re.search(r"^FODEX_VERSION=(.+)$", version_log, re.MULTILINE)
        report["vivado_version"] = version_match.group(1).strip() if version_match else "unknown"
        stage("compile", "xvlog", ["-sv", *staged["rtl"], *staged["tb"]])
        stage("elaborate", "xelab", [tb_top, "-s", "fodex_sim", "-debug", "typical"])
        _write(workdir / "simulate.tcl", f"log_wave -r /\n"
               f"open_vcd simulation.vcd\n"
               f"log_vcd -level 1 /{tb_top}/*\n"
               f"run all\nclose_vcd\nquit\n")
        stage("simulate", "xsim", ["fodex_sim", "-tclbatch", "simulate.tcl", "-onerror", "quit",
                                   "-wdb", "simulation.wdb"], pass_marker,
              ["simulation.wdb", "simulation.vcd"])

        reads = "\n".join(f"read_verilog -sv {_tcl(p)}" for p in staged["rtl"])
        reads += "\n" + "\n".join(f"read_xdc {_tcl(p)}" for p in staged["xdc"])
        synth = f'''if {{[catch {{
    set_param general.maxThreads 2
    {reads}
    synth_design -top {_tcl(top)} -part {_tcl(part)}
    if {{[llength [get_cells -hierarchical -quiet]] == 0}} {{error "Synthesis produced an empty design"}}
    if {{[llength [get_cells -hierarchical -quiet -filter {{IS_BLACKBOX == 1}}]] > 0}} {{error "Unresolved black boxes"}}
    if {{[llength [get_cells -hierarchical -quiet -filter {{REF_NAME =~ LD*}}]] > 0}} {{error "Latches require explicit design review"}}
    report_utilization -file utilization.rpt
    report_timing_summary -file timing_summary.rpt
    report_drc -file drc.rpt
    write_verilog -force synthesized.v
    write_checkpoint -force synthesized.dcp
    puts "FODEX_SYNTH_PASS"
}} message]}} {{puts stderr "ERROR: $message"; exit 1}}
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
