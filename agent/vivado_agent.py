"""Evidence-producing Vivado workflow agent; run from the repository root."""

import argparse
import json
from pathlib import Path

from adapter.vivado_flow import run_flow
from .error_memory import remember_failure


def summarize_result(result):
    """Return the compact stdout contract while full evidence stays in result.json."""
    stages = result.get("stages") or []
    completed_stages = [
        stage.get("name") or stage.get("stage")
        for stage in stages
        if stage.get("success")
    ]
    summary = {
        "success": bool(result.get("success")),
        "status": result.get("status"),
        "current_stage": result.get("current_stage"),
        "top": result.get("top"),
        "tb_top": result.get("tb_top"),
        "part": result.get("part"),
        "vivado_version": result.get("vivado_version"),
        "result_file": result.get("result_file"),
        "completed_stages": [name for name in completed_stages if name],
        "warning_count": sum(len(stage.get("warnings") or []) for stage in stages),
        "drc_finding_count": len(result.get("drc_findings") or []),
        "timing_closure": result.get("timing_closure"),
        "bitstream_ready": result.get("bitstream_ready"),
    }
    if not result.get("success"):
        error_memory = result.get("error_memory") or {}
        failed_stage = next(
            (stage for stage in reversed(stages) if not stage.get("success")),
            stages[-1] if stages else {},
        )
        summary.update({
            "error": result.get("error"),
            "failed_log": failed_stage.get("log"),
            "matched_lesson_ids": error_memory.get("matched_lesson_ids", []),
            "incident": error_memory.get("incident"),
        })
        if result.get("error_memory_error"):
            summary["error_memory_error"] = result["error_memory_error"]
    return summary


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--demo", action="store_true", help="Run the bundled counter and testbench")
    parser.add_argument("--vivado-root", help="Vivado install directory or parent containing one version")
    parser.add_argument("--rtl", action="append", help="Standalone RTL source; repeat for multiple files")
    parser.add_argument("--tb", action="append", help="Testbench source; repeat for multiple files")
    parser.add_argument("--xdc", action="append", default=[])
    parser.add_argument("--top")
    parser.add_argument("--tb-top")
    parser.add_argument("--part", help="Exact installed FPGA part; demo default xc7a35tcpg236-1")
    parser.add_argument("--timeout", type=int, default=180, help="Per-stage wall-clock timeout in seconds")
    parser.add_argument("--pass-marker", default="FODEX_TB_PASS")
    parser.add_argument("--full-output", action="store_true",
                        help="Print the complete result JSON instead of the default compact summary")
    args = parser.parse_args(argv)
    if args.demo:
        if args.rtl or args.tb or args.xdc or args.top or args.tb_top:
            parser.error("--demo cannot be combined with custom sources/top names")
        example = Path(__file__).resolve().parents[1] / "examples" / "counter"
        args.rtl = [example / "counter.v"]
        args.tb = [example / "tb_counter.sv"]
        args.xdc = [example / "counter.xdc"]
        args.top, args.tb_top = "counter", "tb_counter"
        args.part = args.part or "xc7a35tcpg236-1"
    elif not all((args.rtl, args.tb, args.top, args.tb_top, args.part)):
        parser.error("Supply --demo or all of --rtl, --tb, --top, --tb-top, --part")
    result = run_flow(rtl=args.rtl, testbench=args.tb, constraints=args.xdc,
                      top=args.top, tb_top=args.tb_top, part=args.part,
                      vivado_root=args.vivado_root, timeout=args.timeout, pass_marker=args.pass_marker)
    remember_failure(result)
    output = result if args.full_output else summarize_result(result)
    print(json.dumps(output, indent=2, ensure_ascii=False))
    return 0 if result["success"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
