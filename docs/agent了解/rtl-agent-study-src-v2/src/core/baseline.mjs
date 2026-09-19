/**
 * 裸模型基线只有一次模型调用。
 *
 * 它看不到工具、Skill 和验证反馈，也没有第二次修改机会。把这条路径与正式 Agent 分开，
 * 才能公平计算 Agent 框架到底带来了多少提升。
 */
export async function runBaseline(model, problem, signal = new AbortController().signal) {
  try {
    const turn = await model.next(
      {
        problem,
        currentRtl: null,
        latestVerification: null,
        skill: null,
        historySummary: [],
        tools: [],
      },
      signal,
    );

    if (turn.action.kind !== "finish") {
      return { ok: false, reason: "baseline_must_not_call_tools", usage: turn.usage };
    }
    return { ok: true, text: turn.action.text, usage: turn.usage };
  } catch {
    return { ok: false, reason: signal.aborted ? "cancelled" : "model_error" };
  }
}
