/**
 * 重试保护只回答两个问题：预算是否用完，以及模型是不是在原地重复同一个动作。
 * 它不负责修改 RTL，也不决定验证是否通过。
 */

export function budgetStatus(iterations, maxIterations) {
  return iterations >= maxIterations
    ? { ok: false, reason: "max_iterations_reached" }
    : { ok: true };
}

export function createRepeatGuard(threshold = 3) {
  let previous = null;
  let consecutive = 0;

  return {
    /**
     * 只比较工具名和参数，不比较调用 ID。模型每次都可能换一个 ID，但工作内容没变，
     * 仍然属于重复调用。
     */
    observe(call) {
      const current = fingerprint(call);
      consecutive = current === previous ? consecutive + 1 : 1;
      previous = current;
      return consecutive >= threshold;
    },
    count() {
      return consecutive;
    },
  };
}

function fingerprint(call) {
  return `${call.name}:${stableJson(call.arguments)}`;
}

function stableJson(value) {
  if (Array.isArray(value)) {
    return `[${value.map(stableJson).join(",")}]`;
  }
  if (value !== null && typeof value === "object") {
    return `{${Object.entries(value)
      .sort(([left], [right]) => left.localeCompare(right))
      .map(([key, child]) => `${JSON.stringify(key)}:${stableJson(child)}`)
      .join(",")}}`;
  }
  return JSON.stringify(value);
}
