"""Bounded professional source checks using an isolated pyslang process."""

import hashlib
import json
from pathlib import Path
import re

from agent.tools.execution.native import execute
from agent.tools.rtl import code_tokens, source_excerpt_span
from agent.tools.types import ToolResult


def check_source(source: Path, *, top: str, timeout: float, python: str) -> ToolResult:
    source = source.resolve()
    code = source.read_bytes().decode("utf-8")
    digest = hashlib.sha256(code.encode("utf-8")).hexdigest()
    work = source.parent / "slang"
    report_path, log = work / "report.json", work / "stderr.log"
    evidence = {"tool": "pyslang", "source_sha256": digest,
                "report_path": str(report_path), "log_path": str(log)}
    if timeout <= 0:
        return ToolResult("unavailable", "No time remains for pyslang", evidence=evidence)
    try:
        work.mkdir(exist_ok=True)
        result = execute([python, "-I", "-B", str(Path(__file__).with_name("slang_worker.py")),
                          str(source.resolve()), top], cwd=work, log=report_path,
                         stderr_log=log, timeout=timeout)
    except OSError as exc:
        return ToolResult("unavailable", f"Cannot start pyslang: {exc}", evidence=evidence)
    evidence.update(elapsed_s=result.elapsed_s, timed_out=result.timed_out,
                    cleanup_error=result.cleanup_error, returncode=result.returncode)
    if result.timed_out or result.cleanup_error or result.returncode != 0:
        return ToolResult("unavailable", "pyslang did not complete; inspect retained tool logs",
                          evidence=evidence)
    try:
        report = json.loads(report_path.read_text(encoding="utf-8"))
        if (report["schema_version"] != 1 or report["tool"] != "pyslang"
                or report["source_sha256"] != digest
                or report["top"] != top or report["version"] != "12.0.0"
                or not isinstance(report["diagnostics"], list)):
            raise ValueError("Unexpected pyslang report identity")
        records = report["diagnostics"]
        if any(not isinstance(d, dict) or d.get("severity") not in ("error", "warning", "note")
               or not isinstance(d.get("message"), str) or not d["message"].strip()
               or not isinstance(d.get("code"), str) or not d["code"]
               or (d.get("offset") is not None
                   and (type(d["offset"]) is not int or not 0 <= d["offset"] <= len(code)))
               or (d.get("declaration_offset") is not None
                   and (type(d["declaration_offset"]) is not int
                        or not 0 <= d["declaration_offset"] < len(code)))
               or ("compiler_diagnostic" in d and (not isinstance(d["compiler_diagnostic"], str)
                                                  or not d["compiler_diagnostic"].strip()))
               for d in records):
            raise ValueError("Invalid pyslang diagnostics")
    except (OSError, ValueError, KeyError, TypeError):
        return ToolResult("unknown", "Invalid pyslang report; inspect retained tool logs",
                          evidence=evidence)
    evidence.update(version=report["version"], diagnostics=records,
                    fatal_errors=report.get("fatal_errors", False))
    evidence["loop_contexts"] = report.get("loop_contexts", [])
    errors = [d for d in records if d["severity"] == "error"]
    if not errors:
        return ToolResult("passed", "pyslang compilation and analysis completed; "
                          f"{len(records)} advisory diagnostics retained", evidence=evidence)
    clean = code_tokens(code)
    negative_literals = tuple(re.finditer(
        r"(?<![\w$])(?P<bits>\d{1,4})\s*'\s*s\s*d\s*-\s*(?P<digits>\d[\d_]{0,31})(?![\w$])",
        clean, re.I))
    bare_signed = tuple(re.finditer(
        r"(?:\bbegin|;)\s*(?P<declaration>signed\s*\[\s*\d{1,4}\s*:\s*\d{1,4}\s*\]"
        r"\s+[A-Za-z_$][A-Za-z0-9_$]*)(?=\s*(?:=|;))", clean))
    details, seen = [], set()
    all_spans, all_excerpts = [], []
    for error in errors:
        identity = (error["code"], error.get("offset"), error["message"],
                    json.dumps(error.get("ranges", []), sort_keys=True),
                    error.get("declaration_offset"), error.get("compiler_diagnostic"))
        # Without a source location, identical messages can refer to different objects.
        if error.get("offset") is not None and identity in seen:
            continue
        seen.add(identity)
        spans, excerpts = [], []
        for offset in (error.get("offset"), error.get("declaration_offset")):
            if offset is None:
                continue
            start, end = source_excerpt_span(code, offset, 1)
            span = {"start": start, "end": end}
            if span not in spans:
                spans.append(span)
                excerpts.append(code[start:end])
            if span not in all_spans:
                all_spans.append(span)
                all_excerpts.append(code[start:end])
        instruction = None
        name = error.get("identifier")
        if (error["code"] == "DiagCode(AssignToNet)" and error.get("output_net") is True
                and isinstance(name, str) and name and error.get("declaration_offset") is not None):
            instruction = (f"For reported output '{name}', choose a legal assignment form for the required behavior:\n"
                           "- Procedural assignment: declare a variable. Scalar example: "
                           "`output logic y; always_comb y = a;`.\n"
                           "- Continuous assignment: keep a net. Scalar example: "
                           "`output wire y; assign y = a;`.\n"
                           "Keep clocked, reset-dependent or state-holding logic in its process and correct "
                           "the target declaration. Use the port names, widths and behavior required by Original specification.")
        elif error["code"] == "DiagCode(UndeclaredIdentifier)":
            instruction = ("Check the reported name against the ports in Original specification and "
                           "the declarations in Current source. "
                           "Correct misspelled references to existing objects. For a genuinely missing object, "
                           "add a declaration only "
                           "when the specification and existing logic require a distinct object; determine "
                           "its width, type and driver from those requirements. Do not invent a new input "
                           "or replace the identifier with a constant to silence this error.")
        elif error["code"] == "DiagCode(ExpectedVectorDigits)" and type(error.get("offset")) is int:
            literal = next((match for match in negative_literals
                            if match.start() <= error["offset"] < match.end()), None)
            if literal is not None:
                canonical = f"-{literal['bits']}'sd{literal['digits']}"
                instruction = (
                    "Place unary minus before the complete signed decimal literal: "
                    f"use `{canonical}` for `{code[literal.start():literal.end()]}`. "
                    "Preserve its numeric value, width and signedness; do not change arithmetic "
                    "or clamping bounds or substitute a different binary pattern merely to fix syntax. "
                    "If the value does not fit that width, resolve its representation from Original "
                    "specification rather than arbitrarily widening a public port.")
        elif error["code"] == "DiagCode(ExpectedStatement)" and type(error.get("offset")) is int:
            declaration = next((match for match in bare_signed
                                if match.start("declaration") <= error["offset"] < match.end("declaration")), None)
            if declaration is not None:
                instruction = (
                    "`signed` is a qualifier, not a standalone variable datatype at this statement. "
                    "Use an explicit type such as `logic signed` before the existing packed range; "
                    "preserve that range and all numeric expressions. Recompute input-dependent values "
                    "with explicit per-evaluation assignments, not one-time variable initialization. "
                    "Keep unrelated behavior, arithmetic bounds and public ports unchanged.")
        details.append({"code": error["code"], "message": error["message"],
                        "source_sha256": digest, "source_spans": spans, "excerpts": excerpts,
                        "required_change": instruction,
                        **{key: error[key] for key in ("compiler_diagnostic", "declaration_offset",
                                                       "identifier", "offset")
                           if key in error}})
    evidence.update(diagnostic_code="FODEX-STATIC-SLANG-001", repair_errors=details,
                    source_spans=all_spans, excerpts=all_excerpts)
    summary = "\n\n".join(f"pyslang {item['code']}: {item['message']}"
                            + ("\nCode excerpt:\n" + item["excerpts"][0]
                               if item["excerpts"] else "") for item in details)
    return ToolResult("failed", summary, True, evidence)
