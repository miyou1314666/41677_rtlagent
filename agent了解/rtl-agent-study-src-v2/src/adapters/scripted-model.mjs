/**
 * 确定性教学模型，不是真实 LLM。
 *
 * 它故意先提交错误的 OR，再根据结构化反馈改成 AND，最后申请结束。因为没有随机性，
 * 队员每次运行都能看到相同的三轮轨迹。
 */
export function createTeachingModel() {
  return {
    async next(context, signal) {
      if (signal.aborted) {
        throw new Error("cancelled");
      }

      if (context.tools.length === 0) {
        return turn({
          kind: "finish",
          text: "module top(input a, input b, output y); assign y = a | b; endmodule",
        });
      }

      if (context.latestVerification === null) {
        return turn(toolCall("verify-1", badRtl()));
      }

      if (context.latestVerification.overall === "failed") {
        // 真实模型会读取 diagnostics 和 skill；fixture 直接给出确定修复，便于观察闭环。
        return turn(toolCall("verify-2", goodRtl()));
      }

      return turn({ kind: "finish", text: "当前 RTL 已有外部验证通过证据" });
    },
  };
}

/** 模型没有调用工具却直接自称成功，用来测试 Completion Gate。 */
export function createSelfClaimingModel() {
  return {
    async next() {
      return turn({ kind: "finish", text: "我认为代码是正确的" });
    },
  };
}

/** 模型不断提交同一份代码，用来测试重复调用保护。 */
export function createRepeatingModel() {
  let callNumber = 0;
  return {
    async next() {
      callNumber += 1;
      // ID 每次不同，但工具名和参数完全相同，仍应被识别为重复工作。
      return turn(toolCall(`repeat-${callNumber}`, badRtl()));
    },
  };
}

function toolCall(id, code) {
  return {
    kind: "tool_call",
    call: { id, name: "verify_rtl", arguments: { code } },
  };
}

function turn(action) {
  return { action, usage: { inputTokens: 100, outputTokens: 30 } };
}

function badRtl() {
  return "module top(input a, input b, output y); assign y = a | b; endmodule";
}

function goodRtl() {
  return "module top(input a, input b, output y); assign y = a & b; endmodule";
}
