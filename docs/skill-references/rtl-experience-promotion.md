# rtl-experience-promotion：内容说明与参考资料

## 在流程中做什么

这一步把运行内的经验候选审查成以后可检索的经验。它在解题流程之外单独执行，
不是答完一题后自动修改经验库。

```text
运行内 candidate 经验 + 原始证据 + 当前经验目录
    → 审查原因、适用条件、证据范围和重复内容
    → PromotionResult：逐条决定 + 发布结果
    → 新版本经验快照
    → 后续初始化 → 设计经验检索 / 错误经验检索
```

正在运行的题目继续使用启动时取得的快照。设计经验和错误经验保持各自类型，
由对应检索阶段使用；整理阶段负责保证它们可以在同一套快照中被一致读取。

## 这次完善了什么

| 文件 | 作用 |
| --- | --- |
| [SKILL.md](../../skill/rtl-experience-promotion/SKILL.md) | 说明证据审查、经验整理、重复处理、评估和发布顺序 |
| [references/review.md](../../skill/rtl-experience-promotion/references/review.md) | 对应候选字段与现有检索字段，说明匹配条件、需求编号、目录顺序与多文件发布的关系 |
| [references/handoff.md](../../skill/rtl-experience-promotion/references/handoff.md) | 保存原有 `PromotionResult` JSON、状态和发布结果含义 |

重点补充：

- `invariants_or_actions` 对错误经验对应 `actions`，对设计经验对应 `invariants`。
- `counterindications_or_avoid_when` 分别对应 `counterindications` 和 `avoid_when`。
- `merged` 是一次审查决定；合并后能被检索的条目仍使用 `trust_state = promoted`。
- 旧题目的 `R1` 不能直接作为新题目的 `R1`。历史需求编号只能说明来源，检索结果
  需要重新对应当前 `ProblemDefinition`。
- 现有检索按目录顺序取少量条目，因此整理时不能把“按 ID 排序”当作无影响的格式操作。
- 两个经验目录若一起更新，发布机制需要保证下一次初始化读到同一版本的一组文件。

仍然保留现有 JSON 字段和枚举。没有建立新的路由、发布器、数据库或真实经验条目。

## 已核对的外部资料

核对日期：2026-10-03。

| 资料 | 有用的部分 | 在 Fodex 中怎样使用 |
| --- | --- | --- |
| [LangChain memory overview](https://docs.langchain.com/oss/python/concepts/memory) | 记忆集合的更新需要处理重复、更新和检索问题；后台整理可以与主任务分开 | 把整理与当前解题分开，审查整个检索集合的效果，沿用项目快照制度 |
| [Voyager SkillManager](https://github.com/MineDojo/Voyager/blob/main/voyager/agents/skill.py) | 检索记录需要稳定身份，存储内容与检索索引应一致 | 检查经验 ID、类型、条件及其实际检索结果；没有引入向量库或自动覆盖历史记录 |
| [AMD ROSS RTL lint skill](https://github.com/Xilinx/ross-ai-assistant/blob/main/skills/vivado-rtl-lint/SKILL.md) | 根据实际报告给出结论，并将操作说明与具体处理资料分开 | 审查文字引用保留的验证证据，不把文字本身当作工具结果 |
| [Agent Skills specification](https://agentskills.io/specification) | 明确描述与触发场景，按需要阅读参考文件 | `description` 明确是解题外整理，主文件包含关键流程，映射和交接细节放在引用文件 |

外部项目为组织方法提供参考。`candidate → verified → promoted`、独立整理、
固定快照和评测要求来自本仓库的[运行时经验策略](../runtime-experience-policy.md)，
不是 AMD 官方新增比赛规则，也不是上述项目现成提供的 RTL 晋升实现。

## 与当前代码的对应情况

核对文件：

- [agent/solver/stages.py](../../agent/solver/stages.py)：`catalog_snapshot()`、`design_guidance()`、`error_guidance()`。
- [agent/context/prompts.py](../../agent/context/prompts.py)：当前设计/错误经验源的默认位置。
- [agent/context/runtime_skills.py](../../agent/context/runtime_skills.py)：包含该名称的白名单和独立整理受众检查。
- [agent/solver/runtime.py](../../agent/solver/runtime.py)：没有自动调用经验晋升。

当前快照从两份 JSON 目录合并条目，检查跨目录 ID 唯一性，并且只保留
`trust_state = promoted` 的条目。旧记录的 `verification.status = verified`
不等于通过新的晋升流程。

后续接入还需要解决这些实际差距：

1. 仓库尚无完整晋升执行器、版本清单、未来快照指针或回滚发布实现。本文写清楚
   它们需要满足的条件，没有声称它们已经存在。
2. 当前设计检索把 `preconditions` 当作必须出现在特征集合中的字符串；错误检索
   主要匹配诊断文字和简单排除条件。任意英文适用条件不能自动得到验证。
3. 当前设计检索直接复制条目中的历史 `requirement_ids`，尚未完成与新题目的绑定。
4. 当前初始化顺序读取两个目录并计算组合哈希，还没有与独立发布器配合的整组版本
   选择机制。正式加入并发晋升前，需要保证读取版本一致。
5. `references/` 目前不会随 `SKILL.md` 自动加载；详细映射需要由后续接入的整理过程
   明确读取或实现，核心信任状态与阶段边界已保留在主文件。

经验整理应适应这些接口能力。一个条件还无法由检索判断时，应保留条件并等待接口
支持，不能删掉该条件把经验变得“容易命中”。

## 评估与微调的关系

微调更新模型参数；经验整理更新后续检索内容，两者作用不同。比较经验效果时，
固定模型及求解配置，并分别测量不使用经验、只使用错误经验、同时使用两种经验。
记录首轮/最终通过率、修复次数、误匹配、时间和上下文成本。

经验来源题目与评测题目应分开；如果模型做过微调，也应记录训练数据范围，避免把
见过同一道题的结果当成新题泛化能力。比较和数据划分遵循项目已有评测策略。

本轮只检查文档、接口和链接，没有发布目录、晋升条目或运行新的评测。
