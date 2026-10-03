# 经验审查与入库

对应 skill：[`rtl-experience-promotion`](../../skill/rtl-experience-promotion/SKILL.md)。[返回流程总览](workflow.md)。

## 做什么

在解题之外审查经验候选，将适用条件清楚、证据充分的经验整理成后续可检索的条目。

## 前后怎么接

经验候选 + 原始证据 + 当前经验目录 → PromotionResult → 后续运行的经验快照。

- 审查原因、适用条件和验证范围，合并重复经验，保留来源。
- 错误经验将 invariants_or_actions 对应到 actions；设计经验对应到 invariants。
- counterindications_or_avoid_when 分别对应 counterindications 和 avoid_when。
- merged 是审查决定；可检索条目的 trust_state 使用 promoted。
- 历史需求编号保留为来源信息，检索时再对应新题需求。

## 当前实现与接入待办

代码入口：[runtime.py](../../agent/solver/runtime.py)、[stages.py](../../agent/solver/stages.py)。以下状态依据 2026-10-03 的代码核对。

- 当前有 skill 和加载白名单，尚无完整晋升执行器、版本发布及回滚实现。
- `catalog_snapshot()` 合并两份目录，检查 ID 唯一性，只保留 promoted 条目。
- 当前检索按简单字符串条件和目录顺序选择条目，经验条件应与这些接口的实际能力对齐。
- 两个目录目前顺序读取；接入并发发布前，需要保证读到同一版本。
- 入库后用保留题目比较正确率、误匹配、修复次数、耗时和上下文开销；微调更新模型后重新比较。

详细规则：[review.md](../../skill/rtl-experience-promotion/references/review.md)、[handoff.md](../../skill/rtl-experience-promotion/references/handoff.md)。

## 参考资料

下表保留前期整理采用的资料和方法，便于队友回看。

| 资料 | 采用的内容 |
| --- | --- |
| [LangChain memory overview](https://docs.langchain.com/oss/python/concepts/memory) | 记忆集合的更新需要处理重复、更新和检索问题；后台整理可以与主任务分开 |
| [Voyager SkillManager](https://github.com/MineDojo/Voyager/blob/main/voyager/agents/skill.py) | 检索记录需要稳定身份，存储内容与检索索引应一致 |
| [AMD ROSS RTL lint skill](https://github.com/Xilinx/ross-ai-assistant/blob/main/skills/vivado-rtl-lint/SKILL.md) | 根据实际报告给出结论，并将操作说明与具体处理资料分开 |
| [Agent Skills specification](https://agentskills.io/specification) | 明确描述与触发场景，按需要阅读参考文件 |