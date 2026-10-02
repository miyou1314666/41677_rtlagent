# rtl-experience-extraction：内容说明与参考资料

## 在流程中做什么

这一步接在候选选择和最终输出保存之后。它阅读本次运行保留下来的题目要求、
候选代码、修复差异和验证结果，把其中有依据、以后能用的结论整理成经验候选。
结果保存在本次运行内，状态为 `candidate`。

两种经验分别回答：

- **错误经验**：什么条件下发生了什么错误，原因是什么，怎样修正，重跑验证了什么。
- **设计经验**：哪些需求适合哪种结构，需要保持什么行为，有什么适用条件和限制。

完整联系是：

```text
题目定义 + 候选尝试 + 静态/工具观测 + 选择记录
    → rtl-experience-extraction
    → 本次运行的 ExperienceCandidates
    → 独立的 rtl-experience-promotion
    → 后续运行初始化时读取的新经验快照
```

提取失败或没有经验，不会改变已经选定的 RTL。原题、完整代码和日志继续保留在
运行归档中；供以后检索的经验文字只保留实现方法、条件和证据引用。

## 这次完善了什么

| 文件 | 作用 |
| --- | --- |
| [SKILL.md](../../skill/rtl-experience-extraction/SKILL.md) | 明确何时提取、怎样形成结论、两种经验怎样填字段，以及结果状态 |
| [references/evidence.md](../../skill/rtl-experience-extraction/references/evidence.md) | 说明不同验证结果支持什么结论、怎样保留参数和时序条件、怎样区分已有经验的再次使用 |
| [references/handoff.md](../../skill/rtl-experience-extraction/references/handoff.md) | 保存原有 `ExperienceCandidates` JSON 和字段含义，原字段与枚举不变 |

主要调整：

1. 用实际字段解释应该写什么，避免生成只有“检查代码、再次验证”的空泛经验。
2. 区分“这次修改之后通过了”和“证据说明这个原因被修正了”。改动行数少本身不能证明原因。
3. 分别记录编译、仿真、综合、资源和时序结果的范围；模型自测继续标明测试来源。
4. 工具版本、目标器件、时钟和参数范围影响结论时，从原运行证据保留这些条件。
5. 保留用过的经验 ID，后续整理时可以给已有经验追加证据，减少重复条目。

没有增加题目答案、经验数据或新的模型/工具调用，也没有改变 Agent 路由。

## 已核对的外部资料

核对日期：2026-10-03。以下资料用于确定有用的组织方法，具体信任状态和接口
以 Fodex 现有策略与代码为准。

| 资料 | 采用的做法 | 在本项目中的处理 |
| --- | --- | --- |
| [AMD ROSS RTL lint skill](https://github.com/Xilinx/ross-ai-assistant/blob/main/skills/vivado-rtl-lint/SKILL.md) | 明确目的、所需输入和结果依据，细节放到关联资料 | 本阶段读取已有观测；没有加入它的 lint 命令、MCP 工具名或触发机制 |
| [LangChain memory overview](https://docs.langchain.com/oss/python/concepts/memory) | 区分单次过程中的状态与跨运行记忆；写入时机影响主任务延迟 | 沿用本项目发布后提取、单独整理共享经验的流程，不引入 LangGraph 或数据库 |
| [Voyager SkillManager](https://github.com/MineDojo/Voyager/blob/main/voyager/agents/skill.py) | 按独立能力保存简明描述，供后续选择使用 | 保存可复用的条件和实现决策；它存放完整可执行技能代码的方式不适用于本项目的题目经验 |
| [Agent Skills specification](https://agentskills.io/specification) | `SKILL.md` 的名称、描述和正文分工，较长内容放在 `references/` | 主文件保留阶段必需规则，字段表和证据细节分别维护 |

这些项目没有提供 Fodex 的 RTL 经验提取器。修复证据、运行隔离、经验状态和
字段定义来自本仓库的[运行时经验策略](../runtime-experience-policy.md)。

## 与当前代码的对应情况

核对文件：

- [agent/solver/runtime.py](../../agent/solver/runtime.py)：保存最终输出和选择记录后调用提取，写入 `experience/candidates.json`。
- [agent/solver/stages.py](../../agent/solver/stages.py)：`extract_experience()` 实现当前提取条件。
- [agent/run/artifacts.py](../../agent/run/artifacts.py)：保存候选、父子关系、源码身份和阶段证据。
- [agent/context/runtime_skills.py](../../agent/context/runtime_skills.py)：加载对应 `SKILL.md`，不会自动加载 `references/`。

当前实现有明确范围：

1. 只检查被选中且通过配置验证计划的修复子候选，最多产生一条 `error_lesson`。
2. 要求父候选失败归因于候选且可修复、父子都有观测引用、改动摘要完整且变更行数
   不超过 20，并且保留诊断代码。条件不满足时返回空集合。
3. 产生的文字描述“特定诊断之后进行了小范围修改并重新通过”的观察序列；它还没有
   实现完整根因提取，也没有独立验证该小范围修改为什么有效。晋升时仍需审查原证据。
4. 暂未实现 `design_pattern` 提取，也没有全运行候选去重、语义归纳和模型辅助提取。
5. 当前运行输出 `extracted` 或 `empty`，另有 `disposition` 说明；规范中保留的
   `skipped`、`failed` 尚未形成完整的可选阶段处理路径。

当前 `content_hash` 对应按排序键和紧凑分隔符序列化的 `candidates` 数组。
它不是包含该字段的整个 JSON 文件的哈希。后续接入时应保持这一定义一致。

以上差距记录在文档中，本轮不修改代码。主文件的完善说明阶段应如何工作，不等于
所有行为已经由运行时实现。

## 后续如何验证

先检查接口字段、状态、哈希对象和上下游引用一致。真正接入提取能力时，再用
已有归档核对：条件不足是否保持空结果，完整修复链是否能形成具体经验，提取失败
是否保留已发布输出，以及新候选是否仍只能由独立整理阶段处理。

经验对正确率和耗时的影响，应在与经验来源分开的评测题目上测量。本轮只有文档
与结构检查，没有新增实际经验、模型调用或 Vivado 结果。
