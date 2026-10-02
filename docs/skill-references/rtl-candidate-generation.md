# rtl-candidate-generation 参考与适配说明

## 在项目中的作用

这是拆题、设计经验检索之后的第三个 skill：依据原始题目、ProblemDefinition 和
选中的 DesignGuidance，生成第一版完整 RTL。模型输出代码；宿主程序提取代码、
计算哈希、归档，再交给静态检查和 Vivado 验证。

主文件是 [SKILL.md](../../skill/rtl-candidate-generation/SKILL.md)，已有实现指导放在
[guidance.md](../../skill/rtl-candidate-generation/references/guidance.md)，宿主职责和原有交接定义集中在
[handoff.md](../../skill/rtl-candidate-generation/references/handoff.md)。本次保留
CandidateAttempt 的原有逻辑接口，没有修改前两个 skill、经验目录或 Python 路由。

## 参考资料与取舍

以下资料于 2026-10-03 查阅。采用适合本项目的原则，指令按本项目流程重新表述。

| 资料 | 用到的部分 | 本项目如何适配 |
| --- | --- | --- |
| [rtl-skills vdesign](https://github.com/phamcuong21478/rtl-skills/blob/main/skills/vdesign/SKILL.md) | 保持接口、明确存储与时序、按行为选择结构 | 在生成代码时核对输出和状态；不新增提案、骨架或多阶段 IP 文档流程 |
| [rtl-skills vfill](https://github.com/phamcuong21478/rtl-skills/blob/main/skills/vfill/SKILL.md) | 按设计要求完成实现 | 本项目直接交付完整 DUT 与 helpers；沿用自己的检查和修复阶段 |
| [lowRISC Verilog Coding Style](https://github.com/lowRISC/style-guides/blob/master/VerilogCodingStyle.md) | 组合与时序赋值、明确优先级、位宽和符号处理 | 保留题目要求的复位、接口和存储行为；不套用其统一命名、复位或禁止锁存器等项目约定 |
| [AMD ROSS Vivado RTL Lint](https://github.com/Xilinx/ross-ai-assistant/blob/main/skills/vivado-rtl-lint/SKILL.md) | 主指令与细节参考分开，工具结论对应实际报告 | 这里只做生成前的代码推演；实际 lint、仿真与综合由后续阶段负责，不引入 ROSS 专用 MCP 调用 |
| [NVIDIA VerilogEval sv-generate](https://github.com/NVlabs/verilog-eval/blob/main/scripts/sv-generate) | 区分 spec-to-RTL 和代码补全，关注完整代码及组合逻辑写法 | 保留本项目单个代码围栏输出；不采用另一任务的缺省时钟边沿或固定类型规则 |
| [AMD UG901 2026.1 SystemVerilog Support](https://docs.amd.com/r/en-US/ug901-vivado-synthesis/SystemVerilog-Support) | 综合语言支持的官方依据 | 使用项目配置的 SystemVerilog 能力，不臆定某个旧语言年份 |

## 本轮补充的内容

- 把需求对应到输出表达式、寄存器及其更新条件，生成前逐项核对覆盖情况。
- 补充同沿旧值与新值、同时控制、终值脉冲、连续事务的推演。
- 补充运算前扩位、有符号解释、计数与地址宽度的区别。
- 参数检查覆盖允许的最小值和非二次幂深度，而不只看默认配置。
- 明确模型只返回 RTL，CandidateAttempt JSON、路径和哈希由宿主程序生成。
- 主文件按确认要求、选择结构、实现逻辑、对照题目核对、返回源码组织。
- 输出统一为一个代码围栏，DUT 和 helpers 一起保存为 candidate.sv。
- 将原有 CandidateAttempt JSON 原样移到交接参考文件，主文件不再要求模型调用自身或管理归档。

这次整理没有新增案例；原有实现指导保留。归档和预算规则仍由宿主程序负责，移动说明
不会新增执行能力。主文件保留完整的核心 RTL 规则，便于当前加载方式直接使用。

这些规则面向题目描述的行为，不按题号匹配实现，也没有增加参考答案输入。

## 与当前代码的对应

| 项目 | 当前实现及限制 |
| --- | --- |
| 模型输入 | [prompts.py](../../agent/context/prompts.py) 组装原题、接口、拆题结果、选中经验和主 skill |
| 输出包装 | 同文件要求完整 Verilog 代码围栏；[runtime.py](../../agent/solver/runtime.py) 提取后保存为单个 candidate.sv，helpers 应放在同一源码中 |
| 调用及归档 | runtime 记录模型调用、检查 finish_reason、计算源码哈希、去重并归档，然后静态检查 |
| 参考文件 | [加载器](../../agent/context/runtime_skills.py) 只加载 SKILL.md；references 尚未自动进入模型上下文，因此核心生成规则保留在主文件 |
| 工具配置 | [candidate.py](../../agent/tools/vivado/candidate.py) 默认 Vivado 2026.1、器件 xczu3eg-sbva484-1-e；这些是当前代码配置，生成使用运行时给定约束 |
| 候选哈希 | 当前 runtime 使用提取后 UTF-8 源码的 SHA-256；单文件归档的 candidate_hash 与之对应，skill 已按此说明 |
| 逻辑交接与代码差异 | 原有逻辑 JSON 移至 handoff.md，字段和状态值保持不变；当前调用记录与归档记录分开存储，需要按实际代码核对映射 |

具体映射仍有以下区别：逻辑交接使用 `basis.design_guidance_ids`，当前归档基础信息使用
`basis.guidance_ids`；调用记录保存 finish_reason、用量等信息，归档中的 generation 使用
model_name、model_version、parameters、prompt 等字段。逻辑状态也不能直接视为 runtime
停止原因的字符串。本次仅整理说明，后续接入检查应逐项核对这些字段。

后续接入应核对逻辑交接与实际记录的字段名称、哈希定义和失败状态。本次没有扩大
源码包装接口，也没有把尚未实现的检查写成已经通过的功能。

## 后续怎样评估效果

在相同模型、采样参数、工具和修复预算下，对比修改前后的首轮功能正确率、编译与
综合结果、最终正确率、耗时和 token 消耗。重点观察同沿更新、复位优先级、位宽、
输出有效窗口和参数边界是否改善。文档检查只能确认结构和链接，效果需要真实解题评测。
