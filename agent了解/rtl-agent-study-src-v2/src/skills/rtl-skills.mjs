/**
 * 这里放的是 FPGA 调试经验，不是 Agent 控制代码。
 *
 * Skill 只告诉模型“应该检查什么”，没有执行工具、修改权限或宣布成功的能力。
 * 这种边界可以防止一条经验规则绕过正式验证。
 */

const SKILLS = {
  truth_table_mismatch: {
    id: "truth-table-debugging",
    title: "组合逻辑真值表不匹配",
    checks: [
      "先把题目要求写成输入输出真值表",
      "检查 AND OR XOR 等运算符是否用错",
      "确认端口方向和位宽与题目一致",
    ],
    verifyAgain: "修改后重新运行全部输入组合的仿真，不要只检查一个样例",
  },
  cycle_mismatch: {
    id: "cycle-alignment-debugging",
    title: "输出周期不对齐",
    checks: [
      "确认输出应该是组合逻辑还是寄存器输出",
      "检查状态转移和非阻塞赋值是否让结果晚了一拍",
      "对照测试平台记录期望周期和实际周期",
    ],
    verifyAgain: "修复后重新运行完整时序仿真并检查关键边沿",
  },
  latch_inferred: {
    id: "latch-debugging",
    title: "组合逻辑推断出 Latch",
    checks: [
      "检查 if 是否缺少 else",
      "检查 case 是否缺少 default",
      "确认每个输出在所有路径上都有确定赋值",
    ],
    verifyAgain: "重新 lint 或综合，并确认 latch 数量归零",
  },
};

/**
 * 失败类型来自验证工具，所以选择 Skill 不需要再解析一大段自然语言。
 * @param {import("../core/contracts.mjs").VerificationReport|null} report
 * @returns {import("../core/contracts.mjs").RtlSkill|null}
 */
export function chooseRtlSkill(report) {
  if (report?.overall !== "failed" || report.failureType === null) {
    return null;
  }
  return SKILLS[report.failureType] ?? null;
}

export function allRtlSkills() {
  return Object.values(SKILLS);
}
