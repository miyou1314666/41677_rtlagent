# rtl-static-check 参考与适配说明

## 在流程中的作用

这是代码生成后的静态检查，也是每次修复后重新进入验证的第一道检查。它回答：
归档的源码是否完整，是否符合当前工具的输入范围，顶层和接口是否与题目一致。
通过后进入 Vivado；发现可修复的候选错误，进入错误经验检索和候选修复。

主文件是 [SKILL.md](../../skill/rtl-static-check/SKILL.md)。
[checks.md](../../skill/rtl-static-check/references/checks.md) 补充接口和诊断的解释，
[handoff.md](../../skill/rtl-static-check/references/handoff.md) 保存原有
StaticObservation JSON，字段和状态值保持不变。本轮只改 skill 和说明文档。

## 参考资料与适配

以下资料于 2026-10-03 查阅。采用与本项目检查阶段有关的做法，没有复制外部项目的执行流程。

| 资料 | 采用的内容 | 本项目的取舍 |
| --- | --- | --- |
| [AMD ROSS Vivado RTL Lint](https://github.com/Xilinx/ross-ai-assistant/blob/main/skills/vivado-rtl-lint/SKILL.md) | 诊断对应实际报告、规则编号、源码位置；主文件链接详细参考 | 本阶段使用现有静态工具，不新增 ROSS MCP 或 synth_design -lint 调用，不采用其器件默认值 |
| [Verible lint 文档](https://chipsalliance.github.io/verible/verilog_lint.html) | 区分语法检查与可配置风格规则 | 题目接口决定硬要求，命名和格式建议不直接拒绝候选；未安装或接入新的检查器 |
| [Verilator 诊断文档](https://verilator.org/guide/latest/warnings.html) | 位宽、驱动、缺失模块等诊断需要结合上下文；保留代码和位置 | 整理为“诊断后看什么”，未把这些规则写成现有工具已实现的能力 |
| [AMD UG901 2026.1：Latches](https://docs.amd.com/r/en-US/ug901-vivado-synthesis/Latches) | 锁存器报告需要确认设计是否有意使用存储行为 | 拆题要求电平敏感存储时保留该行为；意外锁存器再联系缺失赋值路径分析 |

技能结构采用简洁的 name/description、阶段输入、步骤、输出与按需参考文件。详细 JSON
移至 handoff.md，未新增路由配置、脚本、示例或通用知识库。

## 本项目需要明确的规则

- 初次生成成功的逻辑状态是 generated，修复成功是 repaired，两者均进入本阶段。
- 当前源文件是一个 candidate.sv，DUT 与辅助模块放在一起，哈希沿用生成阶段的源码哈希。
- 检查实际声明的位宽、下标方向和 signed 属性，不能仅凭位数相同就认定接口完全一致。
- 参数化、非 ANSI 声明和无法解析的语法要说明覆盖范围，避免把文本检查说成完整语法分析。
- 错误信息保留预期/实际差异、来源和当前题目的需求编号，便于下一步检索与修复。
- 每个修复后的候选重新检查，不沿用父候选的通过记录。

## 与当前代码的对应及差距

| 项目 | 当前代码情况 |
| --- | --- |
| 调用与归档 | [runtime.py](../../agent/solver/runtime.py) 从已归档源码运行 review_text，保存同候选 StaticObservation；非 passed 结果不进入 Vivado |
| 源码范围 | [rtl.py](../../agent/tools/rtl.py) 的 check_standalone 用文本规则查找 include、外部文件与主机操作；不是完整的依赖分析 |
| 接口检查 | check_interface 支持有限 ANSI 声明和纯数字范围；比较端口名称、方向和位数；省略 signed/unsigned，不核对声明顺序、下标方向和参数语义 |
| 暂不支持的形式 | 参数化顶层、符号范围、非 ANSI 等可能返回 unknown；原题只有 prose 接口时，解析结果也有明确限制 |
| 模块检查 | 当前会检查顶层名称是否出现，尚无完整的重复定义、模块配对、辅助层次解析 |
| 结果构造 | [stages.py](../../agent/solver/stages.py) 当前填写 source_support 与 interface 两个 gate；位置、需求编号和诊断代码没有完整提取 |
| 检查范围文字 | 当前 passed 时 established 写 public_interface，比实际文本检查覆盖更宽，后续接入应缩小表述或补足检查 |
| 输入状态映射 | [artifacts.py](../../agent/run/artifacts.py) 的 candidate-attempt.json 已使用 generated/repaired 区分初次生成和修复；runtime 直接把归档源码交给 review_text，没有按这两个字符串另设入口门禁；skill 明确两者均为合法入口 |
| 参考文件 | [加载器](../../agent/context/runtime_skills.py) 只读 SKILL.md，详细参考尚未自动加载 |

本轮没有实现上述缺失能力。主文件给出检查要求及覆盖范围的表达方式，后续接入由
现有工具接口逐项落实，不因为补充文档就声称检查已全部生效。

## 后续检查重点

接入时核对同一 candidate_hash、生成和修复两条入口、unknown 的路由、静态结果到
错误检索的诊断传递，以及实际解析范围与 established 字段。当前修订只需检查加载、
JSON 一致性和文件链接；模型与 Vivado 的效果测试留待对应的接入验证。
