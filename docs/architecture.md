# 系统架构

状态：职责归属模型已批准；基础架构和当前融合实现在
`refactor/agent-foundation` 分支。部署方案与模型选择仍属于后续工作。
实现状态和迁移门禁以[迁移计划](migration-plan.md)为准。

## 目标与外部契约

Fodex 使用模型生成 RTL、检查候选方案，并通过有界反馈进行改进。服务入口与
命令行入口共用同一个解题核心。模型选择和部署配置可以替换，且不应改变解题
策略。开发诊断与贡献者工作流必须和最终提交的参赛智能体隔离。

外部要求来自官方[接口契约](https://gitee.com/Vickyiii/rtlagent2026/blob/main/docs/API_CONTRACT.md)
和[评分规则](https://gitee.com/Vickyiii/rtlagent2026/blob/main/SCORING.md)。
本文中的内部模块名与目录布局属于团队设计决策。

| 外部契约 | 对设计的影响 |
| --- | --- |
| 提供鉴权健康检查与同步解题接口；智能体和基线共用一套服务与配置 | 传输层先校验请求并分发运行模式，再构造智能体。健康状态必须反映真实就绪情况。 |
| 单题目录入口；RTL 接口文件可能缺失 | 读取给定题目时不能强制要求 `interface.txt`；无法支持的接口推断应标记为未知，不能视为检查成功。 |
| 每次模型和工具调用都必须留痕 | 在调用边界记录请求与结果，包括失败和工具不可用的情况。 |
| 每个请求有截止时间；各次运行相互隔离；无解时输出空方案 | 每次运行独立持有单调截止时间和输出目录，并为取消与发布预留时间。 |
| 官方基线保持不变，且绕过智能体、工具和 Skill | 单独调用现有基线入口；只共享推理配置，不共享求解上下文或修复策略。 |
| Vivado 是官方评测工具；参赛智能体拿不到参考测试台 | 自测证据必须与官方功能正确性结论区分开。 |
| 最终执行在指定平台离线完成；开发阶段允许使用 API | 模型端点保持可配置；部署验证作为独立验收任务处理。 |
| EDA 工作使用本地磁盘和给定环境路径 | 在启动配置中解析安装目录与工作目录；禁止硬编码开发者路径，也不得在源码树内运行 Vivado。 |

## 主流程

```mermaid
flowchart TD
    HTTP[HTTP 请求] --> Dispatch[校验、隔离并分发运行模式]
    Dispatch -->|基线| Baseline[未经改动的官方基线]
    Dispatch -->|智能体| Solve[统一解题核心]
    CLI[单题命令行入口] --> Solve
    Solve --> Context[题目、已选知识和有界反馈]
    Context --> Model[模型客户端]
    Model --> Candidate[候选快照]
    Candidate --> Tools[接口检查与 Vivado 验证]
    Tools --> Decision{结果与剩余预算}
    Decision -->|有依据的修复| Context
    Decision -->|停止| Publish[选定候选或空方案]
    Solve --> Evidence[轨迹与逐轮证据]
    Tools --> Evidence
```

宿主程序控制初始工具顺序：先执行成本较低的源码与接口检查，再执行已配置的
Vivado 阶段。`AGENT_SELFTEST=auto` 只在模拟后端可用且候选通过静态门禁后，才
调用模型生成测试台；测试台仍只从原题和接口推导，不接收候选源码。显式
`generate` 模式保留在 RTL 生成前强制生成测试台的语义。新增的 `config` 模式沿用
`auto` 的时机与归档入口。`agent.tools.testbench.form` 从题面和接口生成填空表，只展示
端口数量兼容的既有类型，预填明确的端口角色和字面事实；模型只返回尚缺的行为参数
或接口语义，类型唯一时可以省略类型。未确认的事实保留为必填项，候选不进入填空表。
填空回复恢复为既有组装请求；`agent.tools.testbench.assembly` 用预置组装器生成完整配置；测试台由 T03 校验、T04 参考
求值、T05 生成器确定性地发射并冻结；候选 RTL 不进入配置上下文，配置或工具失败只
记录一次并不再请求配置，也不回退成模型自由书写测试台。运行时判断再次调用模型
是否有价值；工具本身不得启动修复循环。
以后可以评估模型原生工具调用，但无须把工具定义移入平台适配层。

源码关键字检查共用 `agent.tools.rtl.code_tokens` 的等长代码视图，屏蔽注释、
字符串和转义标识符，避免把说明文字当成模块或系统操作。候选完整性和自测结构
检查复用该视图；消息标记单独读取字符串。归档及验证始终使用原始源码，文本
视图不承担预处理、完整解析或功能证明。

启用自测时，应从题目推导预期并记录来源。一个候选—修复序列必须冻结测试台。
如果怀疑测试台有缺陷，应停止该序列，或启动一套单独留痕的验证计划；不得为让
候选通过而静默修改预期。

惰性自测不改变候选所有权：求解器负责在静态通过后发起生成，验证层负责测试台
生成与完整性检查，归档层只允许在静态通过、Vivado 尚未开始且本轮尚无测试台时，
一次性把冻结测试台加入该尝试的验证输入。RTL 候选哈希不变；`inputs.json`、
`candidate-attempt.json` 与运行索引同步记录实际验证输入，Vivado 结果继续按角色和
SHA-256 与其逐项匹配。修复尝试在创建时直接携带同一冻结测试台。

## 模块职责与依赖方向

下表规定各模块的职责归属和允许依赖。文件名表示目标位置；只有在实现对应能力时
才创建文件，不能预先放置空壳。

| 归属模块 | 职责 | 允许的依赖 |
| --- | --- | --- |
| `agent/solver/` | 生成与修复决策、预算管理、候选选择 | 上下文、运行状态、模型接口和验证接口；不得依赖具体客户端或适配器 |
| `agent/context/` | 有界提示词、严格校验和冻结的只读运行时知识快照 | 标准库和显式知识输入；不得依赖开发故障库或在活动求解中写共享经验 |
| `agent/models/` | 模型接口和一个经过净化的 OpenAI 兼容客户端 | 模型层内部类型；不得导入求解器、Vivado 或服务层 |
| `agent/verification/` | 冻结自测，并组织候选验证与完整流程 | 模型接口、核心工具和运行状态；不得包含求解决策 |
| `agent/tools/types.py` | 共享工具观测值（`ToolResult`、`Status`） | 仅标准库；不得依赖具体实现 |
| `agent/tools/rtl.py`、`vivado/` | RTL 文本检查、工具发现、阶段执行、DRC 与结果判定 | 核心执行边界；不得依赖模型、服务或开发审计 |
| `agent/tools/repair/declarations.py` | 根据明确编译诊断提出局部声明修改；纯源码计算，不判定验证通过 | 共享 RTL 文本读取；不依赖模型、文件、验证编排或求解决策 |
| `agent/verification/repair.py` | 核对编译阶段、候选归因与源码哈希后调用声明工具 | 核心修复工具；不拥有轮次、调用预算或候选选择 |
| `agent/tools/testbench/validate.py`、`evaluate.py`、`build.py` | 配置式测试台的结构/语义校验、参考求值和 SV 生成；由 `agent/verification/selftest_config.py` 在 `config` 模式组合调用 | 核心工具与共享工具类型；不得读取 DUT 或依赖验证编排层 |
| `agent/tools/testbench/assembly.py` | 题面事实组装器：生成配置连接、输入向量与输出检查，复用已有组件；不另建求值器 | 共享端口读取、配置常量与工具类型；不读候选或文件、不调用模型或仿真 |
| `agent/tools/testbench/form.py` | 按题目裁剪模型填空表、恢复既有组装请求；省略唯一类型，拒绝覆盖已确认事实 | 既有组装类型、共享题面读取与工具类型；纯计算，不读 DUT、文件或模型 |
| `agent/tools/execution/` | 结果与接口类型、原生子进程清理 | 操作系统与进程原语；不得依赖模型、服务或修复策略 |
| `agent/run/` | 工作区、只追加事件、证据完整性与结果选择 | 文件系统和值类型；不得启动工具或执行开发审计 |
| `adapter/windows/` | WSL 传输、可移植证据包、Windows worker 与 Job Object | 核心工具执行接口和传输类型；不得包含求解策略 |
| `adapter.run_vivado` | 指向单文件接口 `agent.tools.vivado.single_file` 的薄兼容入口 | 不得形成第二套编译器实现 |
| `agent/main.py`、`bootstrap.py`、`config.py` | 命令行与启动组合、具体模型和后端选择 | 必需的运行时组件和选中的适配器 |
| `serve/` | HTTP 校验、就绪状态与 worker 监管 | 公共解题 API 和隔离的基线调用 |
| `scripts/` | 开发验证、回归、故障审计、绘图、电路图导出、批量评估及解题外经验发布 | 只依赖生产公共 API；生产模块不得导入 `scripts` |

配置式测试台作为一项能力交付，内部沿用 tools → verification → solver 的被调用关系；
默认自测仍为 generate，config 复用同一验证与归档流程。现有文件、计划接口和未实现部分见
[测试台工具技术说明](testbench-tool.md)。

`agent.run.context_metrics` 对实际发送给模型的每个提示词片段记录稳定名称、角色、
字符数、UTF-8 字节数和内容哈希，不在度量清单中复制题面、候选或诊断正文。
它另用实际 UTF-8 字节数加每条最终消息固定封装余量生成保守的整次输入 token 估计；
该值只用于调用前预算，不伪装成模型 tokenizer 的精确结果，也不拆分到各片段。
供应方返回的 token 用量仍属于整次模型调用；求解器和冻结自测试台把估计与真实用量
一同写入调用证据，`scripts.batch_eval` 分别聚合，并标记真实输入超过估计的调用。
该模块是 `agent/context/` 唯一允许导入的运行证据工具；其他 `agent/run/` 模块
仍不属于上下文依赖。

`agent.context.prompts` 拥有模型提示词的动态装箱。它同时检查精确字符上限与保守
输入 token 上限；超限时只从确定性排名的 guidance 尾部移除完整条目，并据实际入选
条目重新生成 requirement 标注。原题、显式接口、阶段策略、上一候选、当前 observation
和明确假设是必选内容，不允许截断；全部可选 guidance 移除后仍超限则在模型调用前
失败。完整检索记录仍由求解状态和归档拥有，候选 `basis.guidance_ids` 只记录实际发送
的条目。

同一组装器还定义可复用前缀边界：`system_policy`、`stage_skill`、可选的
`conditional_stage_skill`、`original_specification` 和可选 `explicit_interface` 始终排在候选、诊断和
检索指导之前。`context_manifest` 只记录该实际前缀的分段名、大小和内容
哈希；哈希相同是本地结构复用潜力，不是服务端命中证据。原题中依当前
guidance/observation 生成的 `[R*]` 标注会自然进入前缀哈希；引用集变化时不会
错误将其计为同一前缀。

完整 `ProblemDefinition` 属于求解状态和归档证据，设计/错误经验检索及后续审计继续
读取完整记录。`agent.context.problem` 只投影当前调用无法从题面和接口恢复的差量：
明确假设始终保留；缺少独立显式接口时可补充推断的 top，但只有问题分解的保守解析器
完整接受简单 ANSI 头时才补充端口列表。该解析器保留连续端口继承的方向、范围和
signedness；重复名称、参数化、非 ANSI 或其他不完整语法保持未确认。未确认的简化端口结果不进入模型视图，显式接口则直接以
原文发送。分类和检索特征只供宿主检索及选择生成/修复共享的条件规则包，不作为 JSON
进入模型上下文。常驻 `Model Instructions` 是 `core`，宿主按高置信度肯定特征相关性最多选择
两个专项包；入选正文以独立系统片段进入上下文，包 ID 写入装箱清单。requirement 到原题物理行号的映射只用于在当前 guidance
或 observation 实际引用的原题行前标注 `[R*]`，渲染后不再作为 JSON 重复发送；模型
提示词不得复制 requirement 正文或 `verification_obligations`。

问题分解保留一份只用于“是否可以安全重复端口”的窄 ANSI 投影器，候选接口验收仍由
`agent.tools.rtl` 负责。两者不能直接复用实现，因为既定依赖方向禁止 solver 导入 tools；
回归用分组端口继承、重复端口和不支持语法检查两者的共同子集，防止再次把部分解析标成
`complete`。若以后要消除此处重复，需要先批准一个 solver 与 tools 都可依赖的中立解析
模块，而不是放宽现有边界或增加转发层。

`agent.solver.stages` 复用同一组特征模式完成题目分类和设计经验的当前需求绑定。
经验所需的每个特征都必须有肯定需求支持；仅有分类标签或否定表述不能触发经验。
条件规则包只映射其中证据足够具体的特征：reset 或 valid 等单独信号名不提升为时序或
握手语义，宽泛的 `counter`/`count` 也不提升为 rollover，宽泛的 `memory` 不提升为
可寻址或可配置存储结构。粗粒度标签继续服务经验检索；只有计数更新/范围/回卷或
存储寻址/读写/深度等高置信度专用特征才选择对应包。该门禁属于问题分解，规则包加载器不再
从相关但不等价的词补造任务语义。
适用条件来自冻结的知识快照。解题外的 `scripts.experience_catalog` 负责审查后的
目录发布、全量回归后仓库审查 design/error seeds 的幂等同步和既有前提收紧；这些维护
路径共用原子更新、目录锁、冲突校验和历史快照保存。跨类型种子同步在同一锁内预检两份
清单，并把两个类型目录作为一次可回滚事务提交。`scripts.closeout` 仅在全量软件测试通过且
开发现场审计无问题时调用种子同步。种子清单是源码审查边界，不是运行时输入；生产模块
不导入维护脚本，活动解题也不在检索或提取时修改共享目录。

`agent.main` 是统一的单题完成边界：运行内不可变 `experience/candidates.json` 保存后，
它在本题 deadline 解除后调用 `agent.run.experience_review`，默认把有效候选导入工程根目录
`experience-review/` 下的同一个扁平 `candidates.json`。`run.sh` 与 HTTP worker 都进入该
模块，所以不会因入口不同而漏收。收集器独立复核结构、集合哈希和运行内证据引用，以候选内容哈希去重，
在同内容候选上追加来源，使用目录锁、原子替换和不可变历史快照保护跨批次更新。该文件
只是不可信候选的审查视图，不进入 `agent.context.experience` 的只读知识快照；晋升仍由
独立授权流程完成。默认目录是纳入 Git 的仓库候选审查边界；配置可将其替换为其他持久
目录。`scripts.batch_eval` 只把目标目录传给每个子进程，并在批次收尾通过同一核心接口做
幂等复核；命令脚本依赖生产归档接口，生产求解模块不反向依赖 `scripts/`。
集中写入的状态写回单题 `solve-result.json`；失败标为 `blocked`，但 post-solve 辅助存储
不得擦除已经安全发布的比赛答案。

完整候选 observation 同样属于求解状态和逐尝试归档，错误经验检索继续读取完整记录。
`agent.context.observation` 只向修复模型投影 attempt、失败阶段、责任方、诊断码、
因果消息、源位置、期望/实际值和关联 requirement ID；生产者、阶段耗时、证据引用、
覆盖范围与候选哈希不进入模型上下文。当投影已经携带诊断码或因果消息时，提示词组装器
不得再添加独立的自由文本 feedback。该边界不改变 observation 的归档契约或修复门禁。
ErrorGuidance 只转发诊断明确给出且属于当前 ProblemDefinition 的受影响需求 ID；诊断
确实关联全部需求时保留全部 ID，只有没有有效映射时才改发一句
`Preserve all other requirements.`。题面行标注与结构化映射分离：全量映射仍会传递，
但不会因此给原题每一行添加标签。修复子记录复用同一证据映射，不从 diff 猜测需求归属。

Vivado 控制台日志默认完整保留；配置式自测可显式设置字节预算，工具先扫描完整日志
判定并保留首条错误、检查及原始行号，再截取首尾。两条路径都记录告警总数，并至多
保留 100 条告警摘要；阶段日志内容在工具层复用，不重复读取，私有传递字段不进入
结果归档。`agent.tools.vivado.candidate` 在工具边界
生成有界的结构化诊断。选择顺序先取首个 `ERROR/FATAL` 与错误码，再取该错误前后少量
非 warning 上下文、源码位置及 expected/actual，最后只补充至多两条与同一信号或错误码
相关的 warning。自测试流程只用失败阶段日志生成该摘要，其他阶段日志仍保留用于责任归属
和环境判断。字符上限通过按优先级装入诊断行实现，超长单行保留首尾，不再对
warning/error 混合文本做前缀截断；结构化字段随完整 observation 归档，再由上述模型视图投影。

生成与修复 Skill 是完整的维护文档和运行时身份。模型接收各自主文件中唯一的
`## Model Instructions` 常驻段；生成 Skill 还可定义一个
`## Conditional Model Instructions` 段。该段只允许八个有界专项包：组合、时序、
算术/符号、计数器、拼接映射、memory/parameter、latch、FSM/handshake。宿主按高置信度肯定
题目特征排序并最多选择两个，沿同一候选链复用于后续修复；修复 Skill 不复制这些领域规则。
`agent.context.runtime_skills` 对完整 UTF-8 文件计算 SHA-256，并把该
完整文件身份写入 Skill 调用和模型调用归档；同时严格验证这些模型段与后续
`## Maintainer Reference` 的唯一性、顺序和非空内容。实际投影段由
`context_manifest` 分别计量和散列。宿主执行的其他 Skill 不产生模型指令投影，
维护说明和 `references/` 不进入提示词。

候选生成/修复的阶段 `Model Instructions` 拥有各自的常驻合同；特征专项 RTL 规则由
生成 Skill 的唯一条件段提供，修复诊断专项另由 ErrorGuidance 提供。
`agent.context.prompts` 对生成、修复以及 Skill 开/关始终使用同一基础系统策略，固定
原题/显式接口权威、完整功能与接口、阶段输出格式、诊断/经验的数据边界和禁止伪造
验证结论。Skill 开启时只在其后追加阶段、条件和检索规则，不替换基础策略。
`stage_policy_complete` 仅验证已加载阶段策略非空，不参与基础策略选择。

初次生成仍要求完整 RTL。修复由 Runtime 沿用既有轮次预算，先通过验证接口尝试
声明工具；工具只处理明确的 VRFC 10-1280/10-9336，其他情况继续模型修复。
工具成功只表示有修改提案，子候选必须重新静态检查与验证；没有模型调用时，
归档如实记录 `not-invoked`。路由表的 repair 执行类型仍表示默认模型路径，实际
阶段事件在声明工具命中时记录 `execution=host`，不新增状态机阶段。
小文件（≤8000 UTF-8 字节）及格式错误后的模型重试优先返回完整 RTL，其他局部
修复可优先返回具有固定文件头的单文件 unified diff；
`agent.solver.candidates` 只在内存中把它应用到与 observation 绑定的已归档父候选，严格
校验 hunk 范围、计数和上下文，并拒绝改路径、重叠、越界、空修改或不完整重建。
模型也可回退为完整 RTL。只有完整重建且通过文本完整性检查的源码才进入
`RunArtifacts`、静态门禁和 Vivado，补丁本身不会成为工具输入。模型响应格式错误时，
求解器把独立的格式反馈加入下一轮；它不替代也不重复候选 observation。归档记录响应
格式、hunk 数、响应字符数和重建候选字符数，用于评估补丁收益；该机制减少的是修复
输出量，不会省略输入中的完整父候选或放宽重新验证。
模型修复按失败阶段限制调用时间并保留复验预算；具体范围、接口、当前限制与验证
命令见 [RTL 修复工具说明](rtl-repair-tool.md)。

求解器和核心工具不得导入 `adapter` 的具体实现。启动层可以注入 Windows 桥接；
该桥接实现核心层拥有的接口。即使省略可选桥接，`agent/tools/` 下仍须保留比赛
环境的原生执行能力。平台适配器负责路径转换、文件传输和执行控制，不负责判断
RTL 是否满足需求。

当前组合链为 `agent.main` → `agent.bootstrap` → `agent.solver.runtime`。
配置请求与 RTL 请求使用相同端点、模型和鉴权；bootstrap 为配置请求注入独立的客户端
值，并沿供应方已配置的 `chat_template_kwargs` 或顶层格式显式设置
`enable_thinking=false`；普通生成是否启用 thinking 由启动环境显式决定，不改变
官方 baseline 的标准字段载荷。模型层从通用 `LLM_API_KEY` 回退读取
`DASHSCOPE_API_KEY` 或 `AMD_API_KEY`，但端点和模型名始终要求独立配置，凭据不会决定
路由目标。Runtime 将这次可选调用限制为 20 秒、至多 1024 输出 token，并留出 60 秒
验证预算；时间不足则记下跳过原因，继续原有候选验证。供应方是否遵守禁思考参数
须看实测，宿主不能把请求参数当作推理内部状态的证明。
`agent.config` 在启动时解析 `AGENT_SKILLS=off|on`（默认 `on`），由 `bootstrap`
注入 `Runtime.skills_enabled`。两种模式共用求解、验证和归档实现。关闭时路由直接
从题目解析进入生成、从可修复失败进入修复，并在发布后结束；不读取 Skill 或知识
目录，也不附加 Skill 正文、拆题指导或检索经验。核心解析、工具观测、候选身份、
预算和发布检查仍由同一宿主代码执行。运行状态和结果记录模式，关闭知识状态为
`disabled`，不会伪造 Skill 调用。开关不改变 Skill 文件或官方基线。
`agent/solver/routing.py` 集中定义阶段与 Skill 的对应、结果字段和下一阶段，
`Runtime.solve()` 读取该表，执行现有阶段函数、模型和工具调用。修复门禁由
路由模块的 `can_repair()` 统一判断，候选身份、时间预算和归档仍由运行时负责。
路由模块只依赖标准库；Skill 加载器继续只读 `skill/`，不依赖开发文档。

公开接口的确定性检查归 `agent/tools/rtl.py`：简单显式 ANSI 声明核对名称、方向、
数字范围端点和 signed 属性；题面列表只比对实际抽取的名称、方向、位宽。
复杂声明仍返回 unknown，已知差异才进入候选修复。检查器不要求端口声明顺序，
也不把 `wire/reg/logic` 存储形式当作公开类型差异。静态层和 DUT-only Vivado 的
外部依赖扫描共用代码词法视图，避免对注释和字符串重复误判。
求解器导入 `agent.models.base`、`agent.context`、`agent.verification` 和
`agent.run`；`bootstrap` 注入具体模型客户端，以及原生或 Windows 验证函数。
验证层调用 `agent.tools.rtl` 和 `agent.tools.vivado`，核心工具再调用
`agent.tools.execution.native`。`adapter.windows.worker` 是独立 Windows
进程，在校验传输清单后调用同一组核心 Vivado 函数。它只是平台加载的例外，
不是第二套 Vivado 判定实现。`serve` 启动隔离的 `agent.main` 或基线 worker，
不得复制解题循环。

`agent.tools.types` 独占不可变观测值 `ToolResult` 和 `Status` 的定义。
`agent.verification.base` 只在求解器允许访问的验证接口上暴露同一值类型，
既不重复定义契约，也不暴露具体工具实现。因此，原生工具、验证层和 Windows
传输结果共享同一类型及其序列化字段。

包初始化文件遵循所属包的依赖规则。允许重导出小型公共接口；导入包根目录并不
意味着求解器或工具可以访问适配器、具体客户端或开发代码。

模型 HTTP 集成属于智能体的模型层：即使把 API 地址换成本地推理服务，模型交互
也不会因此变成可随意丢弃的工具代码。服务商相关解析应保留在模型层，不能向
求解器添加服务商分支。只有两个调用方确实需要相同语义时才共享抽象；避免引入
通用插件框架或包罗万象的 `utils` 包。
兼容客户端可选解析 `prompt_tokens_details` 或 `input_tokens_details` 中的
cached/cache-write token，但不在求解器推断命中，也不默认注入某家服务的缓存键、
保留期或预热请求。真实用量缺失时必须保持未知。

当前每轮调用都从已归档状态重新组装有界上下文，模型客户端仍使用
`/chat/completions`。上下文压缩在本地投影、诊断选择和动态装箱边界完成；本阶段不
引入持续会话状态或服务端 compaction，也不为其迁移传输层。

## 边界契约

使用明确的值对象和小型调用接口，不要仅为实现这些边界引入框架。以下内容是
内部语义，不是官方 HTTP 响应中的附加字段。

| 边界 | 输入 | 输出与归属 |
| --- | --- | --- |
| 求解 | 题目、可选接口、限制、注入的模型与验证器、运行存储 | 候选或空方案、停止原因、验证范围和轨迹 |
| 模型 | 消息、剩余超时、生成配置 | 文本、完成原因和已报告用量；明确的请求或响应失败 |
| 验证 | 候选快照、目标、可选冻结测试台和阶段预算 | 阶段结果、失败类型、有界诊断和证据引用 |
| 执行 | 参数向量、受控环境、工作目录和截止时间 | 退出状态、超时或取消状态、标准输出/错误引用和清理结果 |
| 归档 | 候选与测试台快照、源码哈希和验证结果 | 不可变的尝试证据，以及明确的发布或选择记录 |

验证结果（`passed`、`failed`、`unavailable`、`unknown`）必须与失败原因
（候选、测试台、环境、取消、内部缺陷）分开表示，并在反馈与报告中始终保留该
区别。重试由运行时负责；建议重试不等于可以超过剩余预算。未知用量、缺失日志
或未执行检查，均不得被解释为零用量或阶段通过。

库缺陷应以类型化失败或异常保持可见，直到入口边界完成记录和转换。候选被拒绝
属于普通解题数据。对于未解出的题目，传输层可以返回合法空方案，同时在轨迹中
保留停止原因；不能把损坏的服务伪装成就绪。即使 `retryable` 为假，`failed`
判定仍必须淘汰该候选。是否允许重试只控制下一轮尝试，不决定候选能否发布。

## 状态与资源生命周期

- 配置在启动时解析并传入单次运行。修复循环期间，求解器不得读取可能变化的
  全局环境变量。
- 每个请求获得内部运行标识；外部任务 ID 和随机标记只作为元数据，不能未经
  校验直接成为路径组成部分。重复采样和重复请求必须彼此隔离。
- 命令行入口在启动准备前创建单调截止时间，并传给 `Runtime.solve()`。启动、
  求解和发布使用同一预算；直接调用求解器时可省略该参数，由求解器创建截止时间。
- 单次运行拥有自己的截止时间、快照、轨迹和最终输出。每个候选尝试在本地磁盘
  使用独立 EDA 目录。清理临时目录前必须保留足够证据，绝不能删除失败日志的
  唯一副本。
- 外层 worker 监管器负责强制取消。执行后端必须参与该生命周期，并报告后代
  进程是否确实停止。正常完成、超时和服务关闭都要留下清理证据。
- 解题期间运行时知识只读。候选失败保留在本次运行中。当前
  `skill/rtl-solving-workflow/` 在安全发布后写入运行内经验提取处置，证据不足时
  记录 `empty`；经验晋升仍是独立整理操作。进行中的解题不得修改其知识快照、
  共享 Skill 或全局开发故障队列。统一单题入口只能在本题求解和归档完成后，把已经归档的
  candidate 汇总到工程根目录的专用 `experience-review/` 审查区或显式覆盖目录；该汇总
  不是运行时知识写入，默认目录的候选与审查历史需要提交到 Git。题集编排器只做二次复核。
- “已选择答案”和“已验证答案”是不同状态。必须保留当前严格的归档选择检查；
  如需发布未经验证的候选，应增加明确的未验证发布路径，而不是放宽检查以接受
  任意非空候选。

## 目标目录与测试

下方只展示当前已有实现；尚未完成的部署与打包工作不能标成已实现代码。

```text
agent/
  main.py, bootstrap.py, config.py       # 组合入口与单题命令行
  solver/, context/, models/             # 有界求解、知识快照/提示词与模型客户端
  verification/                          # 自测与验证组织
  tools/
    rtl.py                               # RTL 源码检查
    execution/base.py, native.py         # 原生进程执行与清理
    vivado/flow.py, candidate.py,
      single_file.py                     # 完整流程、仅 DUT 和旧版单文件编译
  run/artifacts.py, events.py,
    workspace.py                         # 归档、轨迹与受根目录约束的文件
  run/experience_review.py              # 所有 Agent 入口共用的 post-solve 候选集中写入
adapter/windows/                         # 可移除的 Windows 桥接与 worker
serve/                                   # HTTP 与请求监管
skill/rtl-solving-workflow/              # 已加载的运行时工作流协调规范
skill/rtl-run-initialization/            # 已接入的运行状态初始化阶段
skill/rtl-problem-decomposition/         # 已接入的题目定义阶段
skill/rtl-design-memory-retrieval/       # 已接入的 promoted-only 设计检索
skill/rtl-candidate-generation/          # 已接入的完整候选生成阶段
skill/rtl-static-check/                  # 已接入的 Vivado 前静态门禁
skill/rtl-vivado-verification/           # 已接入的证据保留验证阶段
skill/rtl-error-memory-retrieval/        # 已接入的 promoted-only 错误检索
skill/rtl-candidate-repair/              # 已接入的声明工具与完整源码/严格补丁修复
skill/rtl-candidate-selection/           # 已接入的证据选择与发布
skill/rtl-experience-extraction/         # 已接入的运行内提取处置
skill/rtl-experience-promotion/          # 仅解题外授权流程，不自动加载
skill/rtl-design-memory-retrieval/experiences/ # 只读设计经验源
skill/rtl-error-memory-retrieval/experiences/  # 只读错误经验源
.agents/skills/                          # 仓库开发流程
tests/
  unit/, contract/, integration/
  fixtures/                              # Windows Job Object 探针
examples/                                # 可运行的 RTL、测试台和约束示例
scripts/                                 # 已实现的开发命令与检查
docs/                                    # 架构、指南和历史证据
experience-review/                       # 纳入 Git 的统一候选审查库
```

`Dockerfile`、`run.sh`、`run_baseline.sh` 和官方基线继续保留在仓库根目录。
在面向交付的改动把模型与报告映射到官方打包要求前，保持其现有位置。建立上述
边界不需要改成 `src/` 布局，也不需要更换测试框架。

软件测试归入 `tests/`；RTL 测试台是验证输入，不是 Python 测试模块。公开示例
归入 `examples/`，私有评测数据集放在生产包之外。实时 API、真实 Vivado、GUI
和平台要求必须与单元、契约、集成测试范围分别说明。修改测试发现逻辑时，必须
清点每个既有测试，包括尚未合并的本地新增项；每个被移除或拆分的测试都要说明
替代覆盖。

## 扩展现有系统

| 变更类型 | 实现与接线位置 | 验证要求 |
| --- | --- | --- |
| 模型实现 | 在 `agent/models/` 下实现 `agent.models.base.Model`，并由 `bootstrap.build_runtime` 选择。服务商解析不得进入求解策略。 | 模型传输与响应测试；运行时测试注入模型 |
| RTL 或 FPGA 工具能力 | 在 `agent/tools/` 下基于共享观测与执行契约实现。在 `agent/verification/` 下组织候选或冻结自测的使用方式；求解器只消费验证接口。 | 工具契约测试，以及受影响的验证与运行时行为 |
| 环境后端 | 在 `adapter/` 中实现传输与执行，由 `bootstrap.verification_backend` 选择并注入；调用已有核心检查与判定逻辑。 | 后端契约、取消与证据测试，以及省略适配器时的原生启动 |
| 解题策略 | 在 `agent/solver/` 中使用注入的模型/验证器接口和运行私有状态进行修改。 | 提示词、重试、截止时间、选择与发布行为 |
| HTTP 行为 | 修改 `serve/`；继续使用同一公共命令行 worker 和隔离的基线路由。 | 请求解析、鉴权、隔离与 worker 监管 |
| 开发与评估命令 | 在 `scripts/` 下基于归档或生产公共 API 添加；夹具归入 `tests/fixtures/`。单题入口已负责 post-solve 候选集中写入；题集评估只传递配置并在批次结束后调用相同接口幂等复核。全量 closeout 可在测试与事故审计通过后同步仓库审查的 design/error seeds。 | 命令行为、失败时不破坏当前目录、幂等/冲突行为、并发锁、回滚和候选审查记录一致性 |

使用 `python3 -B -m scripts.check_boundaries` 校验导入边界，使用
`python3 -B -m scripts.check_docs_links` 校验文档链接。按受影响范围使用维护中的
测试运行器和编码 Skill。实时依赖必须显式提供，其证据保存在源码树之外。Skill
路由按[技能归属](skills.md)单独维护。

## 决策与备选方案

- 保留现有根包：这样可以维持官方入口路径，并把迁移限制在有意义的职责调整，
  避免额外引入打包工作。
- 核心工具归智能体所有，平台执行能力通过注入获得。若全部放入 `adapter/`，移除
  开发后端会连同比赛逻辑一起删除；若把所有平台分支放进运行时，则替换后端会
  侵入核心逻辑。
- 初期由宿主控制验证。这与现有有界循环匹配，也能在不假设模型可靠选择工具的
  前提下比较不同模型。
- 编码 Skill 与运行时知识隔离。把开发流程库加载给模型，会暴露 Git 与维护指令，
  还会浪费上下文。
- 将测试移入按行为归属的 `tests/` 包，并比较收集到的测试 ID。模型、服务和
  Windows 测试分别覆盖其对应实现。

架构评审应跨越上述职责边界，分别追踪一次成功请求和一次超时请求，并确认替换
模型端点或 Windows 桥接不会改变解题策略。迁移验收另行规定，避免用设计文档
代替可工作的代码或实测工具结果。
