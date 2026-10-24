# Vivado 验证

对应 skill：[`rtl-vivado-verification`](../../skill/rtl-vivado-verification/SKILL.md)。[返回流程总览](workflow.md)。

## 做什么

执行 DUT 的编译、展开与综合，保存结果，供修复和最终选择使用。

## 前后怎么接

静态通过的候选 + 验证计划 → VerificationObservation（工具结果）→ 选择或错误检索。

- 当前比赛路径为DUT-only，记录preflight、compile、elaborate、synthesize；接口诊断计划止于elaborate，不生成或执行自测台。
- 诊断保留当前工具实际提供的阶段、代码、位置及期望/实际值；缺失字段保持为空。
- 当前计划不记录 XDC/时钟；DUT-only仅对clk/clock端口添加5ns时钟，不读取任务XDC。
- 后续公开需求自检试验已随版本回退移出，本次整合未恢复该能力。

## 当前实现与接入待办

代码入口：[runtime.py](../../agent/solver/runtime.py)、[stages.py](../../agent/solver/stages.py)。
以下按2026-10-24整合后的当前代码核对；历史hard30快照和后续独立工程试验不作为当前能力合同。

- `agent/tools/vivado/candidate.py`执行DUT的预检、编译、展开及综合，不运行功能仿真。
- 默认Vivado 2026.1、器件xczu3eg-sbva484-1-e。
- 验证计划绑定候选哈希、验证器身份、顶层、阶段、锁存器策略及剩余时限；
  尚未完整记录语言、实际版本、器件、时钟或XDC；测试台字段为空。
- 工具报告与源码哈希不一致或缺少计划所需成功阶段时，不能接受为passed。
- Observation保留实际执行的阶段，未执行的后续阶段不补not_run；缺失诊断字段保持为空。

实际Vivado版本、器件和执行日志以工具报告为准。DUT-only通过不证明功能正确或官方L2/L3；
解题结束后的独立冻结裁判仍是逐题等级来源，不属于比赛求解上下文。

详细规则：[evidence.md](../../skill/rtl-vivado-verification/references/evidence.md)、[handoff.md](../../skill/rtl-vivado-verification/references/handoff.md)。

## 参考资料

下表保留前期整理采用的资料和方法，便于队友回看。

| 资料 | 采用的内容 |
| --- | --- |
| [AMD UG900 2026.1：Simulation Flow](https://docs.amd.com/r/en-US/ug900-vivado-logic-simulation/Simulation-Flow) | 按执行阶段描述仿真流程及其作用 |
| [AMD UG901 2026.1：Latches](https://docs.amd.com/r/en-US/ug901-vivado-synthesis/Latches) | 结合设计意图解释锁存器推断报告 |
| [AMD ROSS Vivado RTL Lint](https://github.com/Xilinx/ross-ai-assistant/blob/main/skills/vivado-rtl-lint/SKILL.md) | 从真实工具报告取诊断和源码上下文，单独组织详细参考 |
| [Verilator 诊断文档](https://verilator.org/guide/latest/warnings.html) | 保留诊断编号、源位置并区分语法能力和代码问题 |
