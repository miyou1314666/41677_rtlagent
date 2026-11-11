# 经验审查与入库

对应 skill：[`rtl-experience-promotion`](../../skill/rtl-experience-promotion/SKILL.md)。[返回流程总览](workflow.md)。

## 做什么

在解题之外审查经验候选，将适用条件清楚、证据充分的经验整理成后续可检索的条目。

## 前后怎么接

经验候选 + 原始证据 + 当前经验目录 → PromotionResult → 后续运行的经验快照。

候选可以从单个运行记录读取，也可以从工程根目录 `experience-review/`（或显式覆盖路径）
的扁平候选审查目录选择；后者只是带 provenance 的索引，审查仍须解析原始运行证据，
不能把 `review_status=pending` 当作验证。

- 审查原因、适用条件和验证范围，合并重复经验，保留来源。
- 错误经验将 invariants_or_actions 对应到 actions；设计经验对应到 invariants。
- counterindications_or_avoid_when 分别对应 counterindications 和 avoid_when。
- merged 是审查决定；可检索条目的 trust_state 使用 promoted。
- 历史需求编号保留为来源信息，检索时再对应新题需求。

## 当前实现与接入待办

代码入口：[experience.py](../../agent/context/experience.py)、
[experience_catalog.py](../../scripts/experience_catalog.py)、
[experience_review.py](../../agent/run/experience_review.py)、
[experience_candidates.py](../../scripts/experience_candidates.py)。以下状态依据 2026-10-07 的代码核对。

- `agent.context.experience` 是活动求解唯一的共享经验读取器，严格校验 typed promoted
  条目、证据、审查元数据、目录类型和全局唯一 ID，再冻结组合哈希。
- `agent.main` 在每次求解结束后使用 `agent.run.experience_review` 校验运行内集合，把所有
  类型候选扁平写入默认的工程根目录 `experience-review/` 或显式覆盖目录；同内容候选合并
  provenance，重复收集幂等，并保留锁、原子更新、历史快照和收集结果。批量命令只做收尾
  复核，`scripts.experience_candidates` 保留人工重收集/检查入口。该目录不进入活动求解快照。
- `python -B -m scripts.experience_catalog inspect` 可只读检查当前快照；
  `publish-reviewed` 在解题外发布一条已经完成审查和评价的条目；
  `sync-reviewed-experience-seeds` 幂等同步源码库中分别登记、已经审查的有界
  design/error seeds；旧 `sync-reviewed-seeds` 继续提供只同步错误种子的兼容入口。
- 发布要求预期父哈希、审查者、策略版本、评价引用、证据引用、候选 ID 和原因码；
  对同一目录对串行化发布，先保存父快照，再原子替换对应类型目录，重新读取校验并
  保存新快照与 `PromotionResult`。目录、历史指针或结果写入失败会恢复原目录和指针。
- 发布器依据 `kind=design_pattern|error_lesson` 只写对应类型目录，并保持另一目录字节不变；
  设计条目发布路径已有独立回归覆盖。
- 设计检索按严格特征/前提过滤和匹配强度排序，经验条件应使用 ProblemDefinition 已知
  的稳定特征词；复杂自然语言前提仍不能假定运行时会自动推理。
- `publish-reviewed` 只负责单条经验；种子同步只接受两个 typed 仓库审查清单，并由
  `scripts.closeout run` 在全量软件回归及开发现场审计通过后调用。该回归是发布门禁，
  不会自动判断设计质量、错误因果或晋升运行内 candidate；相同条目幂等跳过，ID 冲突
  阻止写入。两类清单先统一预检，design/error 目录作为一次可回滚事务发布。
- `narrow-preconditions` 只向既有 `promoted` 设计经验追加必需前提，用于排除已确认的
  不适用场景；保留原证据与晋升记录，单独记录审查和检索门禁验证，复用发布器的
  父哈希校验、不可变快照和失败回滚。它不能新增经验、修改动作或扩大适用范围。
  具体边界见[运行时经验策略](../runtime-experience-policy.md)。
- 入库后用保留题目比较正确率、误匹配、修复次数、耗时和上下文开销；微调更新模型后重新比较。

2026-10-09 已在主 Skill 和 handoff 明确自动化边界：审查、因果判断、冲突处理和
保留题评价是发布前的人工/授权流程；当前脚本只发布已经审查的单条、同步已审查 seed，
或收窄已有设计前提。普通运行候选不会因调用发布器而被自动审查或转换。

详细规则：[review.md](../../skill/rtl-experience-promotion/references/review.md)、[handoff.md](../../skill/rtl-experience-promotion/references/handoff.md)。

## 参考资料

下表保留前期整理采用的资料和方法，便于队友回看。

| 资料 | 采用的内容 |
| --- | --- |
| [LangChain memory overview](https://docs.langchain.com/oss/python/concepts/memory) | 记忆集合的更新需要处理重复、更新和检索问题；后台整理可以与主任务分开 |
| [Voyager SkillManager](https://github.com/MineDojo/Voyager/blob/main/voyager/agents/skill.py) | 检索记录需要稳定身份，存储内容与检索索引应一致 |
| [AMD ROSS RTL lint skill](https://github.com/Xilinx/ross-ai-assistant/blob/main/skills/vivado-rtl-lint/SKILL.md) | 根据实际报告给出结论，并将操作说明与具体处理资料分开 |
| [Agent Skills specification](https://agentskills.io/specification) | 明确描述与触发场景，按需要阅读参考文件 |
