# Vivado 验证

对应 skill：[`rtl-vivado-verification`](../../skill/rtl-vivado-verification/SKILL.md)。[返回流程总览](workflow.md)。

## 做什么

执行本题配置的编译、仿真或综合流程，保存结果，供修复和最终选择使用。

## 前后怎么接

静态通过的候选 + 验证计划 → VerificationObservation（工具结果）→ 选择或错误检索。

- 按 preflight、compile、elaborate、simulate、synthesize 记录实际执行结果。
- 诊断保留阶段、代码位置、原因及期望/实际值；区分候选、测试台和环境问题。
- 仿真时钟与综合 XDC 分别记录；锁存器判断结合题目要求。
- 开启自测时，测试台在生成候选前准备好，修复期间沿用同一份。

## 当前实现与接入待办

代码入口：[runtime.py](../../agent/solver/runtime.py)、[stages.py](../../agent/solver/stages.py)。以下状态依据 2026-10-03 的代码核对。

- `candidate.py` 的 DUT-only 路径运行预检、xvlog、xelab、综合；功能仿真在 `selftest_flow.py` 的自测路径中执行。
- 两条路径当前默认 Vivado 2026.1、器件 xczu3eg-sbva484-1-e。
- DUT-only 仅对 clk/clock 端口添加 5 ns 时钟；selftest_flow 尚未传入 XDC，两条路径的综合时钟约束需要统一。
- 验证计划尚未完整记录语言、实际版本、器件和 XDC；自测路径与 DUT-only 的综合检查项也有差别。
- `stages.py` 目前用摘要关键词分类，location、requirement_ids、expected、actual 仍为空，未执行阶段需要补充 not_run。
- 自测覆盖状态为 model_proposed_unreviewed；当前 established 只在整体通过时填写。

详细规则：[evidence.md](../../skill/rtl-vivado-verification/references/evidence.md)、[handoff.md](../../skill/rtl-vivado-verification/references/handoff.md)。

## 参考资料

下表保留前期整理采用的资料和方法，便于队友回看。

| 资料 | 采用的内容 |
| --- | --- |
| [AMD UG900 2026.1：Simulation Flow](https://docs.amd.com/r/en-US/ug900-vivado-logic-simulation/Simulation-Flow) | 按执行阶段描述仿真流程及其作用 |
| [AMD UG901 2026.1：Latches](https://docs.amd.com/r/en-US/ug901-vivado-synthesis/Latches) | 结合设计意图解释锁存器推断报告 |
| [AMD ROSS Vivado RTL Lint](https://github.com/Xilinx/ross-ai-assistant/blob/main/skills/vivado-rtl-lint/SKILL.md) | 从真实工具报告取诊断和源码上下文，单独组织详细参考 |
| [Verilator 诊断文档](https://verilator.org/guide/latest/warnings.html) | 保留诊断编号、源位置并区分语法能力和代码问题 |