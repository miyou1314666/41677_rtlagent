# RTL skill 流程与接口说明

这份说明把整套 skill 的关系放在一起，供内容审查和后续接入时使用。
当前阶段完善 skill 和文档；模型调用、工具执行、路由及归档仍由现有 Python 负责。

## 一道题怎样流转

```mermaid
flowchart TD
    A[初始化 SolveState] --> B[拆题 ProblemDefinition]
    B --> C[检索设计经验 DesignGuidance]
    C --> D[生成并归档初版]
    D --> E[静态检查]
    E -->|通过| F[Vivado 验证]
    E -->|可修复的代码问题| G[检索错误经验 ErrorGuidance]
    F -->|可修复的代码问题| G
    G --> H[修复并归档子候选]
    H --> E
    F -->|通过| I[选择并发布]
    A -->|无法初始化| I
    B -->|关键要求无法确定| I
    E -->|停止或预算耗尽| I
    F -->|停止或预算耗尽| I
    H -->|没有新的完整候选| I
    I -->|发布完成且允许提取| J[运行内经验候选]
    J -. 独立整理 .-> K[经验晋升]
    K -. 下一次运行 .-> A
```

图中生成失败、经验不可用等分支由既有预算和降级策略处理；没有候选时，选择阶段
仍负责规定的空结果。晋升不在一次解题的重试循环里。

## 各阶段负责什么

| 阶段 | 输入 | 输出及下游 | 详细说明 |
| --- | --- | --- | --- |
| 总流程 | 请求和运行策略 | 选择下一阶段、记录停止原因 | [rtl-solving-workflow](rtl-solving-workflow.md) |
| 初始化 | 原题、配置、预算、存储、经验目录 | SolveState → 拆题 | [rtl-run-initialization](rtl-run-initialization.md) |
| 拆题 | 原题、接口、表格或波形 | ProblemDefinition → 设计经验检索及生成 | [rtl-problem-decomposition](rtl-problem-decomposition.md) |
| 设计经验检索 | 当前需求和固定经验快照 | DesignGuidance → 初版生成 | [rtl-design-memory-retrieval](rtl-design-memory-retrieval.md) |
| 初版生成 | 原题、拆题结果、设计经验 | CandidateAttempt → 静态检查 | [rtl-candidate-generation](rtl-candidate-generation.md) |
| 静态检查 | 归档源码、接口和支持范围 | StaticObservation → 验证或错误经验检索 | [rtl-static-check](rtl-static-check.md) |
| Vivado 验证 | 同一候选、静态结果和既定验证计划 | VerificationObservation → 选择或错误经验检索 | [rtl-vivado-verification](rtl-vivado-verification.md) |
| 错误经验检索 | 当前代码诊断和固定经验快照 | ErrorGuidance → 修复 | [rtl-error-memory-retrieval](rtl-error-memory-retrieval.md) |
| 修复 | 原题、失败源码、诊断、错误经验 | RepairAttempt → 静态检查 | [rtl-candidate-repair](rtl-candidate-repair.md) |
| 选择发布 | 候选历史、各自证据和发布策略 | SelectionRecord 及 solution.v → 可选经验提取 | [rtl-candidate-selection](rtl-candidate-selection.md) |
| 经验提取 | 已发布结果及运行证据 | ExperienceCandidates，存放在本次运行中 | [rtl-experience-extraction](rtl-experience-extraction.md) |
| 经验晋升 | 经验候选、证据、审查和发布权限 | 晋升结果及供后续运行读取的新快照 | [rtl-experience-promotion](rtl-experience-promotion.md) |

## 接口怎样对齐

### 1. 阶段完成与验证通过分别记录

- 初版生成完成用 `generated`，修复完成用 `repaired`，均交出一个新的归档候选。
- 静态检查使用 `status`，Vivado 验证使用 `outcome`。刚生成或刚修复的源码需要自己的检查结果。
- 修复入口同时检查 `cause.owner = candidate`、`actionable = true`、`retryable = true` 和剩余预算。
- `matched` 和 `empty` 都是经验检索的正常出口；`skipped`、`unavailable` 遵循已配置策略。
- 选择阶段独立判断证据和发布资格。重试次数耗尽不会将失败候选变成合格候选。

### 2. 一个候选始终对应同一份源码

当前模型返回一个完整代码围栏，DUT 与 helpers 一起保存为 `candidate.sv`。
候选哈希是提取后 UTF-8 源码的 SHA-256。每次修复使用新 attempt_id 并关联 parent_attempt_id。
静态观察、验证观察、错误经验、选择记录均关联对应候选，不能挪用父候选的通过结果。

### 3. 需求和经验各自保留身份

拆题产生的需求 ID 对后续阶段保持稳定。设计和错误经验只能引用当前题目的需求 ID；
历史经验中的 ID 需要重新对应。原题、参数范围、时序要求不会因为选中某条经验而改变。
一次解题固定使用同一 snapshot_id/catalog_hash，经验提取不会改变它。

### 4. 验证范围跟着结果走

计划包含哪些阶段，结果就说明哪些阶段实际完成。自测启用时，在候选生成前准备并冻结
测试台。代码编译和综合、模型自测、独立行为验证分别保留证据范围。工具链、目标器件、
时钟、自测设置来自实际配置；其他仓库的默认值不覆盖本项目配置。

## 当前实现还需要核对什么

以下来自本轮静态阅读代码，不是模型或 Vivado 实测结论。

| 项目 | 当前情况 | 后续接入要做的事 |
| --- | --- | --- |
| Skill 加载 | [runtime_skills.py](../../agent/context/runtime_skills.py) 白名单读取主文件，记录哈希 | 按需加载参考文件若需实现，应独立设计；当前核心规则留在主文件 |
| 阶段执行 | [runtime.py](../../agent/solver/runtime.py) 控制阶段，生成和修复主文件进入模型上下文 | 区分加载记录与实际语义执行，逐项落实阶段契约 |
| 拆题及经验匹配 | [stages.py](../../agent/solver/stages.py) 使用确定性提取与简单匹配 | 需补语义覆盖、经验前提核对、当前需求 ID 对应和预算落实 |
| 状态和字段 | 逻辑交接与实际归档存在字段差异 | 对照各 skill 的 handoff 和 [artifacts.py](../../agent/run/artifacts.py)，建立准确映射 |
| 静态检查 | 当前主要为源码支持检查和简单接口比较 | 完整语法、符号、参数及表达式比较需核对覆盖范围 |
| 静态诊断到错误检索 | StaticObservation 使用 gates[].summary，当前 error_guidance 读取 diagnostic.summary | 将失败 gate 的诊断明确传入检索；保持观察记录与候选身份对应 |
| 验证计划 | DUT-only 与 selftest 路径不同，能力声明和约束传入不完全相同 | 核实 simulate 是否实际执行、器件与时钟约束是否一致传递 |
| 选择 | 当前首先接受配置计划通过的候选，允许时回退到未验证候选 | 多候选覆盖比较和发布失败处置按实际功能验证 |
| 经验 | 已有有限错误经验候选提取，尚无完整设计经验提取和独立晋升实现 | 依据现有 [经验策略](../runtime-experience-policy.md) 实现、审查后再使用新目录 |

本轮保留已有 JSON 字段和枚举，不修改 Python。对生成、修复等容易混淆执行者的阶段，
模型生成源码、宿主构造交接对象的职责写清楚；规范定义移入参考文件不等于增加新的接口。

## 资料与后续验证

每个 skill 的同名中文文档分别记录来源链接、采用内容及项目适配。技能格式遵循
[Agent Skills 规范](https://agentskills.io/specification)。英文主文件用于阶段指导，中文说明
用于团队审查。现有前三个 skill 的内容和经验目录保持原样。

文档完成后先检查所有 skill 能被现有加载器读取、交接 JSON 保持一致、引用可解析，
再在后续路由工作中验证完整的状态转换。真正的正确率和耗时改进，需要固定模型和工具
配置，对相同测试题进行前后对比后才能确认。

### 本轮文档检查结果（2026-10-03）

- 12 个主文件均通过现有 RuntimeSkillCatalog 加载，名称与目录一致；基础 frontmatter 字段检查通过。
- 与修改前逐项比较，原有 JSON 交接对象、字段、枚举均保留；移动后的对象可解析。
- 检查 skill、同名说明、总流程说明和 docs/skills.md 共 45 份 Markdown，本地链接与行尾格式通过。
- `python -B -m scripts.check_docs_links` 检查 28 份既有指南，0 个断链；`git diff --check -- skill docs` 通过。
- 修改前后文件哈希核对：本轮仅变更 skill 和上述 docs；前三个 skill、经验 JSON、Agent 及其他代码保持原样。
- 标准 quick_validate.py 缺少 PyYAML，未能运行；没有安装依赖，也没有运行模型或 Vivado。

这些检查确认文档结构和接口定义的一致性。后续接入仍需按上表验证实际字段传递、状态转换和工具配置。
