# 错误经验检索

对应 skill：[`rtl-error-memory-retrieval`](../../skill/rtl-error-memory-retrieval/SKILL.md)。[返回流程总览](workflow.md)。

## 做什么

根据本次失败诊断，寻找适用的修复经验，帮助下一步缩小修改范围。

## 前后怎么接

当前失败结果 + ProblemDefinition + 经验快照 → ErrorGuidance（修复建议）→ 候选修复。

- 主流程确认是可修复的候选问题且还有预算后，再进入检索。
- 选择 `promoted` 状态的 `error_lesson`；结合诊断、代码结构和适用条件匹配。
- 保留历史原因 supported_cause 和本次匹配依据 match_basis，需求编号对应当前题目。
- 没有经验命中时，修复仍使用原题和当前诊断。

## 当前实现与接入待办

代码入口：[runtime.py](../../agent/solver/runtime.py)、[stages.py](../../agent/solver/stages.py)、
[guidance.py](../../agent/context/guidance.py)。以下状态依据 2026-10-04 的代码核对。

- 共享错误条目必须声明 `match_conditions`：阶段、工具、语言和 RTL 构造非空；
  `tool_versions` 非空时精确匹配，空数组表示该条经验跨版本可移植。
- 静态与 Vivado 观察都会记录诊断生产者和由当前源码/诊断建立的 RTL 构造；DUT-only
  Vivado 预检通过后也会把已核验版本写入报告。
- `error_guidance()` 先执行阶段、工具、版本、语言、RTL 构造和禁用条件硬过滤，再按
  精确诊断代码优先于稳定短语的规则确定性排序；目录顺序不参与排序。
- 原因、动作和条件一致的重复条目会在应用条数限额前合并，并保留全部 memory ID；
  拒绝计数按具体不匹配维度记录。
- 静态失败从 `gates[].summary` 取得检索文字；Vivado 结果使用 `diagnostic.summary`。
  查询同时保留失败阶段、诊断代码、生产者、RTL 构造、题目特征和当前需求 ID。
- 完整 `ErrorGuidance` 保留匹配依据和审计元数据；模型只收到当前需求 ID、支持的
  原因、修复动作、适用条件、禁用条件和局限，并受默认 4000 字符精简视图预算约束。
- 模型 observation 字段可携带源文件、行号和期望/实际值，但只转发上游实际提供的值；
  整次提示词已有保守输入 token 预算，并会按排名移除指导尾项。列级位置、显式冲突经验组、模型专用 tokenizer 和
  时间预算仍需补齐。
- 旧 `verified` 历史记录和旧 `matched_lessons()` 入口已经删除；共享错误目录只包含通过
  全量 closeout 门禁同步的仓库审查种子，不会加载旧库或运行内候选。
- 后续只接受由解题外审查流程发布、含类型、证据、验证范围和晋升元数据的
  `trust_state=promoted` 条目。

2026-10-09 已把主 Skill 对齐为实际硬过滤与排序：阶段、工具、可选精确版本、
语言、RTL 构造、诊断码/稳定短语和字面 counterindication。当前 matcher 不会另外
验证宽度、复位、延迟、参数、器件或时钟。ErrorGuidance 现在只把诊断明确给出的当前
需求写入 `applies_to_requirement_ids`，包括诊断明确关联全部需求的情况；无法映射时发送
`Preserve all other requirements.`，全量结构化映射不会触发逐行题面标签，
不再用全部需求 ID 冒充受影响需求。

详细规则：[handoff.md](../../skill/rtl-error-memory-retrieval/references/handoff.md)。

## 2026-10-05：首条声明错误经验的审查

从 9B 和 27B 归档核实了三组过程赋值目标声明错误：失败候选的输出是 net，修正版只在原 ANSI 声明中加入 `reg`。27B 两组有完整 `[VRFC 10-1280]` 日志、修复后编译/展开/综合结果和独立行为检查；9B 精简包保留源码和结果，缺少原始编译日志。

拟入库动作是定位被写信号的原声明，在允许变量输出时就地合并变量类型，避免新增重复 ANSI 声明；必须保留 net 接口时使用显式内部变量驱动。适用条件同时限制编译阶段、Vivado、SystemVerilog、过程赋值构造和对应诊断。实际 matcher 的 8 个离线探针中，两个符合条件的观察命中，六个不同诊断/阶段/工具/语言/构造/责任方的观察不命中。

原因与动作审查为 verified，发布为 deferred。按[晋升流程](../../skill/rtl-experience-promotion/SKILL.md)，仍需独立保留题的无记忆、错误记忆、错误加设计记忆对照；历史成功修复不能替代新增经验的效果评测。因此这条 `[VRFC 10-1280]` 经验仍未发布。当前目录中的受限语法种子属于另一条仓库审查 bootstrap 路径，只声明夹具和软件回归建立的提取、匹配及门禁行为，不能视为本条经验或模型效果评价。审查记录与源码哈希保存在开发验证目录，不将题解或评测文件加入运行时知识。

## 参考资料

下表保留前期整理采用的资料和方法，便于队友回看。

| 资料 | 采用的内容 |
| --- | --- |
| [AMD ROSS resolution-guide](https://github.com/Xilinx/ross-ai-assistant/blob/main/skills/vivado-rtl-lint/resolution-guide.md) | 按诊断类型组织原因、动作、理由和验证依据 |
| [AMD ROSS RTL lint skill](https://github.com/Xilinx/ross-ai-assistant/blob/main/skills/vivado-rtl-lint/SKILL.md) | 实际报告、源位置与规则处理对应 |
| [NVIDIA RTLFixer](https://github.com/NVlabs/RTLFixer) | 将编译反馈与检索到的指导交给修复模型 |
| [rtl-skills vdebug](https://github.com/phamcuong21478/rtl-skills/blob/main/skills/vdebug/SKILL.md) | 从失败输出追到逻辑来源，区分观测值与推断 |
| [VerilogEval count_failures.py](https://github.com/NVlabs/verilog-eval/blob/main/count_failures.py) | 编译类别、超时及运行错误分别统计 |
| [Agent Skills 格式规范](https://agentskills.io/specification) | 名称、描述、主文件与参考文件 |
