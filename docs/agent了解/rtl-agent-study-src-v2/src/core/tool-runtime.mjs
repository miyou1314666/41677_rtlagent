/**
 * 工具运行边界。
 *
 * Agent Loop 只关心统一的 ToolOutcome，不直接处理 setTimeout、AbortSignal 或 adapter 抛错。
 * 真实 Vivado adapter 接进来以后，这一层仍可保持不变。
 */

/**
 * @param {import("./contracts.mjs").ToolPort} tools
 * @param {import("./contracts.mjs").ToolCall} call
 * @param {AbortSignal} outerSignal
 * @returns {Promise<import("./contracts.mjs").ToolOutcome>}
 */
export async function executeTool(tools, call, outerSignal) {
  let binding;
  try {
    binding = tools.snapshot().find((tool) => tool.name === call.name);
  } catch {
    return { outcome: "error", code: "tool_catalog_unavailable", message: call.name };
  }
  if (binding === undefined) {
    return { outcome: "error", code: "unknown_tool", message: call.name };
  }
  if (outerSignal.aborted) {
    return { outcome: "cancelled" };
  }

  const controller = new AbortController();
  let timer;
  let removeOuterAbort = () => {};

  const cancelled = new Promise((resolve) => {
    const onAbort = () => {
      controller.abort(outerSignal.reason);
      resolve({ outcome: "cancelled" });
    };
    outerSignal.addEventListener("abort", onAbort, { once: true });
    removeOuterAbort = () => outerSignal.removeEventListener("abort", onAbort);
  });

  const timedOut = new Promise((resolve) => {
    timer = setTimeout(() => {
      controller.abort("tool_timeout");
      // 超时以后，外部进程可能已经写了一半，也可能仍在后台运行，所以状态只能叫 unknown。
      resolve({ outcome: "unknown", code: "tool_timeout", message: call.name });
    }, binding.timeoutMs);
  });

  const executed = Promise.resolve()
    .then(() => tools.execute(call, controller.signal))
    .catch(() => ({ outcome: "unknown", code: "tool_threw", message: call.name }));

  try {
    return await Promise.race([executed, timedOut, cancelled]);
  } finally {
    clearTimeout(timer);
    removeOuterAbort();
  }
}
