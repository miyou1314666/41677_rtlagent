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

代码入口：[runtime.py](../../agent/solver/runtime.py)、[stages.py](../../agent/solver/stages.py)。以下状态依据 2026-10-03 的代码核对。

- `stages.py` 的 `design_guidance()` 按特征集合匹配前提，按目录顺序默认最多取两条。
- 当前按经验 features 在本题需求文字中匹配编号；没有文字匹配时返回空编号列表。完整语义对应仍待完善。
- 语义匹配、相关性排序、重复合并和时间/token 预算仍需补齐。
- 设计经验目录目前为空；后续可加入经过验证和晋升的设计经验。

## 参考资料

下表保留前期整理采用的资料和方法，便于队友回看。

| 资料 | 采用的内容 |
| --- | --- |
| [rtl-skills DesignPatterns](https://github.com/phamcuong21478/rtl-skills/blob/main/skills/shared/DesignPatterns.md) | 按具体问题识别模式，记录决定、不变量和适用条件 |
| [AMD ROSS RTL lint skill](https://github.com/Xilinx/ross-ai-assistant/blob/main/skills/vivado-rtl-lint/SKILL.md) | 证据应对应实际工具观察，保持工具用途明确 |
| [rtl-agent-team SystemVerilog skill](https://github.com/babyworm/rtl-agent-team/blob/main/skills/systemverilog/SKILL.md) | 按主题组织技术信息，保留接口与类型语义 |
