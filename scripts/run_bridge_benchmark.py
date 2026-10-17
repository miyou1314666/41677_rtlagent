#!/usr/bin/env python3
"""End-to-end bridge benchmark: LLM bounded repair -> official VerilogEval
testbench -> real Windows Vivado full flow, with retained evidence per task.

Pipeline per problem (problems/verilog-eval/dataset_spec-to-rtl):
1. stage prompt only (reference solutions and original testbenches are never
   shown to the solver);
2. ./run.sh solves with FODEX_VIVADO_BACKEND=windows, so every candidate check
   is a real DUT-only preflight/compile/elaborate(/synth) through the WSL ->
   Windows Vivado bridge, with bounded repair rounds fed by actual tool logs;
3. once the candidate passed, the official testbench is adapted with a derived
   verdict marker (FODEX_TB_PASS emitted from the testbench's own mismatch
   counters; the checking logic itself is untouched) and the full flow runs
   xsim simulation and xczu3eg synthesis over the bridge. The dataset's
   RefModule golden model joins the simulation side only (VerilogEval's own
   judge design); the solver never sees it in its task directory;
4. all raw evidence (traces, logs, WDB, DCP, reports) is archived under
   the selected external output root, with a Markdown summary beside it.

This scheduler never imports or mutates baseline.py and treats unavailable
environment results as not-passed.
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

from agent import bootstrap, config as runtime_config
from scripts.artifact_io import atomic_write_text
from scripts.batch_eval import default_runner_timeout, parse_trace

ROOT = Path(__file__).resolve().parents[1]

DEFAULT_PART = "xczu3eg-sbva484-1-e"
DEFAULT_FILTER = r"^(Prob009_popcount3|Prob096_review2015_fsmseq|Prob086_lfsr5)$"
VERDICT_BLOCK = """
	// Fodex benchmark verdict: derived from this testbench's own self-check
	// counters. No checking logic was added, removed or weakened.
	final begin
		if (stats1.errors == 0 && stats1.clocks > 0) begin
			$display("FODEX_TB_PASS");
		end else begin
			$display("FODEX_TB_FAIL mismatches=%0d samples=%0d", stats1.errors, stats1.clocks);
		end
	end
"""
MISMATCH = re.compile(r"Mismatches: (\d+) in (\d+) samples")
DUMP_REFERENCE = re.compile(r"^\t*\$dumpvars\([^)]*\btb_mismatch\b", re.M)
DECLARATION_BLOCK = re.compile(
    r"[ \t]*wire tb_match;[^\n]*\n[ \t]*wire tb_mismatch = ~tb_match;[^\n]*\n")


def fix_forward_references(text: str) -> tuple[str, bool]:
    """Move the tb_match/tb_mismatch declarations to the top of module tb body
    when a $dumpvars statement references them earlier. Net declarations and
    continuous assignments are order-independent in simulation semantics; this
    only satisfies xvlog's strict parse order in the original VerilogEval
    testbenches. Insertion never lands inside a procedural block."""
    reference = DUMP_REFERENCE.search(text)
    declaration = DECLARATION_BLOCK.search(text)
    if not reference or not declaration or declaration.start() < reference.start():
        return text, False
    header = re.search(r"^[ \t]*module\s+tb\b[^\n]*\n", text, re.M)
    if not header:
        return text, False
    block = declaration.group(0)
    removed = text[:declaration.start()] + text[declaration.end():]
    anchor = removed.rfind("\n", 0, min(header.end(), len(removed))) + 1
    return removed[:anchor] + block + removed[anchor:], True


class BenchmarkError(RuntimeError):
    pass


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def discover_problems(dataset_dir: Path, pattern: str | None, max_tasks: int | None) -> list[dict]:
    regex = re.compile(pattern) if pattern else None
    problems = []
    for prompt in sorted(dataset_dir.glob("*_prompt.txt")):
        name = prompt.name[: -len("_prompt.txt")]
        if regex and not regex.search(name):
            continue
        test = dataset_dir / f"{name}_test.sv"
        reference = dataset_dir / f"{name}_ref.sv"  # judge-side golden model only
        if not test.is_file() or not reference.is_file():
            continue
        problems.append({"name": name, "prompt": prompt, "testbench": test,
                         "reference": reference})
    if max_tasks is not None:
        problems = problems[:max_tasks]
    if not problems:
        raise SystemExit("no matching prompt/testbench/reference triples")
    return problems


def adapt_testbench(source: Path, dest: Path) -> dict:
    """Attach a derived pass marker without changing any checker behaviour."""
    text = source.read_text(encoding="utf-8", errors="replace")
    origin: dict[str, str | bool | int] = {"sha256_source": sha256_file(source)}
    if "FODEX_TB_PASS" in text:
        origin.update({"origin": "upstream-marker", "sha256_output": sha256_file(source)})
        shutil.copyfile(source, dest)
        return origin
    modules = re.findall(r"^module\s+(\w+)", text, re.M)
    if not modules or modules[-1] != "tb":
        raise BenchmarkError("testbench must end with module tb for verdict injection")
    if "stats1.errors" not in text or "stats1.clocks" not in text:
        raise BenchmarkError("testbench lacks the self-check counters the verdict derives from")
    text, declared = fix_forward_references(text)
    # The full flow opens simulation.vcd itself via log_wave/open_vcd; the tb's
    # own $dumpfile/$dumpvars would collide (xsim allows one open VCD) without
    # changing any checking behaviour, so they are disabled here.
    text, dump_removed = re.subn(
        r"^[ \t]*\$dump(file|vars)\([^;]*;[^\n]*\n",
        "\t// benchmark: VCD capture handled by xsim log_wave; original dump disabled\n",
        text, flags=re.M)
    cut = text.rfind("endmodule")
    adapted = text[:cut] + VERDICT_BLOCK + text[cut:]
    dest.write_text(adapted, encoding="utf-8")
    origin.update({"origin": "verdict-wrapped", "declaration_order_fix": declared,
                   "dump_statements_disabled": dump_removed,
                   "sha256_output": sha256_file(dest)})
    return origin


def run_command(argv: list[str], *, log_path: Path, timeout: float) -> dict:
    """Run in a private process group; escalation SIGTERM -> SIGKILL on timeout."""
    with log_path.open("wb") as log:
        process = subprocess.Popen(argv, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT,
                                   start_new_session=True)
        started = time.monotonic()
        try:
            process.wait(timeout=timeout)
            timed_out = False
        except subprocess.TimeoutExpired:
            timed_out = True
            try:
                os.killpg(process.pid, signal.SIGTERM)
                process.wait(timeout=5)
            except (ProcessLookupError, subprocess.TimeoutExpired):
                pass
            if process.poll() is None:
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                process.wait(timeout=5)
    return {"exit_code": process.returncode, "timed_out": timed_out,
            "wall_s": round(time.monotonic() - started, 2)}


def default_solve(task_dir: Path, out_dir: Path, log_path: Path, timeout: float) -> dict:
    return run_command([str(ROOT / "run.sh"), str(task_dir), str(out_dir)],
                       log_path=log_path, timeout=timeout)


def default_verify(rtl: Path, testbenches: list[Path], *, top: str, tb_top: str, part: str,
                   timeout: float, total_timeout: float) -> dict:
    return bootstrap.run_design(rtl=[rtl], testbench=testbenches, constraints=(), top=top,
                        tb_top=tb_top, part=part, timeout=timeout,
                        total_timeout=total_timeout, pass_marker="FODEX_TB_PASS")


def load_reference(source: Path, dest: Path) -> dict:
    """The dataset ships RefModule golden models; they bind only to the
    simulation side and are never staged into the solver's task directory."""
    text = source.read_text(encoding="utf-8", errors="replace")
    modules = re.findall(r"^module\s+(\w+)", text, re.M)
    if modules != ["RefModule"]:
        raise BenchmarkError(f"reference must define only RefModule, found {modules}")
    shutil.copyfile(source, dest)
    return {"origin": "dataset-refmodule", "sha256": sha256_file(dest)}


def stage_summary(report: dict) -> dict:
    stages = {}
    for record in report.get("stages", []):
        name = str(record.get("name", "?"))
        if record.get("success"):
            status = "passed"
        elif record.get("timed_out"):
            status = "timeout"
        else:
            status = "failed"
        stages[name] = status
    return stages


def simulate_stats(bundle_log_paths: list[str]) -> dict:
    """Read the xsim console log for the original mismatch counters."""
    for name in bundle_log_paths:
        try:
            text = Path(name).read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if "Mismatches:" not in text and "FODEX_TB_PASS" not in text:
            continue
        hit = MISMATCH.search(text)
        return {"mismatches": int(hit.group(1)) if hit else None,
                "samples": int(hit.group(2)) if hit else None,
                "simulation_timeout": "TIMEOUT" in text,
                "pass_marker": "FODEX_TB_PASS" in text,
                "fail_marker": "FODEX_TB_FAIL" in text}
    return {"mismatches": None, "samples": None, "simulation_timeout": False,
            "pass_marker": False, "fail_marker": False}


def solve_metrics(solve_dir: Path) -> dict:
    trace = solve_dir / "trace.jsonl"
    parsed = parse_trace(trace) if trace.is_file() else {}
    calls = parsed.get("llm_calls", [])
    rounds = max((call.get("round") or 0) for call in calls) if calls else 0
    result = {}
    summary = solve_dir / "solve-result.json"
    if summary.is_file():
        try:
            raw = json.loads(summary.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                result = {key: raw.get(key) for key in
                          ("stop_reason", "verification", "elapsed_s", "solution_sha256")}
        except ValueError:
            result = {"stop_reason": "unparseable_solve_result"}
    return {"llm_calls": len(calls), "repair_rounds": max(rounds - 1, 0) if rounds else 0,
            "generation_rounds": rounds,
            "tokens_in": sum(c.get("tokens_in") or 0 for c in calls),
            "tokens_out": sum(c.get("tokens_out") or 0 for c in calls),
            "tokens_known": all(c.get("tokens_in") is not None and c.get("tokens_out") is not None
                                for c in calls) and bool(calls),
            "usage_missing_calls": parsed.get("usage_missing_calls",
                                              sum(1 for c in calls if c.get("tokens_out") is None)),
            "solve_result": result}


def decide(solve: dict, execution: dict, solution_nonempty: bool,
           report: dict | None, stats: dict) -> tuple[str, str]:
    """Conservative status; unavailable evidence never counts as success."""
    if execution.get("timed_out"):
        return "SOLVE_TIMEOUT", "solve exceeded the outer wall-clock guard"
    stop = (solve.get("solve_result") or {}).get("stop_reason")
    if not solution_nonempty:
        return "NO_SOLUTION", f"solver produced an empty answer (stop_reason={stop})"
    if stop != "checks_passed":
        return "COMPILE_NOT_PASSED", f"candidate checks never passed (stop_reason={stop})"
    if report is None:
        return "FULL_NOT_RUN", "full flow not attempted"
    if report.get("status") == "unavailable" and not report.get("stages"):
        return "FULL_UNAVAILABLE", str(report.get("error", "full flow could not run"))
    stages = stage_summary(report)
    if stats.get("simulation_timeout"):
        return "SIM_TIMEOUT", "testbench watchdog printed TIMEOUT before the verdict"
    if stats.get("pass_marker") and report.get("success"):
        return "PASS", "official testbench matched and synthesis passed"
    if stats.get("pass_marker") and stages.get("synthesize") == "failed":
        return "SIM_PASS_SYNTH_FAIL", "simulation matched; synthesis stage failed"
    if stats.get("fail_marker"):
        return "SIM_MISMATCH", f"checker mismatches={stats.get('mismatches')}"
    failing = [name for name, state in stages.items() if state != "passed"]
    return "FULL_FAIL", f"full flow did not pass (failed stages: {failing or report.get('current_stage')})"


def evaluate_problem(problem: dict, run_root: Path, *, top: str, tb_top: str, part: str,
                     solve_timeout: float, stage_timeout: float, total_timeout: float,
                     solve=default_solve, verify=default_verify) -> dict:
    task_root = run_root / problem["name"]
    if task_root.exists():
        raise FileExistsError(f"benchmark run dirs are append-only: {task_root}")
    task_root.mkdir(parents=True)
    record: dict = {"task_id": problem["name"], "generated_at":
                    dt.datetime.now().astimezone().isoformat(timespec="seconds")}
    started = time.monotonic()

    task_dir = task_root / "task"
    task_dir.mkdir()
    shutil.copyfile(problem["prompt"], task_dir / "prompt.txt")  # prompt only, never ref/test

    solve_dir = task_root / "solve"
    solve_dir.mkdir()
    try:
        record["execution"] = solve(task_dir, solve_dir, task_root / "runner.log", solve_timeout)
    except Exception as exc:
        record["execution"] = {"exit_code": None, "timed_out": False, "wall_s": 0.0,
                               "runner_error": type(exc).__name__}
    metrics = solve_metrics(solve_dir)
    record["solve"] = metrics
    record["solve"]["wall_s"] = record["execution"].get("wall_s")

    solution = solve_dir / "solution.v"
    nonempty = solution.is_file() and bool(solution.read_text(encoding="utf-8", errors="replace").strip())
    record["solution_bytes"] = solution.stat().st_size if solution.is_file() else 0

    tb_dir = task_root / "testbench"
    tb_dir.mkdir()
    shutil.copyfile(problem["testbench"], tb_dir / "testbench-original.sv")
    adapted = tb_dir / "testbench.sv"
    reference = tb_dir / "refmodule.sv"
    report, stats, logs = None, {}, []
    try:
        record["testbench"] = adapt_testbench(tb_dir / "testbench-original.sv", adapted)
    except BenchmarkError as exc:
        record["testbench"] = {"origin": "rejected", "reason": str(exc)}
        record["status"], record["reason"] = "TB_UNSUPPORTED", str(exc)
        record["wall_s"] = round(time.monotonic() - started, 2)
        _write_result(task_root, record)
        return record

    if metrics.get("solve_result", {}).get("stop_reason") == "checks_passed" and nonempty:
        try:
            record["reference"] = load_reference(problem["reference"], reference)
        except (BenchmarkError, OSError) as exc:
            record["status"], record["reason"] = ("REFERENCE_UNSUPPORTED", str(exc))
            record["wall_s"] = round(time.monotonic() - started, 2)
            _write_result(task_root, record)
            return record
        try:
            report = verify(solution.resolve(), [adapted.resolve(), reference.resolve()],
                            top=top, tb_top=tb_top, part=part, timeout=stage_timeout,
                            total_timeout=total_timeout)
        except Exception as exc:
            record["full_error"] = type(exc).__name__
            report = {"status": "unavailable", "stages": [],
                      "error": f"{type(exc).__name__}: {exc}"}
        if report is not None:
            record["stages"] = stage_summary(report)
            record["full_success"] = bool(report.get("success"))
            record["full_current_stage"] = report.get("current_stage")
            record["vivado_version"] = report.get("vivado_version")
            bundle = Path(report.get("workdir", ""))
            if bundle.is_dir():
                target = task_root / "vivado"
                shutil.copytree(bundle, target)
                record["vivado_bundle"] = str(target)
                logs = [str(target / Path(stage["log"]).name)
                        for stage in report.get("stages", []) if Path(stage.get("log", "")).name]
                stats = simulate_stats(logs)
                record["simulation"] = stats
    record["status"], record["reason"] = decide(metrics, record["execution"], nonempty, report, stats)
    record["wall_s"] = round(time.monotonic() - started, 2)
    _write_result(task_root, record)
    return record


def _write_result(task_root: Path, record: dict) -> None:
    atomic_write_text(task_root / "benchmark-result.json",
                      json.dumps(record, ensure_ascii=False, indent=2))


def aggregate(records: list[dict], meta: dict) -> dict:
    statuses: dict[str, int] = {}
    for record in records:
        statuses[record["status"]] = statuses.get(record["status"], 0) + 1
    tokens_known = all(record["solve"].get("tokens_known", True) for record in records)
    return {
        **meta,
        "totals": {
            "tasks": len(records),
            "pass": statuses.get("PASS", 0),
            "statuses": statuses,
            "wall_s_total": round(sum(r.get("wall_s") or 0 for r in records), 2),
            "tokens_in": sum(r["solve"].get("tokens_in", 0) for r in records) if tokens_known else None,
            "tokens_out": sum(r["solve"].get("tokens_out", 0) for r in records) if tokens_known else None,
            "repair_rounds_max": max((r["solve"].get("repair_rounds") or 0) for r in records) if records else 0,
        },
        "tasks": records,
    }


def render_markdown(summary: dict) -> str:
    stage_names = ("preflight", "compile", "elaborate", "simulate", "synthesize")
    lines = [
        "# 端到端真机评测总结（WSL → Windows Vivado 桥）",
        "",
        f"- 运行时间: {summary['generated_at']}",
        f"- 题集: `{summary['dataset_dir']}`  过滤: `{summary['filter']}`",
        f"- 器件: `{summary['part']}`  模型: `{summary.get('model')}`  "
        f"Vivado backend: `{summary.get('backend')}`",
        f"- 证据目录: `{summary['output_dir']}`（原始日志、trace、WDB、DCP、报告全保留）",
        "",
        "## 汇总",
        "",
        f"- PASS: {summary['totals']['pass']}/{summary['totals']['tasks']}；"
        f"状态分布: `{json.dumps(summary['totals']['statuses'], ensure_ascii=False)}`",
        f"- 总耗时 {summary['totals']['wall_s_total']}s；"
        f"tokens 入/出: {summary['totals']['tokens_in']} / {summary['totals']['tokens_out']}"
        "（null = 存在未归档用量，不伪造）",
        "- 判定口径：PASS = LLM 候选通过桥接 DUT 检查 + 官方 VerilogEval 自带测试台"
        "自检计数为 0（marker 为派生注入，checker 逻辑未改动）+ xczu3eg 综合通过。"
        "官方 L1/L2/L3 以赛事判题器为准，本报告不是官方判分。",
        "",
        "## 每题结果",
        "",
        "| task | status | wall s | tokens in/out | 修复轮 | " +
        " | ".join(n.capitalize() for n in stage_names) + " | mismatches/samples |",
        "| --- | --- | --- | --- | --- |" + " --- |" * len(stage_names),
    ]
    for record in summary["tasks"]:
        solve = record["solve"]
        stages = record.get("stages", {})
        marks = " / ".join(stages.get(name, "-") for name in stage_names)
        sim = record.get("simulation", {})
        mismatches = (f"{sim.get('mismatches')}/{sim.get('samples')}"
                      if sim.get("mismatches") is not None else "-")
        tokens = (f"{solve.get('tokens_in')}/{solve.get('tokens_out')}"
                  if solve.get("tokens_known", True) else "unknown")
        lines.append(
            f"| {record['task_id']} | **{record['status']}** | {record.get('wall_s')} | {tokens} | "
            f"{solve.get('repair_rounds')} | " + marks + f" | {mismatches} |")
    lines += ["", "## 说明与限制", ""]
    for record in summary["tasks"]:
        lines.append(f"- `{record['task_id']}` → {record['status']}: {record['reason']}"
                     f"（solve stop_reason="
                     f"{(record['solve'].get('solve_result') or {}).get('stop_reason')}）")
    lines += ["", "原始证据保存在每题目录：`task/`（仅题面）、`solve/`（solution.v、trace.jsonl、"
              "逐轮归档）、`testbench/`（原版+派生 marker 版本与双方 SHA-256）、"
              "`vivado/`（Windows 端日志、WDB、DCP、综合报告 bundle，含完整性清单）、"
              "`benchmark-result.json`。"]
    return "\n".join(lines) + "\n"


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").partition("\n")[0])
    parser.add_argument("--dataset-dir", type=Path,
                        default=ROOT / "problems/verilog-eval/dataset_spec-to-rtl")
    parser.add_argument("--filter", default=DEFAULT_FILTER)
    parser.add_argument("--max-tasks", type=int, default=None)
    parser.add_argument("--run-id", default=time.strftime("%Y%m%dT%H%M%S", time.gmtime()))
    parser.add_argument("--top", default="TopModule")
    parser.add_argument("--tb-top", default="tb")
    parser.add_argument("--part", default=os.environ.get("FODEX_BENCH_PART", DEFAULT_PART))
    parser.add_argument("--solve-timeout", type=float, default=default_runner_timeout(),
                        help="outer guard for one ./run.sh solve (kernel budget is inside)")
    parser.add_argument("--stage-timeout", type=float, default=300.0)
    parser.add_argument("--total-timeout", type=float, default=1200.0)
    parser.add_argument("--output-root", type=Path,
                        default=Path(os.environ.get("FODEX_EVAL_ROOT", "/tmp/fodex-benchmark")))
    parser.add_argument("--report-dir", type=Path, default=None)
    args = parser.parse_args(argv)

    if os.environ.get("FODEX_VIVADO_BACKEND") != "windows":
        print("[bench] note: FODEX_VIVADO_BACKEND is not 'windows'; "
              "checks will run on the native backend", flush=True)
    os.environ.setdefault("AGENT_SELFTEST", "off")

    problems = discover_problems(args.dataset_dir, args.filter, args.max_tasks)
    run_root = args.output_root / args.run_id
    if run_root.exists():
        raise SystemExit(f"run id already exists (append-only evidence): {run_root}")
    run_root.mkdir(parents=True)
    environment = runtime_config.resolve_environment()
    atomic_write_text(run_root / "environment.json", json.dumps({
        "backend": os.environ.get("FODEX_VIVADO_BACKEND"),
        "model": environment['MODEL_NAME'],
        "llm_base_url": environment['LLM_BASE_URL'],
        "windows_vivado_root": os.environ.get("FODEX_WINDOWS_VIVADO_ROOT"),
        "part": args.part, "top": args.top, "tb_top": args.tb_top,
        "selftest": os.environ.get("AGENT_SELFTEST"),
        "solve_timeout_s": args.solve_timeout, "stage_timeout_s": args.stage_timeout,
        "total_timeout_s": args.total_timeout,
    }, ensure_ascii=False, indent=2))

    print(f"[bench] {len(problems)} task(s), run_id={args.run_id}, evidence={run_root}", flush=True)
    records = []
    for index, problem in enumerate(problems, 1):
        print(f"[bench] [{index}/{len(problems)}] {problem['name']} ... ", end="", flush=True)
        try:
            record = evaluate_problem(problem, run_root, top=args.top, tb_top=args.tb_top,
                                      part=args.part, solve_timeout=args.solve_timeout,
                                      stage_timeout=args.stage_timeout,
                                      total_timeout=args.total_timeout)
        except Exception as exc:  # a broken task never aborts the batch
            record = {"task_id": problem["name"], "status": "ERROR",
                      "reason": f"{type(exc).__name__}: {exc}",
                      "wall_s": None, "solve": {}, "execution": {}}
        records.append(record)
        solve = record.get("solve", {})
        print(f"{record['status']} ({record.get('wall_s')}s, tokens "
              f"{solve.get('tokens_in')}/{solve.get('tokens_out')}, "
              f"stages {record.get('stages', {})})", flush=True)

    meta = {"generated_at": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
            "dataset_dir": str(args.dataset_dir), "filter": args.filter,
            "run_id": args.run_id, "output_dir": str(run_root), "part": args.part,
            "top": args.top, "tb_top": args.tb_top,
            "model": os.environ.get("MODEL_NAME"),
            "backend": os.environ.get("FODEX_VIVADO_BACKEND", "native")}
    summary = aggregate(records, meta)
    atomic_write_text(run_root / "summary.json",
                      json.dumps(summary, ensure_ascii=False, indent=2))
    report_path = (args.report_dir or run_root) / f"端到端真机评测总结-{time.strftime('%Y%m%d')}-{args.run_id}.md"
    report_path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_text(report_path, render_markdown(summary))
    print(f"[bench] totals: {json.dumps(summary['totals'], ensure_ascii=False)}", flush=True)
    print(f"[bench] report: {report_path}", flush=True)
    return 0 if summary["totals"]["pass"] == summary["totals"]["tasks"] else 1


if __name__ == "__main__":
    sys.exit(main())
