import test from "node:test";
import assert from "node:assert/strict";
import { createFakeVivado } from "../src/adapters/fake-vivado.mjs";
import {
  createRepeatingModel,
  createSelfClaimingModel,
  createTeachingModel,
} from "../src/adapters/scripted-model.mjs";
import { runRtlAgent } from "../src/core/agent-loop.mjs";
import { runBaseline } from "../src/core/baseline.mjs";
import { buildModelContext } from "../src/core/context.mjs";
import { checkRtlCompletion, rtlHash } from "../src/core/rtl-evidence.mjs";
import { chooseRtlSkill } from "../src/skills/rtl-skills.mjs";

const problem = "实现 top 模块 要求 y 等于 a AND b";

function standardPorts(model) {
  return {
    model,
    tools: createFakeVivado(),
    chooseSkill: chooseRtlSkill,
    completionGate: checkRtlCompletion,
  };
}

// 主成功路径必须真的经历一次失败反馈和一次修复，不能靠模型直接说“完成”。
test("Agent 根据验证反馈修复 RTL 并完成", async () => {
  const result = await runRtlAgent(standardPorts(createTeachingModel()), {
    problem,
    maxIterations: 6,
  });

  assert.deepEqual(result.terminal, { kind: "completed", reason: "verified" });
  assert.equal(result.iterations, 3);
  assert.equal(result.verifications.length, 2);
  assert.equal(result.verifications[0].overall, "failed");
  assert.equal(result.verifications[1].overall, "passed");
  assert.match(result.currentRtl, /a & b/);
});

// 模型的自然语言没有证明力；没有外部报告时，完成门禁必须拒绝。
test("模型自称成功不能绕过 Completion Gate", async () => {
  const result = await runRtlAgent(standardPorts(createSelfClaimingModel()), {
    problem,
    maxIterations: 2,
  });

  assert.deepEqual(result.terminal, {
    kind: "failed",
    reason: "completion_gate:no_rtl_candidate",
  });
});

// 验证器正常运行但报告 failed，仍属于 result；这是模型获得诊断并继续修复的前提。
test("RTL 验证失败不等于工具执行失败", async () => {
  const tools = createFakeVivado();
  const outcome = await tools.execute(
    {
      id: "verify-bad",
      name: "verify_rtl",
      arguments: {
        code: "module top(input a, input b, output y); assign y = a | b; endmodule",
      },
    },
    new AbortController().signal,
  );

  assert.equal(outcome.outcome, "result");
  assert.equal(outcome.value.verification.overall, "failed");
  assert.equal(outcome.value.verification.failureType, "truth_table_mismatch");
});

// 调用 ID 可以变化，但连续提交相同工具和参数仍然说明模型卡住了。
test("连续三次相同工具调用会停止", async () => {
  const result = await runRtlAgent(standardPorts(createRepeatingModel()), {
    problem,
    maxIterations: 6,
  });

  assert.deepEqual(result.terminal, {
    kind: "failed",
    reason: "repeated_identical_tool_call",
  });
  assert.equal(result.iterations, 3);
});

// 旧 RTL 的通过报告不能证明当前 RTL，hash 是两者之间的绑定证据。
test("Completion Gate 拒绝旧版本 RTL 的报告", () => {
  const oldRtl = "module top; assign y = a & b; endmodule";
  const newRtl = "module top; assign y = a | b; endmodule";
  const result = checkRtlCompletion({
    currentRtl: newRtl,
    verifications: [
      {
        overall: "passed",
        compile: "passed",
        simulation: "passed",
        synthesis: "passed",
        codeHash: rtlHash(oldRtl),
        failureType: null,
        diagnostics: [],
      },
    ],
  });

  assert.deepEqual(result, { ok: false, reason: "verification_is_for_old_rtl" });
});

// 模型上下文只保留最近两条摘要，但内部完整历史没有被删除。
test("上下文压缩只发送最近两次验证摘要", () => {
  const reports = ["one", "two", "three"].map((name) => ({
    overall: "failed",
    compile: "passed",
    simulation: "failed",
    synthesis: "not_run",
    codeHash: name,
    failureType: "truth_table_mismatch",
    diagnostics: [name],
  }));
  const context = buildModelContext(
    { problem, currentRtl: "rtl", verifications: reports },
    chooseRtlSkill(reports.at(-1)),
    [],
  );

  assert.equal(context.historySummary.length, 2);
  assert.match(context.historySummary[0], /two/);
  assert.match(context.historySummary[1], /three/);
  assert.equal(reports.length, 3);
});

// Baseline 只允许一次调用，而且请求中必须没有工具。
test("Baseline 单次生成且看不到工具", async () => {
  let calls = 0;
  const model = {
    async next(context) {
      calls += 1;
      assert.deepEqual(context.tools, []);
      return {
        action: { kind: "finish", text: "single answer" },
        usage: { inputTokens: 10, outputTokens: 3 },
      };
    },
  };

  const result = await runBaseline(model, problem);
  assert.equal(calls, 1);
  assert.deepEqual(result, {
    ok: true,
    text: "single answer",
    usage: { inputTokens: 10, outputTokens: 3 },
  });
});

// 已经取消的任务不应继续请求模型或执行工具。
test("开始前取消会产生明确终态", async () => {
  const controller = new AbortController();
  controller.abort();
  const result = await runRtlAgent(standardPorts(createTeachingModel()), {
    problem,
    signal: controller.signal,
  });

  assert.deepEqual(result.terminal, { kind: "cancelled", reason: "user_cancelled" });
  assert.equal(result.iterations, 0);
});

// 超时后无法确认外部进程最终状态，所以必须是 unknown，不能伪装成普通验证失败。
test("工具超时产生 unknown 终态", async () => {
  const model = {
    async next() {
      return {
        action: {
          kind: "tool_call",
          call: {
            id: "slow-1",
            name: "verify_rtl",
            arguments: { code: "module top; endmodule" },
          },
        },
        usage: { inputTokens: 1, outputTokens: 1 },
      };
    },
  };
  const tools = {
    snapshot() {
      return [
        {
          name: "verify_rtl",
          description: "never finishes",
          parameters: {},
          timeoutMs: 10,
        },
      ];
    },
    async execute() {
      return new Promise(() => {});
    },
  };

  const result = await runRtlAgent(
    { model, tools, chooseSkill: () => null, completionGate: checkRtlCompletion },
    { problem, maxIterations: 2 },
  );

  assert.deepEqual(result.terminal, {
    kind: "failed",
    reason: "tool_unknown:tool_timeout",
  });
});
