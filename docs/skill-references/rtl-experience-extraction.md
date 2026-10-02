# 经验提取

对应 skill：[`rtl-experience-extraction`](../../skill/rtl-experience-extraction/SKILL.md)。[返回流程总览](workflow.md)。

## 做什么

最终输出保存后，从本题代码、修复差异和验证结果中整理以后可用的经验候选。

## 前后怎么接

题目定义 + 尝试与验证记录 + 选择记录 → ExperienceCandidates → 独立经验晋升。

- 错误经验记录发生条件、原因、修改方法和重跑结果；设计经验记录适用结构与需要保持的行为。
- 结论附上原运行证据，工具、器件、时钟和参数影响结论时一并保留。
- 经验以 candidate 状态保存在本次运行的 `experience/candidates.json`。
- 经验不足时返回空集合，已经保存的解题结果保持有效。

## 当前实现与接入待办

代码入口：[runtime.py](../../agent/solver/runtime.py)、[stages.py](../../agent/solver/stages.py)。以下状态依据 2026-10-03 的代码核对。

- `stages.py` 的 `extract_experience()` 目前最多提取一条 error_lesson。
- 条件包括：选中的修复版通过验证、父版是可修复的候选失败、有观察引用与诊断代码、完整差异不超过 20 行。
- 当前记录的是小范围修改后通过的过程；根因归纳、design_pattern 提取和完整去重仍需补充。
- 当前输出 extracted 或 empty；发布后提取异常记录为 failed，预算已耗尽时记录 skipped，保留已发布答案。
- `content_hash` 对应按排序键、紧凑格式序列化的 candidates 数组，接入时沿用这个计算对象。

详细规则：[evidence.md](../../skill/rtl-experience-extraction/references/evidence.md)、[handoff.md](../../skill/rtl-experience-extraction/references/handoff.md)。

## 参考资料

下表保留前期整理采用的资料和方法，便于队友回看。

| 资料 | 采用的内容 |
| --- | --- |
| [AMD ROSS RTL lint skill](https://github.com/Xilinx/ross-ai-assistant/blob/main/skills/vivado-rtl-lint/SKILL.md) | 明确目的、所需输入和结果依据，细节放到关联资料 |
| [LangChain memory overview](https://docs.langchain.com/oss/python/concepts/memory) | 区分单次过程中的状态与跨运行记忆；写入时机影响主任务延迟 |
| [Voyager SkillManager](https://github.com/MineDojo/Voyager/blob/main/voyager/agents/skill.py) | 按独立能力保存简明描述，供后续选择使用 |
| [Agent Skills specification](https://agentskills.io/specification) | `SKILL.md` 的名称、描述和正文分工，较长内容放在 `references/` |
