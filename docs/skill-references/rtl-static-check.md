# 静态检查

对应 skill：[`rtl-static-check`](../../skill/rtl-static-check/SKILL.md)。[返回流程总览](workflow.md)。

## 做什么

在运行 Vivado 前执行保守文本门禁：禁止的外部依赖、受支持的简单顶层接口比较，
以及明确任务中的已证实同宽饱和加法、倒计数终值脉冲反模式。

## 前后怎么接

已归档的初版或修复代码 → StaticObservation（静态结果）→ Vivado 或错误检索。

- 初版 `generated` 和修复版 `repaired` 都进入这一步。
- 结果保留候选哈希、失败检查项和文本摘要，便于定位和修复。
- 显式简单 ANSI 接口比较名称、方向、数字范围两端和 signed；题面列表只比较名称、方向和位宽。
- 无法解析的形式用 unknown 说明实际检查范围。

## 当前实现与接入待办

代码入口：[runtime.py](../../agent/solver/runtime.py)、[stages.py](../../agent/solver/stages.py)。以下状态依据 2026-10-05 的代码核对。

- `agent/tools/rtl.py` 对显式简单 ANSI 接口按名称比较方向、数字范围的两端和 signed 属性，处理连续端口的声明继承；`wire/reg/logic` 不作为公开接口差异。
- 仅有题面端口列表时，只核对实际抽取的名称、方向和位宽，不推测 signed 属性或下标方向。声明顺序、参数语义和完整辅助模块层次尚未覆盖；复杂声明保留 unknown。
- `stages.py` 始终输出 source_support、interface，并按窄适用条件输出
  saturating_add_width、counter_transition_pulse；条件门禁记录稳定诊断码与源码行，
  需求编号仍未完整填写。
- passed 时的 established=public_interface 范围偏宽，需要按检查能力收窄或补齐实现。
- `runtime.py` 当前直接检查归档源码；非 passed 结果不会进入 Vivado。

2026-10-09 已把主 Skill 和 handoff 收窄为实际的 `source_support`、`interface`
两个文本门禁，并明确 prompt-only 接口只比较名称、方向和位宽。层次、参数、
声明顺序、lint、位置和需求映射保留为未来能力，不再写成当前门禁。

2026-10-10 在归档 Qwen3-14B 饱和累加器候选中连续观察到
`(acc + operand) > 8'hFF`：两操作数和比较上界均为 8 位，比较前已经失去进位，
但原有两个门禁仍判 passed。新增 saturating_add_width 只识别两个简单无符号 N 位
顶层端口直接相加并与同宽全一常量比较的情形；命中时沿原有静态失败修复路线，
未命中不表示算术正确。生成 Skill 同时给出显式零扩展的可执行例子，降低首次生成
复用错误模板的概率。

同日的 Qwen3-14B 对照中，倒计数器 Skill-on 提示已收到“按更新前边界产生脉冲”，
但候选仍在 `count_reg > 0` 的整个递减分支无条件置位 `done_pulse_reg`。新增
counter_transition_pulse 只在原题明确规定命名脉冲“仅在 1 到 0”时，识别平坦的
正数递减分支及公开信号的常见内部别名；嵌套判断和其他编码不拒绝。生成 Skill
同时加入 `done_pulse <= (count == 1)` 示例以及旧计数 2/1/0 的返回前检查。

详细规则：[checks.md](../../skill/rtl-static-check/references/checks.md)、[handoff.md](../../skill/rtl-static-check/references/handoff.md)。

## 2026-10-05：文本检查只读取实际代码

参照 [ROSS RTL lint 对注释误读的说明](https://github.com/Xilinx/ross-ai-assistant/blob/2cdc9eef1b6b5b17fa45f5e4d468e5483a1c92de/skills/vivado-rtl-lint/SKILL.md)，在本地复现并修正了相邻的文本边界问题：字符串里的 `$fopen` 会触发外部操作拒绝，字符串里的模块声明会冒充实际顶层，字符串里的 `module/endmodule` 还会影响候选完整性计数。

`agent.tools.rtl.code_tokens` 为已有关键字检查生成等长视图，遮去注释、字符串和转义标识符，保留换行与位置。源码支持、接口和模块完整性检查复用这一实现；归档、模型修复与 Vivado 仍收到原始源码。自测结构检查也使用该视图，DUT 实例、结束调用、比较和 watchdog 不能仅由消息字符串提供；成功消息标记仍单独读取含字符串的文本。

该改动沿用原来的静态门禁、修复预算及自测配置，不增加模型调用、工具阶段或依赖。文本检查仍不负责宏展开、完整语法与功能证明。`tests/unit/test_rtl_lexical.py` 覆盖文本边界，`test_runtime.py` 检查合法消息不消耗修复轮次、缺失顶层不进入工具；均使用假模型和验证器。

验证命令：

```powershell
python -X utf8 -B -m unittest tests.unit.test_rtl_lexical tests.unit.test_agent_tools tests.unit.test_selftest tests.unit.test_runtime.RuntimeTests tests.unit.test_runtime_skills tests.unit.test_routing
```

144 项全部通过（12.103 秒）；另有 28 篇指南链接检查、95 个模块依赖边界检查通过。完整 `scripts.closeout run` 执行 335 项，仍报告 9 个失败、8 个错误、17 个跳过，涉及 15 个失败测试方法。用修改前源码的临时副本对照，14 个方法仍失败；剩余 HTTP 方法在旧版和新版单独重跑均通过，暂按间歇问题保留证据。失败主要涉及 Windows 命令/路径、换行符和既有默认 Skill 开关差异；全量回归及故障审计未通过，不能以定向检查代替。未启动真实模型或 Vivado，本轮没有题集得分或实际耗时收益结论。

## 2026-10-05：接口差异进入现有修复路由

原来的检查会把等宽但下标相反、signed 属性不同的显式接口判为通过。现在这些已知差异返回 candidate-owned failed，沿用 `static_check → error_memory_retrieval → candidate_repair → static_check`；Skill 关闭时直接进入修复。未知语法和预算耗尽继续结束候选检查，不盲目交给 DUT-only Vivado 推断公开接口。

下游 `agent/tools/vivado/candidate.py` 的外部依赖检查也改为读取同一代码视图，避免前置静态检查已通过、随后又因注释或字符串里的 `$readmemh` / `` `include `` 被停止。真实文件操作仍被拦住。

新增 `test_rtl_interface.py` 覆盖类型、范围、继承与保守边界；运行时测试验证开启/关闭 Skill 时，错误接口都先修复，只有修正版交给验证器。候选工具测试验证依赖名称的文本提及和真实调用走不同分支。测试使用假模型与工具结果。

最终定向验证命令（Windows 子进程统一使用 UTF-8）：

```powershell
$env:PYTHONUTF8 = "1"
python -X utf8 -B -m unittest tests.unit.test_rtl_interface tests.unit.test_rtl_lexical tests.unit.test_agent_tools tests.unit.test_selftest tests.unit.test_runtime.RuntimeTests tests.unit.test_runtime_skills tests.unit.test_routing
```

157 项通过（12.817 秒），28 篇指南无坏链，96 个模块无边界或循环依赖错误。全量 `scripts.closeout run` 执行 348 项，9 个失败、7 个错误、17 个跳过；故障审计仍有待处理记录。原有 Windows 命令/换行和默认开关差异未在本轮修改，额外出现的 HTTP 路径测试在改动前临时副本同样复现 `WinError 10053`。全量回归仍未通过。本轮未调用真实模型或 Vivado，未测量题集得分。

## 参考资料

下表保留前期整理采用的资料和方法，便于队友回看。

| 资料 | 采用的内容 |
| --- | --- |
| [AMD ROSS Vivado RTL Lint](https://github.com/Xilinx/ross-ai-assistant/blob/main/skills/vivado-rtl-lint/SKILL.md) | 诊断对应实际报告、规则编号、源码位置；主文件链接详细参考 |
| [Verible lint 文档](https://chipsalliance.github.io/verible/verilog_lint.html) | 区分语法检查与可配置风格规则 |
| [Verilator 诊断文档](https://verilator.org/guide/latest/warnings.html) | 位宽、驱动、缺失模块等诊断需要结合上下文；保留代码和位置 |
| [AMD UG901 2026.1：Latches](https://docs.amd.com/r/en-US/ug901-vivado-synthesis/Latches) | 锁存器报告需要确认设计是否有意使用存储行为 |
