"""Generate a specification-derived testbench once, then freeze its identity."""

from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import re
import time

from agent.models.base import Model, ModelError
from agent.run.context_metrics import context_manifest, with_reported_usage
from agent.tools.rtl import code_tokens, strip_comments
from agent.run.workspace import Workspace
from agent.run.events import Events


TESTBENCH_TOP = "tb_fodex"
# 自测试台生成提示词：驱动大模型只根据需求规格编写带看门狗与自检断言的独立 Testbench
SYSTEM = """Design a self-checking SystemVerilog testbench from the specification only.
You cannot see the DUT implementation. Derive expected behavior independently.
Return one JSON object with keys requirements and testbench, without prose.
requirements is a nonempty array of {id, requirement, checks}, where checks is a
nonempty array of test labels. Cover reset, normal operation, disabled controls,
boundaries, priority and specified timing. Do not invent unspecified behavior.
testbench is a complete SystemVerilog string declaring exactly module tb_fodex.
Instantiate the required DUT using named ports. Catch X/Z using case inequality
or assertions. Drive sequential inputs before the active edge, sample after NBA.
Include a dedicated watchdog block shaped exactly as:
initial begin #100000; $fatal(1, "watchdog"); end
Choose a positive numeric delay appropriate to the specification and test length.
Use $fatal(1, ...) on any failed check.
Print exactly FODEX_TB_PASS only after every check passed, then $finish.
Use `timescale 1ns/1ps. No external files, includes, shell calls, DPI or VPI.
No DUT implementation or substitute DUT. The testbench will be immutable.
"""

# 配置式自测生成提示词：模型只产出配置 JSON，结构由唯一 schema 约束，此处仅补充语义指导
CONFIG_SYSTEM = """Author one testbench configuration JSON object for the design described below.
You do not write SystemVerilog, Python, or the DUT; the tools emit the testbench from your
configuration and compute the expected values independently of any implementation.
Field names, types and enumerations come only from the schema you are given. Do not invent
keys, values or structures, and do not restate the schema.
Express every specified behaviour: reset, enables and disabled controls, boundaries,
priority, handshake, ranges and stated timing. Omit nothing that the specification requires
and add nothing it does not state. Each requirement quote must be a byte-exact contiguous
substring of the specification text you are given.
Report the interface truthfully. Set interface_origin and interface_confidence to what the
specification actually supports; if the port list is partial or uncertain, mark it partial or
ambiguous instead of guessing.
Omitting a block the design class needs is rejected before anything runs: a sequential design
must supply clocking (clock port, active edge, period, reset port with polarity, sync/async mode,
assert cycles, release phase and value, drive and compare phases); a combinational design must not
declare clocking.
Drive inputs with the schedule's pattern kinds (const, sequence, counter, toggle, hold, random,
net) over cycle ranges, reusing a small named constants set. Never create one constant per cycle
or per value; prefer a few long schedule entries over many tiny ones, because only one complete
JSON object that fits the output budget can be checked.
The host overwrites provenance.prompt_text_sha256, provenance.generated_by and
provenance.builder with its own facts, so do not spend the response on them.
Return exactly one JSON object and no prose, comments or markdown fences."""


class TestbenchError(ValueError):
    """Generation failed a structural check; no behavior was verified."""


# 冻结测试台产物数据类：记录代码路径、SHA-256 校验和及需求列表，防动态篡改
@dataclass(frozen=True)
class TestbenchArtifact:
    path: Path
    sha256: str
    requirements: tuple[dict, ...]
    top: str = TESTBENCH_TOP
    origin: str = "model"
    # "generated" = the model wrote the SystemVerilog; "configured" = the tool emitted it
    # from a validated configuration. origin stays the true authorship of the configuration.
    method: str = "generated"
    config_path: Path | None = None
    # Semantic hash of the canonical configuration JSON, kept distinct from the hash of the
    # bytes written to disk so re-indented or re-newlined files cannot masquerade as a change.
    config_sha256: str | None = None
    config_file_sha256: str | None = None
    # Console-log budget supplied by the configuration pipeline. None keeps the pre-existing
    # generate-mode log behaviour untouched.
    max_log_bytes: int | None = None

    # 完整性校验：比对磁盘文件的 SHA-256 是否发生变动
    def check_integrity(self):
        if hashlib.sha256(self.path.read_bytes()).hexdigest() != self.sha256:
            raise TestbenchError("Frozen testbench changed; verification stopped")
        if self.config_path is not None and self.config_file_sha256 is not None:
            if hashlib.sha256(self.config_path.read_bytes()).hexdigest() != self.config_file_sha256:
                raise TestbenchError("Frozen configuration changed; verification stopped")


# An explicit $isunknown monitor is X/Z aware on its own; it does not need a !==/=== compare.
XZ_AWARE = re.compile(r"!==|===|\bassert\s*\(|\$isunknown\s*\(")

# Structural safety rules shared by every source this layer freezes, whether a model wrote it
# or the configuration pipeline emitted it. Guards the file, not the oracle's meaning.
def check_testbench_source(source: str, *, design_top: str) -> str:
    if not isinstance(source, str) or not 1 <= len(source) <= 100_000:
        raise TestbenchError("Missing or oversized testbench source")
    clean = code_tokens(source)
    modules = re.findall(r"\bmodule\s+([A-Za-z_]\w*)", clean)
    if modules != [TESTBENCH_TOP] or len(re.findall(r"\bendmodule\b", clean)) != 1:
        raise TestbenchError("Exactly one tb_fodex module is required; do not define the DUT")
    if not re.search(r"\b" + re.escape(design_top) + r"\s+(?:#\s*\(.*?\)\s*)?\w+\s*\(", clean, re.S):
        raise TestbenchError("The expected DUT must be instantiated")
    allowed = {"display", "fatal", "finish", "time", "signed", "unsigned", "clog2", "bits",
               "isunknown", "urandom", "urandom_range", "random"}
    if set(re.findall(r"\$(\w+)", clean)) - allowed or re.search(r'`include\b|\bDPI\b', clean):
        raise TestbenchError("Testbench uses unsupported external or system operations")
    # $fatal、$finish 和 # 必须写在代码里，只在注释或字符串里提到不算。
    # FODEX_TB_PASS 是要打印出来的文字，因此检查它时要保留字符串内容。
    if (not all(token in clean for token in ("$fatal", "$finish", "#"))
            or "FODEX_TB_PASS" not in strip_comments(source)):
        raise TestbenchError("Missing failure, completion, or finite-time constructs")
    if not XZ_AWARE.search(clean):
        raise TestbenchError("An X/Z-aware comparison or assertion is required")
    watchdog = re.search(r"\binitial\s+begin\s*(?::\s*\w+\s*)?#\s*(\d+(?:\.\d+)?)\s*;\s*\$fatal\s*\(", clean)
    if not watchdog or float(watchdog[1]) <= 0:
        raise TestbenchError("A dedicated finite-delay fatal watchdog is required")
    return clean


# 解析模型生成的 JSON 测试台，校验看门狗延时、断言及例化顶层是否合规
def parse_testbench(content: str, *, design_top: str) -> tuple[str, tuple[dict, ...]]:
    fenced = re.fullmatch(r"\s*```json\s*\n(.*?)```\s*", content, re.S)
    try:
        payload = json.loads(fenced[1] if fenced else content)
    except (ValueError, TypeError):
        raise TestbenchError("Testbench response must be a JSON object") from None
    if not isinstance(payload, dict):
        raise TestbenchError("Testbench response must be an object")
    requirements, source = payload.get("requirements"), payload.get("testbench")
    if not isinstance(requirements, list) or not 1 <= len(requirements) <= 100:
        raise TestbenchError("Missing bounded requirement checklist")
    ids = set()
    for item in requirements:
        if not isinstance(item, dict) or set(item) != {"id", "requirement", "checks"}:
            raise TestbenchError("Malformed requirement record")
        if not all(isinstance(item[key], str) and item[key].strip() and len(item[key]) <= 2000
                   for key in ("id", "requirement")):
            raise TestbenchError("Requirement ID and description must be nonempty")
        if item["id"] in ids:
            raise TestbenchError("Duplicate requirement ID")
        ids.add(item["id"])
        if not isinstance(item["checks"], list) or not 1 <= len(item["checks"]) <= 100 or not all(
                isinstance(label, str) and label.strip() and len(label) <= 200 for label in item["checks"]):
            raise TestbenchError("Requirement checks must be nonempty labels")
    check_testbench_source(source, design_top=design_top)
    # These checks are structural hints only, not proof of a meaningful oracle.
    return source.rstrip() + "\n", tuple(requirements)


# 调度大模型生成自测试台，并在归档区冻结落盘（计算不可篡改 SHA-256 哈希）
def generate_testbench(model: Model, *, prompt: str, interface: str, design_top: str,
                       archive: Path, events: Events, timeout: float,
                       max_tokens: int, context_chars: int,
                       context_tokens: int | None = None) -> TestbenchArtifact:
    sections = [
        ("system", "testbench_system_policy", SYSTEM),
        ("user", "required_dut_top", f"Required DUT top: {design_top}\n"),
        ("user", "original_specification", f"Original specification:\n{prompt}\n"),
        ("user", "explicit_interface", f"Explicit interface:\n{interface}"),
    ]
    manifest = context_manifest(
        sections, max_chars=context_chars,
        max_estimated_tokens=context_tokens)
    if manifest["over_budget"]:
        events.emit("llm_context", "rejected", purpose="testbench",
                    context_manifest=manifest)
        raise TestbenchError("Testbench context exceeds budget")
    user = "".join(text for role, _, text in sections if role == "user")
    messages = [{"role": "system", "content": SYSTEM}, {"role": "user", "content": user}]
    events.emit("llm", "started", purpose="testbench", context_manifest=manifest)
    call_started = time.monotonic()
    try:
        reply = model.complete(messages, timeout=timeout, max_tokens=max_tokens)
    except ModelError as exc:
        events.emit("llm", "result", purpose="testbench", rc=1, reason=str(exc),
                    elapsed_s=time.monotonic() - call_started,
                    context_manifest=manifest)
        raise
    measured_context = with_reported_usage(
        manifest, tokens_in=reply.tokens_in, tokens_out=reply.tokens_out,
        cached_tokens_in=reply.cached_tokens_in,
        cache_write_tokens_in=reply.cache_write_tokens_in)
    events.emit("llm", "result", purpose="testbench", tokens_in=reply.tokens_in,
                tokens_out=reply.tokens_out, finish_reason=reply.finish_reason,
                cached_tokens_in=reply.cached_tokens_in,
                cache_write_tokens_in=reply.cache_write_tokens_in,
                model=reply.model, elapsed_s=time.monotonic() - call_started,
                context_manifest=measured_context)
    workspace = Workspace(archive)
    workspace.write("selftest/generation.json", json.dumps(
        {"messages": messages, "response": reply.content,
         "finish_reason": reply.finish_reason,
         "context_manifest": measured_context}, indent=2))
    if reply.finish_reason != "stop":
        raise TestbenchError("Testbench generation was incomplete")
    source, requirements = parse_testbench(reply.content, design_top=design_top)
    path = workspace.write("selftest/tb_fodex.sv", source)
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    workspace.write("selftest/manifest.json", json.dumps({
        "schema_version": 1, "sha256": digest, "top": TESTBENCH_TOP, "origin": "model",
        "requirements": requirements, "coverage": "model_proposed_unreviewed",
        "functional_correctness": "not_verified", "frozen": True,
    }, indent=2))
    events.emit("selftest", "frozen", sha256=digest, requirements=len(requirements),
                coverage="model_proposed_unreviewed")
    return TestbenchArtifact(path, digest, requirements)
