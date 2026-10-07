# RTL Skill 资料与交接说明

## 先看这里

本目录记录丰富各项 Skill 时采用的资料、适配依据及交接说明，供队友查阅。英文 Skill 正文在 `skill/`；实际路由表在 [agent/solver/routing.py](../../agent/solver/routing.py)，程序不会从 docs 加载路由或 Skill。

目前已有程序控制的解题流程。生成和修复只将主 `SKILL.md` 的 `Model Instructions` 传给模型；拆题、经验检索等阶段由 Python 函数执行。完整文件哈希用于归档，维护段与 references 不进入模型输入。下面各篇的“当前实现与接入待办”列出需要补齐的部分。

## 一道题怎么走

```text
输入 prompt
  ↓
初始化 → 拆题 → 设计经验检索 → 初版生成
                                 ↓
                              静态检查 ←────────┐
                                 ↓ 通过         │
                              Vivado 验证       │
                                 │              │
                 可修复的代码错误 → 错误经验检索 → 修复
                                 │
                         通过或达到停止条件
                                 ↓
                         选择并保存最终代码
                                 ↓
                             提取经验候选

每题收尾：运行内候选 → 工程根目录 `experience-review/` 的扁平候选目录
解题之外：审查集中候选及原始证据 → 晋升入库 → 后续题目使用新快照
```

静态检查发现可修复的代码错误，也进入同一个修复回路。是否继续由程序根据失败原因、剩余时间和调用次数决定。

## 每个 skill 负责什么

| 阶段 | 交接说明 | 主要输出 |
| --- | --- | --- |
| 运行初始化 | [rtl-run-initialization](rtl-run-initialization.md) | SolveState：本题运行信息 |
| 题目拆解 | [rtl-problem-decomposition](rtl-problem-decomposition.md) | ProblemDefinition：题目要求 |
| 设计经验检索 | [rtl-design-memory-retrieval](rtl-design-memory-retrieval.md) | DesignGuidance：设计建议 |
| 初版代码生成 | [rtl-candidate-generation](rtl-candidate-generation.md) | CandidateAttempt：初版候选 |
| 静态检查 | [rtl-static-check](rtl-static-check.md) | StaticObservation：静态结果 |
| Vivado 验证 | [rtl-vivado-verification](rtl-vivado-verification.md) | VerificationObservation：工具结果 |
| 错误经验检索 | [rtl-error-memory-retrieval](rtl-error-memory-retrieval.md) | ErrorGuidance：修复建议 |
| 候选修复 | [rtl-candidate-repair](rtl-candidate-repair.md) | CandidateAttempt：修复候选 |
| 候选选择与输出 | [rtl-candidate-selection](rtl-candidate-selection.md) | SelectionRecord + solution.v |
| 经验提取 | [rtl-experience-extraction](rtl-experience-extraction.md) | ExperienceCandidates：待审经验 |
| 经验审查与入库 | [rtl-experience-promotion](rtl-experience-promotion.md) | PromotionResult：入库决定 |

总流程规则见 [rtl-solving-workflow](rtl-solving-workflow.md)。

## 接口统一的几个要点

- **候选代码**：生成返回完整 RTL；修复可返回严格单文件 diff，由宿主重建完整 RTL。DUT 与辅助模块保存在同一个 `candidate.sv`，完整源码用于计算哈希。初版状态为 generated，修复版为 repaired，两者都进入静态检查。
- **版本对应**：用 attempt_id 和 candidate_hash 关联代码与检查结果；哈希按提取后的 UTF-8 源码计算 SHA-256。修复记录保留 parent_attempt_id。
- **检查状态**：静态结果使用 status，Vivado 结果使用 outcome。修复需要明确的代码问题、可用诊断和剩余预算。
- **经验输入**：一次解题使用固定快照；matched 和 empty 都可继续。经验建议中的需求编号对应本题。
- **模型与程序**：模型生成 RTL；程序负责调用、归档、哈希、工具执行、门禁和最终输出。
- **自测**：`generate` 在 RTL 生成前准备测试台；`auto` 在首次静态检查通过且工具可用后准备；`off` 不生成。准备好的测试台沿修复链冻结复用。DUT-only 路径检查编译和综合，自测路径另有功能仿真。

字段细节见各 skill 的 references/handoff.md。接入时将这些定义与现有归档字段逐项对应。

## 当前接入状态与后续优先级

本次门禁和交接接入见[Skill 初稿与路由接入（待审核）](../skill-draft.md)。当前已经完成：

- 静态失败和 Vivado 失败都可形成结构化观察并进入错误检索、修复和经验候选提取；
- 检索结果绑定本题需求 ID；错误经验按阶段、工具、版本、语言、RTL 构造和诊断硬过滤，
  再按精确诊断代码优先于稳定短语确定性排序；
- 生成、修复、归档和最终发布状态已经对齐；
- `python -B -m scripts.experience_catalog inspect` 可检查当前经验快照，
  `publish-reviewed` 可在解题之外原子发布一条已经完成审查和评价的经验。
- `agent.main` 会在每次求解结束后用 `agent.run.experience_review` 校验并幂等汇总运行内候选，
  默认写入工程根目录的 `experience-review/`，也允许显式覆盖路径；`scripts.batch_eval` 在
  批次结束后复核。集中目录不是运行时知识，也不会替代 promotion 的证据、冲突和保留题审查。

剩余工作按以下顺序推进：

| 顺序 | 要做什么 | 主要位置 |
| --- | --- | --- |
| 1 | 补充拆题语义、接口检查和验证诊断能力 | stages.py、agent/tools/ |
| 2 | 在固定题集上验证 Skill 模型投影的正确率与 token 收益 | runtime_skills.py、prompts.py、batch_eval.py |
| 3 | 统一两条 Vivado 路径的配置与时钟记录 | agent/verification/、agent/tools/vivado/ |
| 4 | 建立解题外审查、因果判断和候选到正式条目的字段转换流程 | rtl-experience-promotion、维护流程 |
| 5 | 增加目录级重复/冲突处置及跨类型批量原子发布 | scripts/experience_catalog.py |

单条发布命令只负责校验和安全写入，不会判断经验是否值得晋升。后续改动按审查通过的范围进行。

目前两条验证路径默认 Vivado 2026.1、器件 xczu3eg-sbva484-1-e；DUT-only 只对 clk/clock 加 5 ns 时钟，自测路径尚未传入 XDC。时钟配置是需要单独解决的实际问题。

## 怎么检查改动是否有效

接入后先用模拟模型检查阶段顺序、失败分支、次数限制和归档，再跑真实单题验证。比较 skill 效果时固定模型、工具、采样参数和修复预算，记录首轮与最终正确率、耗时和 token 消耗。

比赛接口和评分以组委会 [API_CONTRACT](https://gitee.com/Vickyiii/rtlagent2026/blob/main/docs/API_CONTRACT.md) 与 [SCORING](https://gitee.com/Vickyiii/rtlagent2026/blob/main/SCORING.md) 为准。前期资料整理时这两页未能读取；本目录的实现说明依据仓库代码。

相关文档：[系统架构](../architecture.md)、[Skill 归属](../skills.md)、[经验策略](../runtime-experience-policy.md)。
