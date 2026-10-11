# Vivado 验证

对应 skill：[`rtl-vivado-verification`](../../skill/rtl-vivado-verification/SKILL.md)。[返回流程总览](workflow.md)。

## 做什么

执行本题配置的编译、仿真或综合流程，保存结果，供修复和最终选择使用。

## 前后怎么接

静态通过的候选 + 验证计划 → VerificationObservation（工具结果）→ 选择或错误检索。

- DUT-only 记录 preflight、compile、elaborate、synthesize；自测路径额外执行 simulate。
- 诊断保留当前工具实际提供的阶段、代码、位置及期望/实际值；缺失字段保持为空。
- 当前计划不记录 XDC/时钟：DUT-only 仅按端口名加 5 ns，自测路径不传 XDC。
- `generate` 模式在 RTL 前准备测试台；`auto`/`config` 在首个静态通过后准备，修复期间复用。

## 当前实现与接入待办

代码入口：[runtime.py](../../agent/solver/runtime.py)、[stages.py](../../agent/solver/stages.py)。以下状态依据 2026-10-03 的代码核对。

- `candidate.py` 的 DUT-only 路径运行预检、xvlog、xelab、综合；功能仿真在 `selftest_flow.py` 的自测路径中执行。
- 两条路径当前默认 Vivado 2026.1、器件 xczu3eg-sbva484-1-e。
- DUT-only 仅对 clk/clock 端口添加 5 ns 时钟；selftest_flow 尚未传入 XDC，两条路径的综合时钟约束需要统一。
- 验证计划尚未完整记录语言、实际版本、器件和 XDC；自测路径与 DUT-only 的综合检查项也有差别。
- `stages.py` 目前用摘要关键词分类，location、requirement_ids、expected、actual 仍为空，未执行阶段需要补充 not_run。
- 自测覆盖状态为 model_proposed_unreviewed；当前 established 只在整体通过时填写。

2026-10-09 已把主 Skill 对齐为两条真实路径，并明确计划当前不冻结语言、
Vivado 版本、器件、时钟或 XDC；DUT-only 的 5 ns 名称约束、自测无 XDC、
未执行阶段不补 `not_run`、覆盖未独立审查等限制均写入当前合同。

详细规则：[evidence.md](../../skill/rtl-vivado-verification/references/evidence.md)、[handoff.md](../../skill/rtl-vivado-verification/references/handoff.md)。

## 参考资料

下表保留前期整理采用的资料和方法，便于队友回看。

| 资料 | 采用的内容 |
| --- | --- |
| [AMD UG900 2026.1：Simulation Flow](https://docs.amd.com/r/en-US/ug900-vivado-logic-simulation/Simulation-Flow) | 按执行阶段描述仿真流程及其作用 |
| [AMD UG901 2026.1：Latches](https://docs.amd.com/r/en-US/ug901-vivado-synthesis/Latches) | 结合设计意图解释锁存器推断报告 |
| [AMD ROSS Vivado RTL Lint](https://github.com/Xilinx/ross-ai-assistant/blob/main/skills/vivado-rtl-lint/SKILL.md) | 从真实工具报告取诊断和源码上下文，单独组织详细参考 |
| [Verilator 诊断文档](https://verilator.org/guide/latest/warnings.html) | 保留诊断编号、源位置并区分语法能力和代码问题 |
