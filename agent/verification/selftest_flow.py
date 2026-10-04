"""Bridge frozen, model-origin self-tests to the existing Vivado evidence flow."""

from pathlib import Path
import re

from agent.tools.vivado import candidate as native_candidate
from agent.verification.candidate import availability
from agent.verification.base import ToolResult
from agent.verification.selftest import TestbenchArtifact
from agent.verification.vivado import check_design


# 调度 Vivado 对候选 RTL 与冻结自测试台联合执行编译、行为仿真与轻量综合
def verify_selftest(source: Path, *, testbench: TestbenchArtifact,
                    top: str, timeout: float, run_design=check_design,
                    check_availability=availability,
                    part: str = native_candidate.PART,
                    required_version: str = "2026.1",
                    allow_latches: bool = False) -> ToolResult:
    testbench.check_integrity()
    capability = check_availability()
    if capability.status != "passed":
        return capability
    report = run_design(rtl=[source], testbench=[testbench.path], top=top,
                          tb_top=testbench.top, part=part, timeout=min(timeout, 180),
                          total_timeout=timeout, required_version=required_version,
                          allow_latches=allow_latches)
    testbench.check_integrity()
    evidence = {"report": report, "result_file": report["result_file"],
                "testbench_origin": "model", "testbench_sha256": testbench.sha256,
                "coverage": "model_proposed_unreviewed"}
    if report["success"]:
        return ToolResult("passed", "Model-origin self-test and synthesis passed; official level unknown",
                          evidence=evidence)
    stage = report.get("current_stage")
    stage_logs = {
        item.get("name"): Path(item["log"]).read_text(encoding="utf-8", errors="replace")
        for item in report.get("stages", []) if item.get("name") and item.get("log")
    }
    logs = "\n".join(stage_logs.values())
    failed_log = stage_logs.get(stage, "")
    if not failed_log:
        failed_record = next((item for item in report.get("stages", [])
                              if not item.get("success") and item.get("name")), None)
        if failed_record:
            stage = stage or failed_record["name"]
            failed_log = stage_logs.get(failed_record["name"], "")
    details = native_candidate.diagnostic_record(
        report.get("error", "") + "\n" + failed_log, stage=stage)
    diagnostic = details["summary"] or f"{stage or 'verification'} failed without diagnostic output"
    details["summary"] = diagnostic
    report["diagnostic"] = details
    if (stage == "preflight" or any(s.get("timed_out") or s.get("cleanup_error")
                                    for s in report.get("stages", []))
            or native_candidate.license_failure(logs) or "wall clock timeout" in report.get("error", "").lower()):
        return ToolResult("unavailable", diagnostic, evidence=evidence)
    if stage in ("compile", "elaborate") and re.search(r"(?:ERROR|FATAL).*tb_\d+\.sv", logs, re.I):
        return ToolResult("unknown", "Frozen testbench needs review; RTL repair stopped. " + diagnostic,
                          evidence=evidence)
    if "Synthesis produced an empty design" in logs or "Latches require explicit design review" in logs:
        return ToolResult("unknown", "Local synthesis policy requires review; do not rewrite RTL to bypass it. " + diagnostic,
                          evidence=evidence)
    return ToolResult("failed", "Check against original requirements; test oracle is model-generated.\n" + diagnostic,
                      True, evidence)
