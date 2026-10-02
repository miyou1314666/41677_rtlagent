# rtl-error-memory-retrieval 参考与适配说明

## 在流程中的作用

[错误经验检索](../../skill/rtl-error-memory-retrieval/SKILL.md)接在静态检查或
Vivado 验证失败之后。宿主程序确认是当前候选代码的问题，而且允许继续修复，
才检索适用的错误经验。输出 ErrorGuidance，交给
[候选修复](../../skill/rtl-candidate-repair/SKILL.md)。

它与设计经验检索共用初始化时冻结的经验快照。设计经验帮助第一次写代码；错误经验
利用本次真实诊断缩小修复范围。匹配不到经验时，修复仍可依据题目和当前诊断进行。

## 参考资料与采用内容

以下资料于 2026-10-03 查阅。技能中的执行方式和交接字段沿用 Fodex。

| 资料 | 用到的部分 | 适配方式 |
| --- | --- | --- |
| [AMD ROSS resolution-guide](https://github.com/Xilinx/ross-ai-assistant/blob/main/skills/vivado-rtl-lint/resolution-guide.md) | 按诊断类型组织原因、动作、理由和验证依据 | 使用当前诊断代码寻找经验，再检查 RTL 结构和前提；保留本项目 promoted 状态与冻结快照规则 |
| [AMD ROSS RTL lint skill](https://github.com/Xilinx/ross-ai-assistant/blob/main/skills/vivado-rtl-lint/SKILL.md) | 实际报告、源位置与规则处理对应 | 使用观察记录中确实出现的诊断；ROSS 的 MCP、报告目录和默认器件没有加入本项目 |
| [NVIDIA RTLFixer](https://github.com/NVlabs/RTLFixer) | 将编译反馈与检索到的指导交给修复模型 | 借用“诊断加适用指导”的组织方式；本项目仍由宿主控制调用，工具链保持 Vivado，不引入其编译器或代理循环 |
| [rtl-skills vdebug](https://github.com/phamcuong21478/rtl-skills/blob/main/skills/vdebug/SKILL.md) | 从失败输出追到逻辑来源，区分观测值与推断 | 匹配条件包括失败阶段、源结构、期望与实际关系；其寄存器总线、临时探针和 IP 工程目录不适用于本流程 |
| [VerilogEval count_failures.py](https://github.com/NVlabs/verilog-eval/blob/main/count_failures.py) | 编译类别、超时及运行错误分别统计 | 保留诊断类别有助于检索；其中 Icarus 专属消息不当成 Vivado 诊断，也不把超时直接归因于 RTL |
| [Agent Skills 格式规范](https://agentskills.io/specification) | 名称、描述、主文件与参考文件 | 主文件保留匹配步骤；现有 JSON 交接单独存放，不增加自动触发机制 |

## 本次完善

- 按“读当前失败、检查适用条件、排序合并、形成指导、控制长度”组织正文。
- 同一报错代码仍要结合源结构判断；把早期原因与后续连带错误区分开。
- 必要条件分为有依据、冲突、未知；设备或工具特定经验要匹配实际运行配置。
- 合并原因和动作一致的重复经验；无法判断的冲突动作不一起传给修复模型。
- 明确 `supported_cause` 是历史原因，`match_basis` 是本次匹配依据。
- `preserve_requirement_ids` 对应当前题目，修复后仍需要新的验证结果。
- [原有 ErrorGuidance JSON](../../skill/rtl-error-memory-retrieval/references/handoff.md)字段和状态原样保留。

没有新增经验条目或题目答案。现有 `experiences/lessons.json` 的旧记录仍保持原样；
`verified` 记录需要按独立晋升流程整理后，才能成为可检索的 `promoted` 条目。

## 当前代码与后续接入检查

| 项目 | 已核实的当前实现 | 文档完善后仍需接入核对的内容 |
| --- | --- | --- |
| 调用位置 | [runtime.py](../../agent/solver/runtime.py)在可重试的候选失败后调用 `error_guidance`，并补入观察记录引用 | 保持候选身份、失败归属与检索输入一致 |
| 条目选择 | [stages.py](../../agent/solver/stages.py)按 `error_lesson`、`promoted` 过滤，以长度至少 8 的代码或短语匹配 diagnostic.summary，默认最多两条 | 精确代码排序、工具版本、必要前提、重复合并与冲突动作尚未完整实现 |
| 静态失败 | 静态信息保存在 `gates[].summary`；当前检索函数读取 `diagnostic.summary` | 静态失败直接传入时检索文本为空，需要宿主统一取到失败 gate 的诊断 |
| 查询字段 | 当前 stage 来自最后一个阶段，代码数组为空，稳定短语使用截取摘要 | 应对应真正产生诊断的阶段与代码；保留原诊断中的有用位置和期望/实际信息 |
| 检索预算 | 当前记录包含 `max_items` | 主文件规定的上下文长度、检索时间预算尚未完整实现 |
| 输出状态 | 函数处理 `matched`、`empty`、`skipped`；快照失败由外层记录 | 后续核对 `unavailable` 与快照失败的映射，保持状态语义一致 |
| 加载范围 | [runtime_skills.py](../../agent/context/runtime_skills.py)只读取 SKILL.md | handoff.md 不会自动进入模型上下文，核心匹配规则已保留在主文件 |

本轮只完善 skill 和说明。上述差异没有通过文档修改变成新的运行时代码能力。

## 后续评估

在相同模型、修复次数和工具预算下，对比关闭错误经验和使用已晋升错误经验的结果。
记录正确匹配、错误匹配、修复成功率、重复报错、耗时与上下文长度；评测题目与经验
来源分开，才能判断经验是否帮助解决新题。
