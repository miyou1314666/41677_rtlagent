/**
 * 这个文件只定义各模块之间怎样说话，不负责真正调用模型或 Vivado。
 *
 * 把合同放在核心层有一个直接好处：以后把教学模型换成本地模型、把假 Vivado
 * 换成真实 Vivado 时，Agent Loop 不用跟着重写。
 */

/**
 * 模型本轮能看到的内容。
 *
 * `historySummary` 只放最近几次验证的摘要，而不是把所有旧代码和完整日志再次塞给模型。
 * 这就是前置知识里提到的 Context Management。
 *
 * @typedef ModelContext
 * @property {string} problem
 * @property {string|null} currentRtl
 * @property {VerificationReport|null} latestVerification
 * @property {RtlSkill|null} skill
 * @property {readonly string[]} historySummary
 * @property {readonly ToolSpec[]} tools
 */

/**
 * 模型只能提出两种动作：调用工具，或者申请结束。
 * “申请结束”不等于任务成功，Completion Gate 还会检查外部证据。
 *
 * @typedef ModelAction
 * @property {"tool_call"|"finish"} kind
 * @property {ToolCall} [call]
 * @property {string} [text]
 */

/** @typedef {{action: ModelAction, usage: {inputTokens: number, outputTokens: number}}} ModelTurn */

/**
 * @typedef ModelPort
 * @property {(context: ModelContext, signal: AbortSignal) => Promise<ModelTurn>} next
 */

/** @typedef {{id: string, name: string, arguments: Record<string, unknown>}} ToolCall */
/** @typedef {{name: string, description: string, parameters: Record<string, unknown>}} ToolSpec */
/** @typedef {{name: string, description: string, parameters: Record<string, unknown>, timeoutMs: number}} ToolBinding */

/**
 * 工具运行结果和 RTL 验证结论不是一回事。
 *
 * `result` 表示工具正常运行并给出了报告。报告可以是 passed，也可以是 failed。
 * `error` 表示工具明确没有正常执行，例如参数不合法。
 * `unknown` 表示超时或异常后无法确定外部进程最终做了什么。
 *
 * @typedef ToolOutcome
 * @property {"result"|"error"|"cancelled"|"unknown"} outcome
 * @property {Record<string, unknown>} [value]
 * @property {string} [code]
 * @property {string} [message]
 */

/**
 * @typedef ToolPort
 * @property {() => readonly ToolBinding[]} snapshot
 * @property {(call: ToolCall, signal: AbortSignal) => Promise<ToolOutcome>} execute
 */

/**
 * @typedef VerificationReport
 * @property {"passed"|"failed"} overall
 * @property {"passed"|"failed"|"not_run"} compile
 * @property {"passed"|"failed"|"not_run"} simulation
 * @property {"passed"|"failed"|"not_run"} synthesis
 * @property {string} codeHash
 * @property {string|null} failureType
 * @property {readonly string[]} diagnostics
 */

/**
 * @typedef RtlSkill
 * @property {string} id
 * @property {string} title
 * @property {readonly string[]} checks
 * @property {string} verifyAgain
 */

/**
 * 模型输出属于外部输入，使用前先做一次最小校验。
 * 这里不尝试“猜”模型想表达什么；结构不对就明确失败，避免错误动作进入工具层。
 *
 * @param {unknown} value
 * @returns {{ok: true, action: ModelAction}|{ok: false, reason: string}}
 */
export function validateModelAction(value) {
  if (typeof value !== "object" || value === null) {
    return { ok: false, reason: "action_must_be_an_object" };
  }

  if (value.kind === "finish") {
    return typeof value.text === "string"
      ? { ok: true, action: value }
      : { ok: false, reason: "finish_text_must_be_a_string" };
  }

  if (value.kind !== "tool_call" || typeof value.call !== "object" || value.call === null) {
    return { ok: false, reason: "unknown_action_kind" };
  }

  const call = value.call;
  const validCall =
    typeof call.id === "string" &&
    typeof call.name === "string" &&
    typeof call.arguments === "object" &&
    call.arguments !== null &&
    !Array.isArray(call.arguments);

  return validCall
    ? { ok: true, action: value }
    : { ok: false, reason: "invalid_tool_call" };
}

/**
 * 只把工具的说明和参数格式交给模型，不把真正的执行函数暴露出去。
 * @param {ToolPort} tools
 * @returns {readonly ToolSpec[]}
 */
export function modelVisibleTools(tools) {
  try {
    return tools.snapshot().map((tool) => ({
      name: tool.name,
      description: tool.description,
      parameters: tool.parameters,
    }));
  } catch {
    // 工具目录读不到时采用空白名单。模型因此无法发起工具调用，系统不会猜测旧配置。
    return [];
  }
}
