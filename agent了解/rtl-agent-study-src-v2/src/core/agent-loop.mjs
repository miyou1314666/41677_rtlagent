import { buildModelContext } from "./context.mjs";
import { modelVisibleTools, validateModelAction } from "./contracts.mjs";
import { budgetStatus, createRepeatGuard } from "./retry-policy.mjs";
import { executeTool } from "./tool-runtime.mjs";

/**
 * 最小 RTL Agent Loop。
 *
 * 这一个函数拥有任务的全部运行状态。模型只提出动作，工具只返回结果，Skill 只给建议，
 * Completion Gate 只检查证据。谁都不能绕过主循环直接把任务改成 completed。
 *
 * @param {{model: import("./contracts.mjs").ModelPort, tools: import("./contracts.mjs").ToolPort, chooseSkill: (report: import("./contracts.mjs").VerificationReport|null) => import("./contracts.mjs").RtlSkill|null, completionGate: (state: object) => {ok: true}|{ok: false, reason: string}}} ports
 * @param {{problem: string, maxIterations?: number, signal?: AbortSignal}} request
 */
export async function runRtlAgent(ports, request) {
  const signal = request.signal ?? new AbortController().signal;
  const maxIterations = request.maxIterations ?? 6;
  const toolsForModel = modelVisibleTools(ports.tools);
  const repeatGuard = createRepeatGuard(3);

  // `trace` 保存完整事实用于测试和复盘；发给模型的是 context.mjs 生成的精简视图。
  const state = {
    problem: request.problem,
    currentRtl: null,
    verifications: [],
    trace: [],
    usage: { inputTokens: 0, outputTokens: 0 },
    iterations: 0,
  };

  for (;;) {
    // 第一关：在下一次模型调用产生时间和 token 成本前，先检查取消和预算。
    if (signal.aborted) {
      return finish("cancelled", "user_cancelled");
    }
    const budget = budgetStatus(state.iterations, maxIterations);
    if (!budget.ok) {
      return finish("failed", budget.reason);
    }

    state.iterations += 1;
    const latestReport = state.verifications.at(-1) ?? null;
    const skill = ports.chooseSkill(latestReport);
    const context = buildModelContext(state, skill, toolsForModel);

    // 第二关：让模型基于当前 RTL、最新反馈和匹配的 Skill 提出一个动作。
    const modelTurn = await askModelSafely(ports.model, context, signal);
    if (!modelTurn.ok) {
      return finish(modelTurn.reason === "cancelled" ? "cancelled" : "failed", modelTurn.reason);
    }
    addUsage(state.usage, modelTurn.turn.usage);

    const checked = validateModelAction(modelTurn.turn.action);
    if (!checked.ok) {
      return finish("failed", `invalid_model_action:${checked.reason}`);
    }
    state.trace.push({ type: "model_action", iteration: state.iterations, action: checked.action });

    if (checked.action.kind === "finish") {
      // 模型只能申请结束；是否真的成功，由最新外部验证证据决定。
      const gate = ports.completionGate(state);
      return gate.ok
        ? finish("completed", "verified")
        : finish("failed", `completion_gate:${gate.reason}`);
    }

    // 第三关：执行工具前检查模型是否在原地打转。
    const call = checked.action.call;
    if (repeatGuard.observe(call)) {
      return finish("failed", "repeated_identical_tool_call");
    }

    // 本项目只有 verify_rtl。候选 RTL 在调用前成为“当前版本”，验证报告随后会绑定它的 hash。
    if (call.name === "verify_rtl" && typeof call.arguments.code === "string") {
      state.currentRtl = call.arguments.code;
    }

    const outcome = await executeTool(ports.tools, call, signal);
    state.trace.push({ type: "tool_result", iteration: state.iterations, call, outcome });

    // 第四关：明确处理工具的四种结果，不能把超时或取消混成普通失败。
    if (outcome.outcome === "cancelled") {
      return finish("cancelled", "tool_cancelled");
    }
    if (outcome.outcome === "unknown") {
      return finish("failed", `tool_unknown:${outcome.code ?? "unknown"}`);
    }
    if (outcome.outcome === "error") {
      return finish("failed", `tool_error:${outcome.code ?? "unknown"}`);
    }

    const verification = outcome.value?.verification;
    if (!isVerificationReport(verification)) {
      return finish("failed", "tool_returned_invalid_verification");
    }
    state.verifications.push(verification);

    // 无论 RTL 通过还是失败，都再进入一轮：失败时模型要修复，通过时模型要明确申请结束。
  }

  function finish(kind, reason) {
    return {
      terminal: { kind, reason },
      problem: state.problem,
      currentRtl: state.currentRtl,
      verifications: [...state.verifications],
      trace: [...state.trace],
      usage: { ...state.usage },
      iterations: state.iterations,
    };
  }
}

async function askModelSafely(model, context, signal) {
  try {
    const turn = await model.next(context, signal);
    const validUsage =
      typeof turn?.usage?.inputTokens === "number" &&
      typeof turn?.usage?.outputTokens === "number";
    if (turn?.action === undefined || !validUsage) {
      return { ok: false, reason: "model_protocol_error" };
    }
    return { ok: true, turn };
  } catch {
    return { ok: false, reason: signal.aborted ? "cancelled" : "model_error" };
  }
}

function addUsage(total, incoming) {
  total.inputTokens += incoming.inputTokens;
  total.outputTokens += incoming.outputTokens;
}

function isVerificationReport(value) {
  return (
    typeof value === "object" &&
    value !== null &&
    (value.overall === "passed" || value.overall === "failed") &&
    typeof value.codeHash === "string" &&
    Array.isArray(value.diagnostics)
  );
}
