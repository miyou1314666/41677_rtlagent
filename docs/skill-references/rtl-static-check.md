# 静态检查

对应 skill：[`rtl-static-check`](../../skill/rtl-static-check/SKILL.md)。[返回流程总览](workflow.md)。

## 做什么

在运行 Vivado 前，检查源码是否完整、工具能否接收、顶层接口是否符合题目。

## 前后怎么接

已归档的初版或修复代码 → StaticObservation（静态结果）→ Vivado 或错误检索。

- 初版 `generated` 和修复版 `repaired` 都进入这一步。
- 结果保留候选哈希、失败检查项、预期与实际差异，便于定位和修复。
- 接口检查关注名称、方向、位宽、下标方向、signed 和参数。
- 无法解析的形式用 unknown 说明实际检查范围。

## 当前实现与接入待办

代码入口：[runtime.py](../../agent/solver/runtime.py)、[stages.py](../../agent/solver/stages.py)。以下状态依据 2026-10-03 的代码核对。

- `agent/tools/rtl.py` 使用文本规则检查源码范围和有限 ANSI 接口，当前比较名称、方向、数字位宽。
- signed、声明顺序、下标方向、参数语义和完整辅助模块层次尚未覆盖。
- `stages.py` 输出 source_support、interface 两个 gate；诊断位置和需求编号尚未完整填写。
- passed 时的 established=public_interface 范围偏宽，需要按检查能力收窄或补齐实现。
- `runtime.py` 当前直接检查归档源码；非 passed 结果不会进入 Vivado。

详细规则：[checks.md](../../skill/rtl-static-check/references/checks.md)、[handoff.md](../../skill/rtl-static-check/references/handoff.md)。

## 参考资料

下表保留前期整理采用的资料和方法，便于队友回看。

| 资料 | 采用的内容 |
| --- | --- |
| [AMD ROSS Vivado RTL Lint](https://github.com/Xilinx/ross-ai-assistant/blob/main/skills/vivado-rtl-lint/SKILL.md) | 诊断对应实际报告、规则编号、源码位置；主文件链接详细参考 |
| [Verible lint 文档](https://chipsalliance.github.io/verible/verilog_lint.html) | 区分语法检查与可配置风格规则 |
| [Verilator 诊断文档](https://verilator.org/guide/latest/warnings.html) | 位宽、驱动、缺失模块等诊断需要结合上下文；保留代码和位置 |
| [AMD UG901 2026.1：Latches](https://docs.amd.com/r/en-US/ug901-vivado-synthesis/Latches) | 锁存器报告需要确认设计是否有意使用存储行为 |