"""Freeze a specification-configured testbench through the T03 -> T04 -> T05 tools.

The model supplies a configuration; these tools decide what the testbench checks and emits
its SystemVerilog. Candidate RTL never enters here, so a candidate can neither influence its
own oracle nor turn a configuration defect into a DUT rejection.
"""

import hashlib
import json
from pathlib import Path
import re
import time

from agent.models.base import Model, ModelError
from agent.run.context_metrics import context_manifest, with_reported_usage
from agent.run.events import Events
from agent.run.workspace import Workspace
from agent.tools import rtl
from agent.tools.testbench.validate import (SCHEMA_PATH, SUPPORTED_LIBRARY_VERSION, validate_config,
                                         VERSION as VALIDATE_VERSION)
from agent.tools.testbench.evaluate import evaluate, config_sha256, VERSION as EVALUATE_VERSION
from agent.tools.testbench.build import build_testbench, VERSION as BUILD_VERSION
from agent.tools.testbench.assembly import expand_testbench_request
from agent.tools.testbench.form import (SYSTEM as FORM_SYSTEM, complete_testbench_form,
                                       prepare_testbench_form)
from agent.verification.base import ToolResult
from agent.verification.selftest import (CONFIG_SYSTEM, TESTBENCH_TOP, TestbenchArtifact,
                                         TestbenchError, check_testbench_source)

CONFIG_TOOL_VERSIONS = {"validate": VALIDATE_VERSION, "evaluate": EVALUATE_VERSION,
                        "build": BUILD_VERSION}
CONFIG_PURPOSE = "selftest_config"


class ConfiguredSelftestError(TestbenchError):
    """One pipeline stage refused to continue; nothing was frozen and no DUT was verified."""

    def __init__(self, message: str, *, stage: str, findings=(), evidence_ref=None, summary=""):
        super().__init__(message)
        self.stage = stage
        self.findings = tuple(findings)
        self.evidence_ref = evidence_ref
        self.summary = summary


def _canonical(value) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _archive_evidence(workspace: Workspace, name: str, result: ToolResult) -> str:
    """Retain the typed findings and the tool's own summary before stopping the sequence."""
    reference = f"selftest/{name}.json"
    workspace.write(reference, _canonical({
        "status": result.status, "summary": result.summary,
        "retryable": result.retryable, "evidence": result.evidence}))
    return reference


def _refuse(stage: str, result: ToolResult, reference: str):
    findings = tuple(result.evidence.get("findings") or ())
    raise ConfiguredSelftestError(
        f"Configured self-test stopped at {stage}: {result.summary}",
        stage=stage, findings=findings, evidence_ref=reference, summary=result.summary)


# A declaration rebuilt from the validated config so the existing textual port tool can
# compare it with the host interface. This is not a DUT check and never reads a candidate.
def _config_declaration(ports, top: str) -> str:
    rows = []
    for port in ports:
        width = port["width"]
        range_text = "" if width == 1 else f"[{width - 1}:0] "
        sign = "signed " if port.get("signed") else ""
        rows.append(f"  {port['direction']} {sign}{range_text}{port['name']}")
    return f"module {top} (\n" + ",\n".join(rows) + "\n);\nendmodule\n"


def _checklist(config) -> tuple[dict, ...]:
    """Labels derive from configured check IDs and requirement IDs, never from invented passes."""
    grouped: dict[str, dict] = {}
    order: list[str] = []
    for requirement in config["requirements"]:
        identifier = requirement["id"]
        grouped[identifier] = {"id": identifier, "requirement": requirement["text"],
                               "checks": [], "evidence_kind": requirement["evidence_kind"]}
        order.append(identifier)
    for check in config["checks"]:
        requirement_id = check["requirement_id"]
        if requirement_id not in grouped:
            raise TestbenchError(f"Check {check['id']} cites unknown requirement {requirement_id}")
        grouped[requirement_id]["checks"].append(f"{check['id']}:{check['kind']}")
    for identifier in order:
        item = grouped[identifier]
        if item["checks"]:
            continue
        if item["evidence_kind"] == "runtime_check":
            # A runtime requirement without an emitted assertion must stay visible as a gap.
            item["checks"].append("uncovered:no_executable_check_emitted")
        else:
            # Structural and static-gate evidence is real but was never a simulation assertion.
            item["checks"].append(f"{item['evidence_kind']}:no_dynamic_assertion")
    return tuple(grouped[identifier] for identifier in order)


def freeze_configured_testbench(config, *, prompt: str, design_top: str, interface: str,
                                archive: Path, events: Events,
                                tb_top: str = TESTBENCH_TOP) -> TestbenchArtifact:
    """Run validate -> evaluate -> build, then freeze config, evidence, SV and manifest.

    Any stage that does not return `passed` stops here with retained findings. Failure is
    never expressed as an empty passing artifact and never as a DUT rejection.
    """
    if not isinstance(config, dict):
        raise TestbenchError("Configured self-test needs a JSON object")
    if tb_top != TESTBENCH_TOP:
        raise TestbenchError("Configured self-test must freeze the existing testbench top")
    workspace = Workspace(archive)

    validation = validate_config(config, prompt)
    if validation.status != "passed":
        reference = _archive_evidence(workspace, "validation", validation)
        _refuse("validate", validation, reference)
    events.emit("selftest_config", "validated", stage="validate",
                version=VALIDATE_VERSION, rules_checked=validation.evidence.get("rules_checked"))

    declared_top = (config.get("interface") or {}).get("design_top")
    if declared_top != design_top:
        raise ConfiguredSelftestError(
            "Configured self-test stopped before evaluation: configuration design_top "
            f"{declared_top!r} does not match the host top {design_top!r}",
            stage="design_top", summary="design_top mismatch")

    # Port agreement is checked against the host interface when one exists; without one the
    # existing tool stays advisory and T03's recorded confidence is not upgraded.
    port_check = rtl.check_interface(
        _config_declaration(config["interface"]["ports"], design_top), prompt, interface, design_top)
    port_source = "interface" if interface.strip() else "prompt_advisory"
    events.emit("selftest_config", "port_check", status=port_check.status,
                source=port_source, summary=port_check.summary)
    if interface.strip() and port_check.status != "passed":
        # The host supplied an interface, so a contradiction or an unparseable port list cannot
        # be frozen as an oracle; guessing would silently narrow what the checks claim.
        raise ConfiguredSelftestError(
            f"Configured self-test stopped before evaluation: interface port check is "
            f"{port_check.status}: {port_check.summary}",
            stage="interface", summary=port_check.summary)

    evaluation = evaluate(config)
    if evaluation.status != "passed":
        reference = _archive_evidence(workspace, "evaluation", evaluation)
        _refuse("evaluate", evaluation, reference)

    build = build_testbench(config, evaluation, tb_top=tb_top)
    if build.status != "passed":
        reference = _archive_evidence(workspace, "build", build)
        _refuse("build", build, reference)

    source = build.evidence.get("source")
    check_testbench_source(source, design_top=design_top)

    config_path = workspace.write("selftest/config.json", json.dumps(config, indent=2) + "\n")
    config_file_sha256 = hashlib.sha256(config_path.read_bytes()).hexdigest()
    workspace.write("selftest/validation.json", _canonical({
        "status": validation.status, "summary": validation.summary, "evidence": validation.evidence}))
    workspace.write("selftest/evaluation.json", _canonical({
        "status": evaluation.status, "summary": evaluation.summary,
        "config_sha256": evaluation.evidence.get("config_sha256"),
        "cycles": evaluation.evidence.get("cycles"),
        "expectation_count": len(evaluation.evidence.get("expectations") or []),
        "check_schedule_entries": len(evaluation.evidence.get("check_schedule") or [])}))
    workspace.write("selftest/build.json", _canonical({
        "status": build.status, "summary": build.summary,
        "evidence": {key: value for key, value in build.evidence.items() if key != "source"}}))

    requirements = _checklist(config)
    path = workspace.write(f"selftest/{tb_top}.sv", source)
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    if digest != build.evidence["sha256"]:
        raise TestbenchError("Frozen source differs from the built source")

    provenance = config.get("provenance") or {}
    # origin records who authored the configuration; method records that the SV was emitted
    # deterministically by the tools. An uninvoked model must not be reported as model origin.
    origin = "model" if (provenance.get("generated_by") or {}).get("actually_invoked") else "human"
    workspace.write("selftest/manifest.json", _canonical({
        "schema_version": 1, "method": "configured", "top": tb_top,
        "origin": origin,
        "tool_versions": CONFIG_TOOL_VERSIONS, "config_schema_version": config.get("schema_version"),
        "prompt_text_sha256": hashlib.sha256(prompt.encode("utf-8")).hexdigest(),
        "config_sha256": build.evidence["config_sha256"],
        "config_file_sha256": config_file_sha256,
        "config_path": str(config_path), "sha256": digest,
        "interface_confidence": provenance.get("interface_confidence"),
        "interface_origin": provenance.get("interface_origin"),
        "port_check": {"status": port_check.status, "source": port_source},
        "watchdog_ns": build.evidence.get("watchdog_ns"),
        "check_plans": build.evidence.get("check_plans"),
        "emitted_assertions": build.evidence.get("emitted_assertions"),
        "max_log_bytes": build.evidence.get("max_log_bytes"),
        "requirements": requirements,
        "coverage": "configured_requirements_unreviewed",
        "functional_correctness": "not_verified", "frozen": True}))
    events.emit("selftest", "frozen", sha256=digest, requirements=len(requirements),
                method="configured", config_sha256=build.evidence["config_sha256"],
                config_file_sha256=config_file_sha256,
                coverage="configured_requirements_unreviewed")
    return TestbenchArtifact(path, digest, requirements, tb_top, origin,
                             method="configured", config_path=config_path,
                             config_sha256=build.evidence["config_sha256"],
                             config_file_sha256=config_file_sha256,
                             max_log_bytes=build.evidence["max_log_bytes"])


def _config_schema_text() -> str:
    """Render the model-owned reply shape; the full schema still validates host completion."""
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    provenance = schema["definitions"]["provenance"]
    # These facts are always supplied by _host_provenance, never trusted from a model.
    # Keep every model-owned field and constraint, including optional source metadata.
    for name in ("prompt_text_sha256", "generated_by", "builder"):
        del provenance["properties"][name]
        provenance["required"].remove(name)
    return _canonical(schema)


def _json_object(content: str):
    fenced = re.fullmatch(r"\s*```json\s*\n(.*?)```\s*", content, re.S)
    try:
        payload = json.loads(fenced[1] if fenced else content)
    except (ValueError, TypeError):
        raise TestbenchError("Configuration response must be a JSON object") from None
    if not isinstance(payload, dict):
        raise TestbenchError("Configuration response must be an object")
    return payload


def _host_provenance(config, *, prompt: str, reply) -> dict:
    """Record only facts the host owns: prompt identity, the model actually called, usage."""
    provenance = config.get("provenance")
    if not isinstance(provenance, dict):
        raise TestbenchError("Configuration response is missing a provenance object")
    provenance["prompt_text_sha256"] = hashlib.sha256(prompt.encode("utf-8")).hexdigest()
    provenance["generated_by"] = {
        "model_id": (reply.model or "unknown-model")[:128],
        "actually_invoked": True,
        "params": {"purpose": CONFIG_PURPOSE, "finish_reason": reply.finish_reason,
                   "tokens_in": reply.tokens_in, "tokens_out": reply.tokens_out,
                   "cached_tokens_in": reply.cached_tokens_in,
                   "cache_write_tokens_in": reply.cache_write_tokens_in}}
    # The tools, not the model, emit the testbench, so the builder identity is a host fact.
    provenance["builder"] = {"name": "fodex-config-selftest", "version": VALIDATE_VERSION,
                             "library_version": SUPPORTED_LIBRARY_VERSION}
    return config


def generate_configuration(model: Model, *, prompt: str, interface: str, design_top: str,
                           archive: Path, events: Events, timeout: float, max_tokens: int,
                           context_chars: int, context_tokens: int | None = None,
                           request_format: str = "full") -> dict:
    """Ask the model for a configuration only; no candidate RTL is ever supplied or requested."""
    if request_format not in ("full", "assembly"):
        raise ValueError("request_format must be full or assembly")
    workspace = Workspace(archive)
    form = None
    if request_format == "assembly":
        form = prepare_testbench_form(prompt_text=prompt, host_interface=interface,
                                      design_top=design_top)
        workspace.write("selftest/form.json", _canonical(form))
        instructions = "Testbench fill-in form:\n" + _canonical(form) + "\n"
    else:
        instructions = "Configuration schema:\n" + _config_schema_text() + "\n"
    policy = FORM_SYSTEM if form is not None else CONFIG_SYSTEM
    sections = [
        ("system", "selftest_config_system_policy", policy),
        ("user", "testbench_form" if form is not None else "configuration_schema", instructions),
        ("user", "required_dut_top", f"Required DUT top: {design_top}\n"),
        ("user", "original_specification", f"Original specification:\n{prompt}\n"),
        ("user", "explicit_interface", f"Explicit interface:\n{interface}"),
    ]
    manifest = context_manifest(sections, max_chars=context_chars,
                                max_estimated_tokens=context_tokens,
                                reusable_prefix_sections=2)
    if manifest["over_budget"]:
        events.emit("llm_context", "rejected", purpose=CONFIG_PURPOSE, context_manifest=manifest)
        raise TestbenchError("Configured self-test context exceeds budget")
    user = "".join(text for role, _, text in sections if role == "user")
    messages = [{"role": "system", "content": policy}, {"role": "user", "content": user}]
    events.emit("llm", "started", purpose=CONFIG_PURPOSE, context_manifest=manifest)
    call_started = time.monotonic()
    try:
        reply = model.complete(messages, timeout=timeout, max_tokens=max_tokens)
    except ModelError as exc:
        events.emit("llm", "result", purpose=CONFIG_PURPOSE, rc=1, reason=str(exc),
                    elapsed_s=time.monotonic() - call_started,
                    context_manifest=manifest)
        raise
    measured_context = with_reported_usage(
        manifest, tokens_in=reply.tokens_in, tokens_out=reply.tokens_out,
        cached_tokens_in=reply.cached_tokens_in,
        cache_write_tokens_in=reply.cache_write_tokens_in)
    events.emit("llm", "result", purpose=CONFIG_PURPOSE, tokens_in=reply.tokens_in,
                tokens_out=reply.tokens_out, finish_reason=reply.finish_reason,
                cached_tokens_in=reply.cached_tokens_in,
                cache_write_tokens_in=reply.cache_write_tokens_in,
                model=reply.model, elapsed_s=time.monotonic() - call_started,
                context_manifest=measured_context)
    workspace.write("selftest/config-generation.json", json.dumps(
        {"messages": messages, "response": reply.content,
         "finish_reason": reply.finish_reason,
         "request_format": request_format,
         "context_manifest": measured_context}, indent=2))
    if reply.finish_reason != "stop":
        raise TestbenchError("Configured self-test generation was incomplete")
    payload = _json_object(reply.content)
    if request_format == "assembly" and "schema_version" not in payload:
        workspace.write("selftest/request.json", json.dumps(payload, indent=2, ensure_ascii=False))
        if not ('ports' in payload and 'params' in payload):
            completed = complete_testbench_form(payload, form)
            reference = _archive_evidence(workspace, "form-completion", completed)
            if completed.status != 'passed':
                _refuse('form', completed, reference)
            payload = completed.evidence['request']
        expanded = expand_testbench_request(payload, prompt_text=prompt,
                                           host_interface=interface, design_top=design_top)
        reference = _archive_evidence(workspace, "expansion", ToolResult(
            expanded.status, expanded.summary, expanded.retryable,
            {k: v for k, v in expanded.evidence.items() if k != "configuration"}))
        events.emit("selftest_config", "expanded", status=expanded.status,
                    assembly=expanded.evidence.get("assembly"), evidence_ref=reference)
        if expanded.status != "passed":
            _refuse("expand", expanded, reference)
        payload = expanded.evidence["configuration"]
    # Full configuration responses remain accepted for recorded callers and replay.
    # They still pass the unmodified full validation/evaluation/build pipeline.
    return _host_provenance(payload, prompt=prompt, reply=reply)


def generate_configured_testbench(model: Model, *, prompt: str, interface: str, design_top: str,
                                  archive: Path, events: Events, timeout: float, max_tokens: int,
                                  context_chars: int, context_tokens: int | None = None,
                                  tb_top: str = TESTBENCH_TOP) -> TestbenchArtifact:
    """One configuration call, then the deterministic freeze; the single Runtime entry."""
    config = generate_configuration(model, prompt=prompt, interface=interface,
                                    design_top=design_top, archive=archive, events=events,
                                    timeout=timeout, max_tokens=max_tokens,
                                    context_chars=context_chars, context_tokens=context_tokens,
                                    request_format="assembly")
    return freeze_configured_testbench(config, prompt=prompt, design_top=design_top,
                                       interface=interface, archive=archive, events=events,
                                       tb_top=tb_top)
