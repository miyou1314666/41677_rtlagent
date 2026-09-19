/**
 * 组装下一轮要交给模型的上下文。
 *
 * Agent 内部会保留完整验证历史，方便测试和复盘；模型只看到当前 RTL、最新报告和最近两条
 * 摘要。审计记录和模型上下文是两件事，不必把保存下来的所有内容都发给模型。
 *
 * @param {{problem: string, currentRtl: string|null, verifications: readonly import("./contracts.mjs").VerificationReport[]}} state
 * @param {import("./contracts.mjs").RtlSkill|null} skill
 * @param {readonly import("./contracts.mjs").ToolSpec[]} tools
 * @returns {import("./contracts.mjs").ModelContext}
 */
export function buildModelContext(state, skill, tools) {
  const latestVerification = state.verifications.at(-1) ?? null;
  const historySummary = state.verifications.slice(-2).map(summarizeVerification);

  return {
    problem: state.problem,
    currentRtl: state.currentRtl,
    latestVerification,
    skill,
    historySummary,
    tools,
  };
}

/** @param {import("./contracts.mjs").VerificationReport} report */
function summarizeVerification(report) {
  if (report.overall === "passed") {
    return `验证通过 code=${report.codeHash.slice(0, 8)}`;
  }
  return `验证失败 type=${report.failureType ?? "unknown"} diagnostic=${report.diagnostics[0] ?? "none"}`;
}
