# 经验提取

对应 skill：[`rtl-experience-extraction`](../../skill/rtl-experience-extraction/SKILL.md)。[返回流程总览](workflow.md)。

## 做什么

最终输出保存后，从本题代码、修复差异和验证结果中整理以后可用的经验候选。

## 前后怎么接

题目定义 + 尝试与验证记录 + 选择记录 → ExperienceCandidates → 独立经验晋升。

- 错误经验记录发生条件、原因、修改方法和重跑结果；设计经验记录适用结构与需要保持的行为。
- 结论附上原运行证据，工具、器件、时钟和参数影响结论时一并保留。
- 经验以 candidate 状态保存在本次运行的 `experience/candidates.json`。
- 每次单题入口结束后都会把这些权威运行记录校验并汇总到工程根目录
  `experience-review/candidates.json`（路径可覆盖）；批量入口收尾再做幂等复核。集中视图
  只增加 review status 和 provenance，不改变信任状态。
- 经验不足时返回空集合，已经保存的解题结果保持有效。

## 当前实现与接入待办

代码入口：[runtime.py](../../agent/solver/runtime.py)、[stages.py](../../agent/solver/stages.py)。以下状态依据 2026-10-04 的代码核对。

- `extract_experience()` 使用仅限关键字参数的统一入口，把同一份已验证选择证据分别路由给设计模式和错误修复提取器，并校验候选 ID、类型、信任状态、证据引用及源码哈希。
- `design_pattern` 不要求先发生失败：所选源码哈希必须与归档一致、验证观察必须通过且具有实际范围，再从题目特征与源码共同确认的有限结构中最多提取两条。目前覆盖向量按位/逻辑操作区分、显式向量拼接、无状态组合数据流、时钟计数更新和单事件时序状态。
- `error_lesson` 要求选中的修复版通过验证、父版是可修复的候选失败、有观察引用，且完整差异不超过 20 行。父版失败可来自静态门禁或 Vivado；后者使用诊断代码/稳定短语，前者优先使用 gate 代码，缺少代码时保留脱敏后的稳定失败摘要并明确要求晋升前复核原因。
- `published_empty` 不再加载提取 Skill，而是直接记录 `skipped`；无所选源码时不会执行无效提取。
- 当前输出 extracted 或 empty；发布后提取异常记录为 failed，预算已耗尽时记录 skipped，保留已发布答案。
- `content_hash` 对应按排序键、紧凑格式序列化的 candidates 数组，接入时沿用这个计算对象。
- `agent.run.experience_review` 是 post-solve 消费者：它复核集合哈希、候选字段、attempt
  与 observation 引用，使用内容哈希跨运行去重，并在仓库候选审查目录保留原子版本；
  求解状态机不导入它，`agent.main` 只在求解完成并解除 deadline 后调用。

2026-10-09 已把主 Skill 收窄为这两个现有提取器及其精确门禁：只有验证通过的
选择可产出候选，设计模式最多两条且仅限五类识别器，错误经验限一个直接父子修复链；
未验证发布会得到 empty，不再承诺通用语义抽取或因果证明。

详细规则：[evidence.md](../../skill/rtl-experience-extraction/references/evidence.md)、[handoff.md](../../skill/rtl-experience-extraction/references/handoff.md)。

## 参考资料

下表保留前期整理采用的资料和方法，便于队友回看。

| 资料 | 采用的内容 |
| --- | --- |
| [AMD ROSS RTL lint skill](https://github.com/Xilinx/ross-ai-assistant/blob/main/skills/vivado-rtl-lint/SKILL.md) | 明确目的、所需输入和结果依据，细节放到关联资料 |
| [LangChain memory overview](https://docs.langchain.com/oss/python/concepts/memory) | 区分单次过程中的状态与跨运行记忆；写入时机影响主任务延迟 |
| [Voyager SkillManager](https://github.com/MineDojo/Voyager/blob/main/voyager/agents/skill.py) | 按独立能力保存简明描述，供后续选择使用 |
| [Agent Skills specification](https://agentskills.io/specification) | `SKILL.md` 的名称、描述和正文分工，较长内容放在 `references/` |
