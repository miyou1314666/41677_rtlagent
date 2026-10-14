"""Evidence-producing Vivado workflow agent; run from the repository root."""

import argparse
from dataclasses import asdict
import json
import os
from pathlib import Path
import shutil

from agent import bootstrap


def _save_candidate_report(report, destination):
    """Retain declared tool evidence, without copying Vivado scratch caches."""
    saved = json.loads(json.dumps(report))
    work = Path(report["workdir"])
    for stage in saved.get("stages", []):
        target = destination / f"{stage['name']}.console.log"
        shutil.copyfile(stage["log"], target)
        stage["log"] = str(target)
    for name, source in saved.get("artifacts", {}).items():
        target = destination / name
        shutil.copyfile(source, target)
        saved["artifacts"][name] = str(target)
    for name in ("preflight.tcl", "synthesize.tcl"):
        if (work / name).is_file():
            shutil.copyfile(work / name, destination / name)
    saved["original_workdir"] = str(work)
    saved["workdir"] = str(destination)
    saved["result_file"] = str(destination / "result.json")
    Path(saved["result_file"]).write_text(
        json.dumps(saved, indent=2, ensure_ascii=False), encoding="utf-8")
    return saved


def main(record_failure=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--demo", action="store_true", help="Run the bundled counter and testbench")
    parser.add_argument("--backend", choices=("native", "windows"),
                        help="Explicit execution backend; Windows requires WSL interoperability")
    parser.add_argument("--candidate-only", action="store_true",
                        help="DUT-only compilation/elaboration/synthesis, no functional verdict")
    parser.add_argument("--timing-report", action="store_true",
                        help="Explicitly generate a 5 ns timing report with --candidate-only")
    parser.add_argument("--out", type=Path,
                        help="New directory for candidate logs, reports and checkpoint; never overwritten")
    parser.add_argument("--vivado-root", help="Vivado install directory or parent containing one version")
    parser.add_argument("--rtl", action="append", help="Standalone RTL source; repeat for multiple files")
    parser.add_argument("--tb", action="append", help="Testbench source; repeat for multiple files")
    parser.add_argument("--xdc", action="append", default=[])
    parser.add_argument("--top")
    parser.add_argument("--tb-top")
    parser.add_argument("--part", help="Exact installed FPGA part; demo default xc7a35tcpg236-1")
    parser.add_argument("--timeout", type=int, default=180,
                        help="Seconds per stage in full flow, or total budget with --candidate-only")
    parser.add_argument("--pass-marker", default="FODEX_TB_PASS")
    args = parser.parse_args()
    if (args.timing_report or args.out) and not args.candidate_only:
        parser.error("--timing-report and --out require --candidate-only")
    if args.backend:
        os.environ["FODEX_VIVADO_BACKEND"] = args.backend
    if args.candidate_only:
        if args.demo or not args.rtl or len(args.rtl) != 1 or not args.top or args.tb or args.xdc:
            parser.error("--candidate-only requires one --rtl and --top, without demo/tb/xdc")
        if args.vivado_root or args.part:
            parser.error("Candidate checks use FODEX_VIVADO_ROOT/XILINX_VIVADO and the official part")
        destination = args.out.resolve() if args.out is not None else None
        if destination is not None:
            try:
                destination.mkdir(parents=True, exist_ok=False)
            except OSError as exc:
                parser.error(f"Cannot create output directory: {exc}")
        options = {"timing_report": True} if args.timing_report else {}
        outcome = bootstrap.verification_backend()[1](Path(args.rtl[0]), top=args.top,
                                                      timeout=args.timeout, **options)
        report = outcome.evidence.get("report")
        if record_failure is not None and report is not None and not report["success"]:
            record_failure(report)
        output = asdict(outcome)
        if destination is not None:
            if report is not None:
                saved = _save_candidate_report(report, destination)
                output["evidence"].update(report=saved, result_file=saved["result_file"])
            else:
                # Tool discovery can fail before a work directory/report exists.
                (destination / "result.json").write_text(
                    json.dumps(output, indent=2, ensure_ascii=False), encoding="utf-8")
        print(json.dumps(output, indent=2, ensure_ascii=False))
        return 0 if outcome.status == "passed" else 1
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
    result = bootstrap.run_design(rtl=args.rtl, testbench=args.tb, constraints=args.xdc,
                      top=args.top, tb_top=args.tb_top, part=args.part,
                      vivado_root=args.vivado_root, timeout=args.timeout, pass_marker=args.pass_marker)
    if record_failure is not None and not result["success"]:
        record_failure(result)
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0 if result["success"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
