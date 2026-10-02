# rtl-vivado-verification 参考与适配说明

## 在流程中的作用

静态检查通过后，本阶段用配置好的 Vivado 工具验证当前归档代码，保存执行结果和证据。
通过记录交给候选选择；可修复的代码错误交给错误经验检索、修复，再从静态检查重走。
这一阶段执行一次验证，次数和预算由主流程管理。

主文件是 [SKILL.md](../../skill/rtl-vivado-verification/SKILL.md)。
[evidence.md](../../skill/rtl-vivado-verification/references/evidence.md) 说明怎样读仿真与综合证据，
[handoff.md](../../skill/rtl-vivado-verification/references/handoff.md) 保存原有
VerificationObservation JSON，字段和状态值保持不变。本轮不改工具或 Agent 路由。

## 参考资料与适配

以下资料于 2026-10-03 查阅。

| 资料 | 采用的内容 | 本项目的取舍 |
| --- | --- | --- |
| [AMD UG900 2026.1：Simulation Flow](https://docs.amd.com/r/en-US/ug900-vivado-logic-simulation/Simulation-Flow) | 按执行阶段描述仿真流程及其作用 | 对应项目现有 compile、elaborate、simulate，明确 DUT-only 路径没有功能仿真 |
| [AMD UG901 2026.1：Latches](https://docs.amd.com/r/en-US/ug901-vivado-synthesis/Latches) | 结合设计意图解释锁存器推断报告 | 使用拆题阶段的存储要求判断，不把所有锁存器都归为代码错误 |
| [AMD ROSS Vivado RTL Lint](https://github.com/Xilinx/ross-ai-assistant/blob/main/skills/vivado-rtl-lint/SKILL.md) | 从真实工具报告取诊断和源码上下文，单独组织详细参考 | 采用证据到诊断的组织方式，继续用本项目注入的验证器；不增加 MCP、GUI 或另一个 lint 阶段 |
| [Verilator 诊断文档](https://verilator.org/guide/latest/warnings.html) | 保留诊断编号、源位置并区分语法能力和代码问题 | 用于诊断解释方式，不把其诊断码当作 Vivado 诊断，也不替换项目验证器 |

采用官方文档来确认工具语义，使用当前代码确定实际执行范围。没有引用竞赛分数或
官方验收等级来扩大这些工具结果的含义，也没有在本轮增加示例。

## 本轮完善的内容

- 用表格明确 preflight、compile、elaborate、simulate、synthesize 各自在检查什么。
- 分开说明 DUT-only 与冻结自测两条路径，记录实际运行过的范围。
- 解释第一个原因诊断、后续连带报错、DUT/测试台来源，以及 expected/actual 信息如何传递。
- 对时序不匹配同时检查采样时刻、非阻塞赋值更新和题目规定的输出有效区间。
- 明确仿真时钟与综合约束是不同输入，时序结论需要对应实际约束和工具阶段。
- 保留锁存器、常量输出、直连电路的题意；工具策略不适合该题时单独记录。
- 归档、工具调用、哈希与结构化结果由宿主程序负责，模型不编写工具通过记录。

## 与当前代码的对应及差距

| 项目 | 当前代码情况 |
| --- | --- |
| 计划与候选 | [runtime.py](../../agent/solver/runtime.py) 在运行前保存 verification-plan，包含候选哈希、阶段、顶层、测试台身份、allow_latches 和总超时 |
| DUT-only 路径 | [candidate.py](../../agent/tools/vivado/candidate.py) 执行预检、xvlog、xelab、综合；没有 xsim 功能仿真 |
| 冻结自测路径 | [selftest_flow.py](../../agent/verification/selftest_flow.py) 检查测试台哈希并调用完整流程；保留 model_proposed_unreviewed 覆盖状态 |
| 综合检查差别 | [flow.py](../../agent/tools/vivado/flow.py) 的自测流程检查空设计、黑盒、锁存器策略和 DRC；DUT-only 流程未实施同一组检查，不能把两者写成相同覆盖 |
| 版本与器件 | 两条路径当前默认 Vivado 2026.1、xczu3eg-sbva484-1-e；这是实际代码默认配置，skill 采用运行配置，不额外固定器件 |
| 时钟与 XDC | DUT-only Tcl 仅对 clk/clock 名称端口添加 5 ns 时钟；selftest_flow 当前未把 XDC 传给完整流程。两个路径并未统一实际综合时钟约束 |
| 计划记录范围 | 当前 verification-plan 未完整保存语言、实际工具版本、器件、XDC 和时钟配置；部分信息在工具报告和脚本中，后续接入应核对它们的一致性 |
| 锁存器处理 | runtime 按 level_sensitive_storage 特征传递 allow_latches；自测路径对空设计和锁存器策略冲突返回 unknown，保留原因 |
| 诊断结构 | [stages.py](../../agent/solver/stages.py) 通过状态和摘要关键词粗分原因；location、requirement_ids、expected、actual 仍留空；未执行阶段尚未补为 not_run |
| 验证范围 | 当前观察记录只在整体 passed 时列 established，因此早期阶段通过而后续失败的细节主要保存在 stages；需求级覆盖尚未自动填充 |
| 错误分类 | 自测流程对部分测试台编译错误有识别，未覆盖所有测试台错误；配置和策略问题也没有全部细分为逻辑交接中的 cause owner |
| 参考文件 | [加载器](../../agent/context/runtime_skills.py) 只加载 SKILL.md；references 不会因链接存在就自动注入 |

上述差距留给后续接入，不在这次文档工作中改变 Agent。原有 handoff 字段与枚举保持
不变，现有 Python 的实际记录以源码为准。新增说明把“skill 希望检查什么”与
“现在代码已经做了什么”分别写清楚。

## 后续检查重点

接入时优先核对候选哈希和计划身份、两条验证路径的器件与时钟约束、阶段失败分类，
以及 VerificationObservation 到错误检索和候选选择的字段传递。只有真实运行的
阶段和测试覆盖才能用于效果评测；这一轮的文件检查不等于 Vivado 通过。
