import { rtlHash } from "../core/rtl-evidence.mjs";

/**
 * 一个假的 Vivado adapter，只用于把 Agent 闭环跑起来。
 *
 * 它不会真正解析 Verilog，而是检查示例题需要的 AND 语句。正式版本要把 `execute` 换成
 * Vivado 编译、仿真和综合命令，但返回的结构化 VerificationReport 可以继续沿用。
 */
export function createFakeVivado() {
  return {
    snapshot() {
      return [
        {
          name: "verify_rtl",
          description: "编译 仿真并综合一份候选 RTL",
          parameters: {
            type: "object",
            required: ["code"],
            properties: { code: { type: "string" } },
            additionalProperties: false,
          },
          timeoutMs: 2_000,
        },
      ];
    },

    async execute(call, signal) {
      if (signal.aborted) {
        return { outcome: "cancelled" };
      }

      const code = call.arguments.code;
      if (typeof code !== "string") {
        return {
          outcome: "error",
          code: "invalid_arguments",
          message: "verify_rtl 的 code 必须是字符串",
        };
      }

      const compilePassed = code.includes("module top") && code.includes("endmodule");
      const behaviorPassed = code.includes("assign y = a & b;");
      const passed = compilePassed && behaviorPassed;

      const verification = {
        overall: passed ? "passed" : "failed",
        compile: compilePassed ? "passed" : "failed",
        simulation: !compilePassed ? "not_run" : behaviorPassed ? "passed" : "failed",
        synthesis: passed ? "passed" : "not_run",
        codeHash: rtlHash(code),
        failureType: passed ? null : compilePassed ? "truth_table_mismatch" : "syntax_error",
        diagnostics: passed
          ? []
          : compilePassed
            ? ["真值表不匹配 题目要求 y 等于 a AND b"]
            : ["没有找到完整的 module top 和 endmodule"],
      };

      // RTL 验证失败仍然返回 result，因为验证器确实正常运行并给出了可信报告。
      return { outcome: "result", value: { verification } };
    },
  };
}
