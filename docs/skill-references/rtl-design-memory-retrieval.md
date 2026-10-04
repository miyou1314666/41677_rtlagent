# 设计经验检索

对应 skill：[`rtl-design-memory-retrieval`](../../skill/rtl-design-memory-retrieval/SKILL.md)。[返回流程总览](workflow.md)。

## 做什么

根据本题要求选少量适用的设计经验，帮助生成第一版代码。没有匹配经验时，继续按题目生成。

## 前后怎么接

ProblemDefinition + 本题经验快照 → DesignGuidance（设计建议）→ 初版生成。

- 选择 `promoted` 状态的 `design_pattern`，先检查条件，再决定是否使用。
- 核对计数方式、状态更新、复位、优先级、参数范围；工具相关经验还要核对运行配置。
- 每条建议对应本题的需求编号，保留具体设计决定和适用条件。
- 合并重复建议，控制条数和上下文长度。

## 当前实现与接入待办

代码入口：[runtime.py](../../agent/solver/runtime.py)、[stages.py](../../agent/solver/stages.py)、
[guidance.py](../../agent/context/guidance.py)。以下状态依据 2026-10-04 的代码核对。

- `design_guidance()` 同时要求前提满足且经验 features 与当前题目特征有交集；空前提不再让无关经验进入提示词。
- 候选按匹配特征数、对应需求数和稳定 ID 排序；设计决定、前提、适用条件和排除条件均相同的条目合并 memory IDs，再应用默认两条和 4000 字符精简视图上限。
- 常用检索特征带有需求文字提示词映射，用于绑定当前需求编号；整次提示词已有保守
  输入 token 预算，并会按排名移除指导尾项。模型专用 tokenizer、时间预算和更复杂的
  跨句语义、冲突推理仍需补齐。
- 完整 `DesignGuidance` 保留快照、查询、选择依据和拒绝统计用于归档；模型只收到需求 ID、设计决策、不变量、前提、禁用条件和局限。
- `skipped` 作为有意省略可继续进入首次生成；损坏或不可用的知识快照仍在初始化边界阻塞。
- 设计经验目录当前含两条已审核晋升经验：向量按位/标量逻辑运算语义和显式向量拼接。
  2026-10-04 的发布后相似题运行从快照 `sha256:5c379319584a76f0` 命中两条经验，
  并通过 Vivado 编译、展开、模型来源自测和综合；这证明路由和检索接线，不单独证明模型收益。

## 参考资料

下表保留前期整理采用的资料和方法，便于队友回看。

| 资料 | 采用的内容 |
| --- | --- |
| [rtl-skills DesignPatterns](https://github.com/phamcuong21478/rtl-skills/blob/main/skills/shared/DesignPatterns.md) | 按具体问题识别模式，记录决定、不变量和适用条件 |
| [AMD ROSS RTL lint skill](https://github.com/Xilinx/ross-ai-assistant/blob/main/skills/vivado-rtl-lint/SKILL.md) | 证据应对应实际工具观察，保持工具用途明确 |
| [rtl-agent-team SystemVerilog skill](https://github.com/babyworm/rtl-agent-team/blob/main/skills/systemverilog/SKILL.md) | 按主题组织技术信息，保留接口与类型语义 |
