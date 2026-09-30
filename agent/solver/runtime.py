"""Bounded single-model RTL generation with observable, host-controlled tools."""

# 依赖导入与类型定义
from dataclasses import asdict, dataclass
import hashlib
import json
from pathlib import Path
import time
from typing import Callable

from agent.models.base import Model, ModelError
from agent.verification.base import ToolResult
from agent.solver.candidates import extract_rtl
from agent.verification.rtl import review_text
from agent.run.workspace import Workspace
from agent.run.artifacts import RunArtifacts
from agent.context.prompts import infer_top, matched_lessons, messages
from agent.context.prompts import DEFAULT_CATALOG
from agent.run.events import Events
from agent.verification.selftest import TestbenchError, generate_testbench


# 求解预算与参数范围校验数据类
@dataclass(frozen=True)
class Limits:
    rounds: int = 3
    deadline_s: float = 360
    reserve_s: float = 5
    max_tokens: int = 8192
    context_chars: int = 60_000

    def __post_init__(self):
        if not 1 <= self.rounds <= 4:
            raise ValueError("Use one generation plus at most three repair attempts")
        if not 0 <= self.reserve_s < self.deadline_s <= 3600:
            raise ValueError("Require 0 <= reserve < deadline <= 3600 seconds")
        if not 1 <= self.max_tokens <= 32768 or not 1000 <= self.context_chars <= 200_000:
            raise ValueError("Invalid model output or context budget")


# 智能体核心运行时引擎
class Runtime:
    """Inject a model and verifier; unit tests never need a network or license."""

    def __init__(self, model: Model, verifier: Callable[..., ToolResult], limits: Limits,
                 *, selftest_mode: str = "off", simulation_verifier=None,
                 availability=None):
        self.model, self.verifier, self.limits = model, verifier, limits
        if selftest_mode not in ("off", "auto", "generate"):
            raise ValueError("Self-test mode must be off, auto, or generate")
        self.selftest_mode = selftest_mode
        self.simulation_verifier = simulation_verifier
        self.availability = availability or (lambda: ToolResult("unavailable", "No verification backend configured"))

    def solve(self, *, prompt: str, interface: str, output: Workspace,
              events: Events, archive: RunArtifacts) -> dict:
        # 状态变量初始化与顶层模块推导
        started = time.monotonic()
        top = infer_top(prompt, interface)
        candidate, feedback, selected = "", "", ""
        selected_number, selected_rank = None, -1
        observed = set()
        stop = "round_limit"
        verification = "not_run"
        events.emit("agent", "started", model=self.model.name, top=top, limits=asdict(self.limits))

        # 剩余时间计算闭包
        def remaining():
            return self.limits.deadline_s - self.limits.reserve_s - (time.monotonic() - started)

        # 自测试台（Selftest）准备与生成
        bench = None
        selftest_status = "disabled"
        if self.selftest_mode != "off":
            available = self.availability()
            events.result("selftest_capability", available)
            if self.selftest_mode == "generate" or available.status == "passed":
                try:
                    bench = generate_testbench(self.model, prompt=prompt, interface=interface,
                                               design_top=top, archive=archive.path, events=events,
                                               timeout=max(remaining(), 0.001),
                                               max_tokens=self.limits.max_tokens,
                                               context_chars=self.limits.context_chars)
                    selftest_status = "frozen_unverified"
                except (TestbenchError, ModelError) as exc:
                    selftest_status = "generation_failed"
                    stop = "selftest_generation_failed"
                    events.emit("selftest", "failed", reason=str(exc))
            else:
                selftest_status = "tool_unavailable"

        # 多轮生成、语法提取与 Vivado 反思修复大循环
        rounds = range(1, self.limits.rounds + 1) if selftest_status != "generation_failed" else ()
        for round_number in rounds:
            if remaining() <= 0:
                stop = "deadline"
                break

            # 检索踩坑经验库并构造提示词上下文
            lessons = matched_lessons(feedback, DEFAULT_CATALOG) if feedback else []
            events.emit("lessons", "result", round=round_number, ids=[item["id"] for item in lessons])
            try:
                context = messages(prompt, interface, candidate, feedback, lessons, self.limits.context_chars)
            except ValueError:
                stop = "context_limit"
                break

            # 发起模型推理请求生成 Verilog 响应
            events.emit("llm", "started", round=round_number)
            call_started = time.monotonic()
            try:
                reply = self.model.complete(context, timeout=remaining(), max_tokens=self.limits.max_tokens)
            except ModelError as exc:
                events.emit("llm", "result", round=round_number, rc=1, excerpt=str(exc))
                stop = "model_error"
                break
            events.emit("llm", "result", round=round_number, rc=0, model=reply.model,
                        tokens_in=reply.tokens_in, tokens_out=reply.tokens_out,
                        finish_reason=reply.finish_reason, elapsed_s=time.monotonic() - call_started)
            Workspace(archive.path).write(f"calls/{round_number:03d}.json", json.dumps(
                {"messages": context, "response": asdict(reply)}, ensure_ascii=False, indent=2))
            if reply.finish_reason != "stop":
                stop = "incomplete_generation"
                break

            # 提取 Markdown 代码块并进行 SHA-256 去重校验
            candidate = extract_rtl(reply.content)
            events.emit("extract_rtl", "result", round=round_number, rc=0 if candidate else 1)
            if not candidate:
                feedback = "No complete RTL found. Return one fenced, complete Verilog source."
                if self.model.name == "mock-contract-only":
                    stop = "mock_contract_only"
                    break
                continue
            digest = hashlib.sha256(candidate.encode()).hexdigest()
            if digest in observed:
                stop = "repeated_candidate"
                break
            observed.add(digest)
            path = output.write("candidate.sv", candidate)
            if bench:
                bench.check_integrity()
            attempt = archive.add_attempt(rtl=[path], testbench=[bench.path] if bench else [],
                                          testbench_origin="model", generation={
                "model_name": reply.model, "model_version": "provider-unspecified",
                "parameters": {"temperature": 0.0, "max_tokens": self.limits.max_tokens},
                "prompt": json.dumps(context, ensure_ascii=False),
            })
            events.emit("archive", "result", round=round_number, attempt=attempt, sha256=digest)

            # 执行轻量级独立语法与模块端口签名检查
            standalone, interface_result = review_text(candidate, prompt, interface, top)
            events.result("check_standalone", standalone, round=round_number)
            if standalone.status == "failed":
                feedback = standalone.summary
                continue
            events.result("check_interface", interface_result, round=round_number)
            if interface_result.status == "failed":
                feedback = interface_result.summary
                continue
            rank = 1 if interface_result.status == "passed" else 0
            # Preserve a structurally plausible candidate even if the clock expires next.
            if rank > selected_rank:
                selected, selected_rank, selected_number = candidate, rank, attempt
                output.write("solution.v", selected)
            if remaining() <= 0:
                stop = "deadline"
                break

            # 调度 Vivado 工具链执行编译与仿真验证
            events.emit("verify_candidate", "started", round=round_number)
            if bench and self.simulation_verifier:
                result = self.simulation_verifier(path, testbench=bench, top=top, timeout=remaining())
                bench.check_integrity()
                if result.evidence.get("report"):
                    archive.add_vivado_result(attempt, result.evidence["report"])
            else:
                result = self.verifier(path, top=top, timeout=remaining())
            report = result.evidence.get("report", {})
            for stage in report.get("stages", []):
                events.emit(stage["name"], "result", round=round_number,
                            rc=stage["returncode"], log=stage["log"], success=stage["success"],
                            timed_out=stage["timed_out"])
            events.result("verify_candidate", ToolResult(result.status, result.summary,
                          result.retryable, {"result_file": result.evidence.get("result_file")}),
                          round=round_number)
            attempt_dir = archive.path / "attempts" / f"attempt_{attempt:03d}"
            (attempt_dir / "candidate-check.json").write_text(
                json.dumps(asdict(result), ensure_ascii=False, indent=2), encoding="utf-8")

            # 评估验证状态并提炼反思反馈信息
            if result.status == "passed":
                selected, selected_number, selected_rank = candidate, attempt, 2
                verification = ("model_selftest_passed_coverage_unreviewed" if bench and self.simulation_verifier
                                else "dut_checks_passed_function_unverified")
                selftest_status = "passed_coverage_unreviewed" if bench and self.simulation_verifier else selftest_status
                stop = "checks_passed"
                break
            # Rejection invalidates publication regardless of permission to retry.
            if result.status == "failed" and selected_number == attempt:
                selected, selected_number, selected_rank = "", None, -1
                output.write("solution.v", "")
            if result.status in ("unavailable", "unknown") or not result.retryable:
                stop = "verification_" + result.status
                verification = result.status
                break
            feedback = interface_result.summary + "\n" + result.summary

        # 敲定最优解并写出最终结果与报告
        output.write("solution.v", selected)
        summary = {"schema_version": 1, "stop_reason": stop, "selected_attempt": selected_number,
                   "verification": verification, "official_level": None,
                   "selftest": selftest_status,
                   "solution_sha256": hashlib.sha256(selected.encode()).hexdigest(),
                   "elapsed_s": time.monotonic() - started, "archive": str(archive.path)}
        output.write("solve-result.json", json.dumps(summary, indent=2))
        events.emit("agent", "finished", **summary)
        return summary
