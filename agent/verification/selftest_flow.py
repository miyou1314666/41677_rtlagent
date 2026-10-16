"""Bridge frozen self-test artifacts to the existing Vivado evidence flow."""

from pathlib import Path
import json
import re

from agent.tools.vivado import candidate as native_candidate
from agent.tools.vivado.flow import ERROR_LINE, filesystem_error, tcl_resource_error
from agent.verification.candidate import availability
from agent.verification.base import ToolResult
from agent.verification.selftest import TestbenchArtifact
from agent.verification.vivado import check_design


# The emitted FODEX_CHECK line is our own key=value diagnostic, not RTL, so extracting its
# fields needs no Verilog parser. Values stay verbatim: attribution is a transcription here.
_CHECK_FIELD = re.compile(r"(id|req|cycle|compare_cycle|port|time|expected|actual)=(\S+)")
_CHECK_REQUIRED = ("id", "req", "cycle", "compare_cycle", "port", "expected", "actual")


def _metadata_diagnostics(report: dict) -> tuple[dict, ...]:
    """Causal lines the worker decided before truncating, with their original numbering."""
    recovered = []
    for item in report.get("stages", []):
        if not isinstance(item, dict):
            continue
        for key in ("first_check", "first_error", "filesystem_error", "tcl_resource_error"):
            record = item.get(key)
            if (isinstance(record, dict) and isinstance(record.get("text"), str)
                    and record["text"].strip()):
                recovered.append({"stage": item.get("name"), "kind": key,
                                  "line": record.get("line"), "text": record["text"].strip(),
                                  "log": item.get("log")})
    return tuple(recovered)


def _candidate_lines(logs: str, report: dict) -> tuple[tuple[str, int | None, str | None], ...]:
    """Retained log plus any pre-truncation line the retained window no longer carries."""
    lines = [(text, None, None) for text in logs.splitlines()]
    present = {text for text, _, _ in lines}
    for item in _metadata_diagnostics(report):
        if item["text"] in present:
            continue
        lines.append((item["text"], item["line"], item["log"]))
        present.add(item["text"])
    return tuple(lines)


def _check_failures(lines) -> tuple[dict, ...]:
    """Every printed finding is kept, even an incomplete one, so it can be refused by name."""
    failures = []
    for text, source_line, log_ref in lines:
        if "FODEX_CHECK id=" not in text:
            continue
        entry = dict(_CHECK_FIELD.findall(text))
        entry["source_line"] = source_line
        entry["log_ref"] = log_ref
        failures.append(entry)
    return tuple(failures)


def _config_identity(testbench: TestbenchArtifact):
    """Read the frozen configuration's own check -> requirement map; no second schema validator."""
    if testbench.config_path is None:
        return {}, {}
    try:
        config = json.loads(Path(testbench.config_path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}, {}
    owners = {}
    for check in config.get("checks") or []:
        if isinstance(check, dict) and isinstance(check.get("id"), str):
            owners[check["id"]] = check.get("requirement_id")
    requirements = {}
    for item in config.get("requirements") or []:
        if not isinstance(item, dict) or not isinstance(item.get("id"), str):
            continue
        requirements[item["id"]] = {
            "text": item.get("text"),
            "quotes": [quote.get("text") for quote in (item.get("source") or {}).get("quotes") or []
                       if isinstance(quote, dict) and quote.get("text")]}
    return owners, requirements


def _split_findings(failures, owners, requirements):
    """A finding is candidate evidence only when the frozen configuration actually declares it."""
    valid, refused = [], []
    for item in failures:
        missing = [key for key in _CHECK_REQUIRED if not item.get(key)]
        cited = item.get("id")
        if missing or cited not in owners:
            refused.append({"reason": "incomplete_fields" if missing else "unknown_check_id",
                            "missing": missing, "id": cited, "raw": dict(item)})
            continue
        declared = owners[cited]
        if item.get("req") not in requirements or declared != item.get("req"):
            refused.append({"reason": ("unknown_requirement" if item.get("req") not in requirements
                                       else "requirement_mismatch"),
                            "id": cited, "declared_requirement": declared,
                            "cited_requirement": item.get("req")})
            continue
        requirement = requirements[item["req"]]
        valid.append({**item, "requirement_text": requirement.get("text"),
                      "requirement_quotes": requirement.get("quotes"),
                      "attribution": "mismatch against an unreviewed configuration"})
    return tuple(valid), tuple(refused)


# flow.py stages every input as "<role>_<index><suffix>", so a diagnostic that names such a
# file identifies which input it blames. This reads our own staging convention, not Verilog.
_STAGED_TOKEN = re.compile(r"\b(rtl|tb|xdc)_\d+\.[A-Za-z]+")


def _referenced_roles(scan_text: str, report: dict) -> set[str]:
    """Which staged input roles the diagnostic actually points at."""
    # Parsing/progress lines mention both input roles even when only one caused the error.
    # A filename on such a line is not evidence of responsibility.
    scan_text = "\n".join(line for line in scan_text.splitlines()
                          if ERROR_LINE.search(line)
                          or re.match(r"\s*(?:ERROR|FATAL)\b", line, re.I))
    roles = set(_STAGED_TOKEN.findall(scan_text))
    for item in report.get("inputs", []):
        if not isinstance(item, dict) or item.get("role") not in ("rtl", "tb", "xdc"):
            continue
        for key in ("staged", "name"):
            filename = item.get(key)
            if isinstance(filename, str) and Path(filename).name in scan_text:
                roles.add(item["role"])
    return roles


def _requirement_identity(testbench: TestbenchArtifact) -> dict[str, dict]:
    """Map a check id to its requirement text and prompt quotes from the frozen configuration."""
    _, requirements = _config_identity(testbench)
    return requirements


# A configured pass must be backed by every stage, an integer zero return code, its marker and
# its artifacts. A passed claim missing any of that is an incomplete report, not a verified DUT.
def _success_is_complete(report: dict) -> bool:
    stages = report.get("stages") or []
    names = [item.get("name") for item in stages]
    if names != ["preflight", "compile", "elaborate", "simulate", "synthesize"]:
        return False
    for item in stages:
        code = item.get("returncode")
        if isinstance(code, bool) or not isinstance(code, int) or code != 0:
            return False
        if item.get("success") is not True or item.get("timed_out") or item.get("cleanup_error"):
            return False
        if item.get("marker_found") is not True or item.get("missing_artifacts"):
            return False
    return bool(report.get("result_file"))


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
                          allow_latches=allow_latches,
                          max_log_bytes=testbench.max_log_bytes)
    testbench.check_integrity()
    configured = testbench.method == "configured"
    coverage = ("configured_requirements_unreviewed" if configured
                else "model_proposed_unreviewed")
    oracle = ("tool-emitted configuration, requirements unreviewed" if configured
              else "model-generated testbench")
    evidence = {"report": report, "result_file": report["result_file"],
                "testbench_origin": testbench.origin, "testbench_method": testbench.method,
                "testbench_sha256": testbench.sha256, "coverage": coverage}
    if configured:
        evidence.update({"config_sha256": testbench.config_sha256,
                         "config_file_sha256": testbench.config_file_sha256,
                         "max_log_bytes": testbench.max_log_bytes})
    stage = report.get("current_stage")
    stage_logs = {
        item.get("name"): Path(item["log"]).read_text(encoding="utf-8", errors="replace")
        for item in report.get("stages", []) if item.get("name") and item.get("log")
    }
    logs = "\n".join(stage_logs.values())
    recovered = _metadata_diagnostics(report)
    recovered_text = "\n".join(item["text"] for item in recovered)
    scan_text = "\n".join(part for part in (logs, recovered_text) if part)
    environment_broken = (stage == "preflight"
                          or any(s.get("timed_out") or s.get("cleanup_error")
                                 for s in report.get("stages", []))
                          or native_candidate.license_failure(scan_text if configured else logs)
                          or "wall clock timeout" in report.get("error", "").lower())
    filesystem_broken = bool(filesystem_error(scan_text))
    resource_errors = []
    for record in report.get("stages", []):
        name = record.get("name")
        metadata = record.get("tcl_resource_error") or {}
        resource = tcl_resource_error(stage_logs.get(name, ""), name)
        if resource is None and isinstance(metadata, dict):
            resource = tcl_resource_error(metadata.get("text", ""), name)
        if resource:
            resource_errors.append(resource)
    environment_broken = environment_broken or filesystem_broken or bool(resource_errors)
    if (configured and environment_broken) or filesystem_broken or resource_errors:
        # Startup, version, part, license, timeout, cancellation and cleanup stay environment
        # outcomes even when a report also claims success; they are never a candidate failure.
        evidence["outcome_conflict"] = bool(report.get("success"))
        details = native_candidate.diagnostic_record(
            report.get("error", "") + "\n" + scan_text, stage=stage)
        report["diagnostic"] = details
        if resource_errors:
            details["tcl_resource_errors"] = resource_errors
        return ToolResult("unavailable", "Verification backend is unavailable: "
                                         + (details["summary"] or report.get("error")
                                            or "stage evidence incomplete"),
                          evidence=evidence)
    if report["success"]:
        if configured and not _success_is_complete(report):
            return ToolResult("unknown", "Configured self-test reported success without complete "
                                         "stage evidence", evidence=evidence)
        return ToolResult("passed", f"{testbench.origin}-origin self-test and synthesis passed; "
                                    f"official level unknown", evidence=evidence)
    failed_log = stage_logs.get(stage, "")
    if not failed_log:
        failed_record = next((item for item in report.get("stages", [])
                              if not item.get("success") and item.get("name")), None)
        if failed_record:
            stage = stage or failed_record["name"]
            failed_log = stage_logs.get(failed_record["name"], "")
    # The worker decided these lines on the complete log. Consume them instead of re-scanning
    # text whose middle has already been discarded.
    diagnostic_source = "\n".join(
        part for part in (report.get("error", ""), failed_log, recovered_text) if part)
    details = native_candidate.diagnostic_record(diagnostic_source, stage=stage)
    diagnostic = details["summary"] or f"{stage or 'verification'} failed without diagnostic output"
    details["summary"] = diagnostic
    report["diagnostic"] = details
    if environment_broken or stage == "preflight":
        return ToolResult("unavailable", diagnostic, evidence=evidence)
    if stage in ("compile", "elaborate") and re.search(r"(?:ERROR|FATAL).*tb_\d+\.sv", scan_text, re.I):
        # The exact "Frozen testbench needs review;" prefix is what verification_observation
        # matches to set owner=testbench, so both prefixes stay byte-identical.
        note = ("Frozen testbench needs review; the tool-emitted bench owns this failure; "
                "RTL repair stopped. " if configured else
                "Frozen testbench needs review; RTL repair stopped. ")
        return ToolResult("unknown", note + diagnostic, evidence=evidence)
    if ("Synthesis produced an empty design" in scan_text
            or "Latches require explicit design review" in scan_text):
        return ToolResult("unknown", "Local synthesis policy requires review; do not rewrite RTL to bypass it. " + diagnostic,
                          evidence=evidence)
    if configured:
        owners, requirements = _config_identity(testbench)
        valid, refused = _split_findings(_check_failures(_candidate_lines(logs, report)),
                                         owners, requirements)
        if refused:
            evidence["refused_findings"] = refused
            return ToolResult("unknown", "Frozen testbench needs review; a printed finding did "
                                         "not match the frozen configuration, so RTL repair "
                                         "stopped. " + diagnostic,
                              evidence=evidence)
        if valid:
            evidence["check_failures"] = valid
            # These keys are what verification_observation forwards into the repair context.
            details["requirement_ids"] = sorted({item["req"] for item in valid})
            details["expected"] = details.get("expected") or valid[0].get("expected")
            details["actual"] = details.get("actual") or valid[0].get("actual")
            report["diagnostic"] = details
            return ToolResult(
                "failed",
                f"Check mismatch against {oracle}; not an official wrong-answer verdict and the "
                f"test must not be edited to pass. " + diagnostic,
                True, evidence)
        # The missing-marker rule only means anything for the simulation stage: a compile,
        # elaborate or synthesis stop has not reached the point where a count could be printed.
        if stage == "simulate" and "FODEX_CHECKS=" not in scan_text:
            return ToolResult("unknown", "No configured check reached the log; watchdog or marker "
                                         "failure has no candidate cause. " + diagnostic,
                              evidence=evidence)
        if stage != "simulate":
            roles = _referenced_roles(scan_text, report)
            if "rtl" not in roles or "tb" in roles:
                # A tool-stage stop that does not name a staged RTL input is not candidate
                # evidence; guessing here would trigger an unfounded RTL repair.
                return ToolResult("unknown", "Tool-stage failure does not identify the candidate "
                                             "source; inspection required. " + diagnostic,
                                  evidence=evidence)
    return ToolResult("failed", f"Check against original requirements; test oracle is {oracle}.\n"
                                + diagnostic, True, evidence)
