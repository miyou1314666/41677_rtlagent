# 个人素材记录说明

记录人：lg。本文件用于积累本人开发过程中的报告素材，请在完成阶段工作、实验或问题排查后及时记录，避免最后遗漏过程和依据。

- 按下面的 REPORT 章节填写自己实际参与的内容，暂时没有材料的部分留空；不必现在完成整份报告。
- 可以先用要点记录，不必写成正式报告语言。优先留下设计取舍、技能提炼、验证过程和无效尝试等事后不容易补全的材料。
- 区分已验证的结果、初步判断和待验证的想法；没有依据的内容不要填写。
- 涉及实验、技能验证或失败案例时，尽量附上日期、代码版本、实验配置和原始证据位置。原始日志、波形等运行产物保存在工作树外，本文件只保留必要摘要和证据位置。
- 本素材文件纳入 Git 管理，不要加入 `.gitignore`；请随阶段工作一起提交并推送，方便备份和后续汇总。
- 每个人主要维护自己的文件，项目后期共同核对，再统一汇总到根目录的 [REPORT.md](../../REPORT.md)。最终方案和结论在汇总时确认。

下方完整保留 REPORT 模板的章节、编号和表格。模板中的提交要求用于最终报告，本文件作为个人过程素材保存。

---

# FPGA 创新设计大赛 AMD RTL/HLS 本地智能体设计赛道 - 设计报告

> **填写说明**
>
> 把本文件复制到方案包根目录，命名为 `REPORT.md`，逐节填写。方括号 `[...]` 是填写位，
> 斜体是写作提示，两者在提交前都应删去。
>
> 篇幅不超过40页，各节均须具备实质内容。评定依据在于能否据此理解并复现所提交的方案，
> 不是字数。
>
> **本报告不要填写队伍名称、成员、院校等标识信息。** 评审以方案包本身为准，队伍身份由
> 赛事方的提交系统关联。
>
> **第 8 节「失败分析」是工程质量项 20 分的评定重点。** 写不出失败分析，通常说明还没有
> 认真看过自己方案的失败样本。

---

## 1. 方案概述

### 1.1 设计目标

*本方案想在哪一项上取得优势？四项权重为能力 30 / 增益 40 / 代价 10 / 工程质量 20，
取舍不同，方案形态就不同。*

- 能力目标：[描述预期达到的题集得分]
- 增益目标：[描述相对同模型裸跑基线的预期提升倍数]
- 代价目标：[描述单题墙钟的预算]

## 2. 总体架构

*一张图加一段文字。图里要能看出：题面从哪里进来、经过哪些环节、代码从哪里出去、
工具反馈在哪一步回流。*

```text
HTTP / CLI
    │
    ├─ baseline ──> 官方 baseline.py（一次模型调用，不加载 Agent/工具/Skill）
    │
    └─ agent ──> 初始化 ─> 题目拆解 ─> 设计经验检索 ─> 候选生成
                                              │
                                              v
                     发布/空结果 <─ 候选选择 <─ 静态门禁 <─> Vivado 验证
                                              ^              │
                                              └─ 修复 <─ 错误经验检索
                                                     │
                     安全发布后 ─> 运行内经验提取 ───┘
```

#### 2026-10-03 全仓扫描：当前比赛智能体架构

- **状态：已接入，效果待真实题集验证。** 扫描基线为 Git `9715b0d22729c704ad2ee621a335b8f588a70a3f`；扫描时未提交改动只涉及 coding-agent Skill 和协作文档，比赛运行时代码以该提交为依据。
- `agent.main` 是单题入口，读取 `prompt.txt` 和可选 `interface.txt`，在输出目录创建独立运行归档，然后调用 `bootstrap.build_runtime()`。`bootstrap` 只在组合边界选择 OpenAI 兼容模型、原生 Vivado 或 WSL→Windows 后端；求解器不依赖具体客户端或适配器。
- `agent.solver.routing.ROUTES` 集中声明阶段、运行方式、结果字段与跳转；`Runtime.solve()` 负责截止时间、尝试次数、候选身份、阶段执行和发布。只有候选生成与修复把当前运行时 Skill 正文加入模型提示词，其余阶段由宿主确定性执行并记录 Skill 身份。
- 2026-10-04 同步后的公共运行时增加独立 `AGENT_SKILLS=on/off` 开关，并在启动时冻结选择：关闭时不读取 Skill 文件、经验目录，也不执行设计/错误经验检索和经验提取，但继续使用相同的生成、静态/Vivado 检查、工具反馈修复和发布门禁。该开关可用于同一 Agent 内的 Skill 消融对照，不等同于官方 baseline。2026-10-17 主干已移除比赛运行时 selftest，旧消融记录中的“自测关闭”仅是当时冻结合同。
- `agent.run.RunArtifacts` 保存候选、父子关系、源码哈希、静态/Vivado 观测、最终选择与经验提取处置；选择前重新校验候选和验证证据，避免篡改或跨轮次错配。
- `serve/` 负责鉴权、请求校验、单并发准入、nonce 防重放、独立工作区与进程组监管。Agent 和官方基线共用冻结的模型配置，但基线绕过 Agent、工具与 Skill。
- 原生 Vivado 能力归 `agent/tools/`；`adapter/windows/` 只负责 WSL/Windows 传输、证据包校验和 Windows Job Object 生命周期，不复制求解策略或 Vivado 判定逻辑。

### 2.1 设计依据

- 默认采用“宿主控制阶段、模型只负责生成/修复”的方案，原因是阶段顺序、候选身份、截止时间和发布条件需要确定性约束；模型原生工具调用尚未证明更可靠。
- 默认只发布完成匹配验证计划的候选。只有显式设置 `AGENT_ALLOW_UNVERIFIED=1`，才允许静态门禁通过且验证未失败的候选以 `unverified` 发布；验证失败的候选不能借该开关发布。
- 解题期间知识只读：初始化时一次冻结设计/错误经验目录及组合哈希，提取结果只写入本次运行；经验晋升在活动求解外完成，避免当前任务修改自身判断依据。
- 当前只保留 `AGENT_SKILLS` 作为运行时知识开关，并在组合边界冻结。比赛求解路径不再生成、配置或执行自测台；静态检查和 DUT-only Vivado 只证明记录范围内的编译、展开与综合，不证明功能正确。
- 官方参考测试台不可见，因此仓库严格区分“DUT 编译/综合通过”、独立开发判题结果和“官方 L2/L3”。`official_level` 在没有哈希绑定的官方证据时保持 `null`，不从本地工具结果推断官方得分。
- 个人相关实现证据见下表。其他仓库能力按项目公共事实描述，不主张由本人独立完成。

| 提交 | 本人贡献素材 | 当前状态或位置 |
| --- | --- | --- |
| `b07231c` | 建立确定性 Vivado 验证流程、错误处理与自校验示例 | 核心能力后续迁入 `agent/tools/vivado/` 和 `agent/tools/execution/` |
| `13803fe` | 增加候选/验证归档及验证文件清单，为候选选择保留可核查证据 | 当前比赛归档能力位于 `agent/run/`；开发可视化不作为运行时能力写入 |
| `d85d5de` | 强化归档来源、文件哈希和跨轮次一致性检查 | 当前候选选择会拒绝被改写或来源错配的验证证据 |
| `b257086` | 完善协调器和 11 个阶段 Skill，定义运行时经验信任策略 | 当前位于 `skill/` 和 `docs/runtime-experience-policy.md` |
| `409f4c0` | 接入阶段路由、Skill 加载、结构化交接、证据归档和经验提取 | 当前由 `routing.py`、`runtime.py`、`stages.py` 和 `runtime_skills.py` 执行 |

---

## 3. 模型与推理栈

### 3.1 最终选用的模型

当前打包方案已选定并在 `model/MODEL.md`、`manifest.json` 中冻结如下配置；权重身份和现有云实例参数已经只读核对，但目标容器、Fodex 全链路与完整题集峰值仍待验收，因此不能把“已声明”写成“比赛部署已完成”。

| 项                | 内容                         |
| ----------------- | ---------------------------- |
| 模型              | `Qwen3.8-27B-Q4_K_M` |
| 来源与版本        | `Qwen/Qwen3.8-27B`；GGUF revision `7120fc91645ec34a0a308f43bf270f78774545e0`，权重 SHA-256 `880a52af...1cc673` |
| 量化方式          | GGUF `Q4_K_M` |
| 实测显存占用      | 22.479245312 GB 快照；不是题集峰值 |
| `max_model_len` | 每槽 32768 token |
| 单次输出上限      | 动态模式按剩余上下文与时间分配，包含思考和正文；旧20480字段不作为动态上限 |
| RoPE 外推         | 无 |

*本表须与 `model/MODEL.md` 一致。*

### 3.2 评估过并放弃的候选

| 候选模型 | 放弃原因   |
| -------- | ---------- |
| [模型]   | [具体原因] |
| [模型]   | [具体原因] |

*这一栏是本节的价值所在。「试了 A，因为显存/上下文/Verilog 生成质量的具体问题而换成 B」
较之仅说明最终选择，信息量更高。*

### 3.3 是否微调

*未微调则写「否」。微调则须写明：基座模型、微调方式、训练数据来源与规模、微调权重的
开源地址。数据来源须可核查。*

[填写]

### 3.4 推理栈

当前已实现、仍待目标平台端到端验收的部分：

- `agent.models.base.Model` 定义模型边界，`ChatClient` 调用 OpenAI 兼容 `/chat/completions`；端点、模型名和凭据由环境变量注入。
- 请求固定 `temperature=0.0`、`top_p=1.0`，默认单次输出上限 8192 token；客户端不做隐式重试，也不把凭据随重定向发送到其他端点。
- 普通生成可在启动时冻结 `LLM_ENABLE_THINKING`；兼容客户端按配置把开关放入 `chat_template_kwargs` 或顶层 `enable_thinking`，并仅在明确启用思考时接受正整数 `LLM_THINKING_BUDGET`。服务返回的 `reasoning_tokens` 作为可选用量证据归档，缺失或格式错误保持未知，不据此丢弃已返回的 RTL。
- 模型响应限制为 2 MiB，网络/协议错误转换为可安全写入轨迹的 `ModelError`，不保留响应正文或凭据。
- 服务健康检查要求本机无鉴权模型端点实际响应，并同时取得 30 秒内、与模型名匹配的外部 GPU 显存测量；仅配置环境变量不算 ready。
- `serve/llamacpp.py` 与 `serve/start.sh` 从 manifest 读取权重、上下文、并发与思考设置，串行启动/复用 llama.cpp；HTTP 服务使用异步投题和任务查询，nonce 映射到唯一任务。

#### 2026-10-11 开发评测供应方迁移到硅基流动

- **状态：OpenAI-compatible 接线和凭据安全边界已更新，最终离线部署仍待确定。** 开发侧真实模型测试默认改用硅基流动的 `Qwen/Qwen3-14B`、非流式和非思考模式；比赛运行时的 `ChatClient` 仍只依赖通用 OpenAI-compatible 接口，端点与模型名继续显式配置，供应方没有进入求解器、阶段路由或 Skill 知识。
- 模型客户端的专用凭据回退由 `DASHSCOPE_API_KEY` 改为 `SILICONFLOW_API_KEY`，事件归档与 HTTP 返回过滤同时遮蔽新凭据和可能残留的旧 DashScope 凭据。安全配置脚本只在当前 PowerShell 进程读取 Key，并在消融脚本退出时清除相关环境变量；该迁移只说明当前开发评测入口，不等于第 3.1 节的最终模型、推理后端或比赛部署已经确定。
- 2026-10-11 在 Windows Python 3.11.9 上，模型传输、事件脱敏和服务返回的聚焦回归为 74 项通过、5 项平台条件跳过；使用 `requirements.txt` 锁定的 `jsonschema 4.26.0` 临时依赖目录执行完整软件回归，1013 项通过、27 项条件跳过。139 个模块边界/循环检查、30 份指南链接和 11 项 coding-agent Skill 同步检查均无错；本轮软件验证未调用付费模型或真实 Vivado。

| 项           | 内容                 |
| ------------ | -------------------- |
| 推理后端     | llama.cpp ROCm |
| 版本         | `0.4.0-dev f114f91` |
| 关键启动参数 | 单卡、flash attention、f16 KV、每槽 32768、reasoning budget 8196、MTP 关闭 |
| 并发策略     | 单模型槽；服务端投题排队串行执行 |

*说明为什么选这个后端。若在 ROCm 上遇到过与 CUDA 不一致的行为（算子不支持、量化内核
不可用、FP8 被静默反量化等）请填写于此，此类信息对其他队伍与赛事方均有参考价值。*

---

## 4. 智能体设计

### 4.1 控制流

*一次解题的完整流程。哪一步调模型、哪一步调工具、循环的退出条件是什么。*

当前显式状态机为：初始化 → 题目拆解 → 设计经验检索 → 候选生成 → Slang/静态门禁 → DUT-only Vivado 验证；候选自有、可行动且可重试的失败进入错误经验检索和候选修复，修复后的完整新候选重新经过全部门禁。通过、预算耗尽、候选重复、不可行动失败、环境/许可证问题或模型异常都转入确定性候选选择。发布完成后可以生成运行内经验候选，但经验晋升不会在解题期间执行。

初次生成和当前模型修复都要求完整 RTL，patch 响应不再接受；第 4.3 节 P6 是历史设计，不代表当前响应合同。完整源码以 SHA-256 作为候选身份，修复记录父候选、失败观测、响应格式和源码差异；错误指导必须与同一父候选及观测引用匹配，否则运行时拒绝继续。

关闭 Skill 时，状态机跳过设计/错误经验检索与发布后提取，模型提示词也不包含阶段 Skill、结构化题目定义或历史指导；题目拆解、候选身份、工具反馈修复、轮次/deadline 和发布策略仍由同一宿主流程执行。归档记录 `skills_enabled=false`、空的 Skill/经验调用清单及禁用状态，避免把“未调用”误报成空命中。

### 4.2 重试与回退策略

*失败之后做什么。是重新生成、局部修补，还是换一条思路？重试上限是多少，依据是什么？
墙钟预算怎么分配到各次重试？*

- 默认 `AGENT_MAX_ROUNDS=3`，即一次初始生成和最多两次修复；代码允许配置 1～4 次总候选尝试。
- 只有 `owner=candidate`、`actionable=true`、`retryable=true`，且剩余轮次和工作时间均为正时才能修复。环境、许可证、取消和内部错误不允许通过改 RTL 重试。
- 模型返回不完整、无完整 module、重复候选或上下文超限时停止或在剩余额度内重新生成；不会把残缺代码归档成可选候选。
- 单调硬截止时间在入口启动准备前建立，工作截止时间预留默认 5 秒用于选择、原子发布和清理。后续模型/工具调用的 timeout 不能超过剩余预算。
- 默认无合格候选时发布空 `solution.v`。若答案已安全发布，后续经验提取异常不会擦除已发布答案；入口会核对选择记录和输出哈希后保留结果。

#### 2026-10-21 当前运行边界：有界告警复核与本地计数

- **状态：主干实现与测试接线已核对，独立收益未建立。** `agent/context/observation.py` 与 `agent/solver/runtime.py` 对源码绑定的 Slang 告警保留一次有界复核：仅在验证计划已通过、仍有轮次与复验时间时，处理 `ConstantConversion`、`VectorLiteralOverflow`、`BitwiseOpParentheses`、`CaseDup`、`UnassignedVariable`、`UndrivenPort`；原通过候选保留，不把 warning 自动升级为功能错误。这是普通候选错误修复条件以外的显式路由，复核仍占原轮次和期限，两臂共用。
- `agent/models/token_count.py` 从 manifest 装配随源码交付的 tokenizer 和 chat template，记录文件/模板身份，供上下文装箱与输出额度共用；声明文件缺失时失败，不在求解中联网补取。没有配置 tokenizer 的旧 manifest 才标记使用字节兜底。原生流式客户端以同一单调截止点约束响应头和正文，心跳/思考块不续期；这些是预算执行机制，不证明实际推理更快。
- 证据为上述实现、`agent/models/chat.py`、`agent/solver/routing.py`、`tests/unit/test_token_count.py`、`tests/unit/test_warning_review.py`、`tests/integration/test_runtime_safety.py`。2026-10-21 对照实验前执行的相关定向命令共 24 项通过，使用模拟依赖；不是本次文档补记中新启动的模型或工具验证。

#### 2026-10-09 主干拉取补漏：确定性声明修复与复验预算

- **状态：项目公共能力已接入，局部真实编译复放已有历史证据，端到端题集收益待验证。** `agent/tools/repair/declarations.py` 以纯计算方式处理两类绑定到候选的 Vivado 编译诊断：VRFC 10-1280 的过程赋值输出 net，以及 VRFC 10-9336 的 ANSI 输出体内重复声明。它只接受简单 ANSI 输出和明确诊断，保留公开接口、逻辑、其他模块与注释；共享声明、冲突类型、宏、task/function/generate 或混合驱动均安全回退到原有模型修复。
- `agent/verification/repair.py` 先核对失败阶段、候选归因、可行动/可重试状态与源码哈希；工具命中后建立普通子候选，归档 `method=declaration_tool` 和编辑证据，明确记录模型未调用，并重新执行静态门禁与同一冻结验证计划。工具提案本身不构成通过证据，也不额外放宽发布资格。
- 模型回退对不超过 8000 UTF-8 字节的父源码或格式纠错优先请求完整 RTL；静态/编译修复调用上限为 45 秒，其他失败为 90 秒，同时保留 30 秒复验预算，预算不足时不发起调用。主干提交 `da2bfe0` 记录 22 项聚焦测试通过、122 个模块边界检查与 30 份文档链接检查无错，并在源码树外以 3 例真实 `xvlog` 编译失败候选复放得到修复后 rc=0；该复放没有重跑完整题集，不能换算为官方等级或整体通过率提升。这些为项目事实，不声称由当前记录人独立完成。

#### 2026-10-11 主干拉取补漏：模型预算与中断证据索引

- **状态：项目公共能力已接入并有离线合同测试，真实限时题集收益待验证。** `AGENT_VERIFICATION_RESERVE_S` 允许在总工作预算内为 DUT 验证预留时间；余额不足时以 `verification_budget_reserved` 停止而不再启动模型。当前 manifest 默认预留 90 秒，并另设 90 秒单次验证上限；最优额度仍需按最终模型和工具耗时实测。
- 模型开始/结果事件保留调用上限与单调时钟实测 `elapsed_s`，成功响应的 `reasoning_tokens` 在供应方提供且字段合法时进入轨迹和 `calls/*.json`；缺失或非法值保持未知，不能由此推断服务端真实思考时长。验证事件另存实际耗时，便于区分模型等待与工具执行，但这些计时字段不改变判分。
- 正常收尾生成 `final/solve-history.json`，按调用轮次关联响应、候选哈希、父子关系、静态/Vivado observation 和原始日志；异常或取消则尽力生成独立的 `final/interrupted-history.json`，保留已开始但未返回的调用、最后持久化阶段和至多八个不含源码/局部变量的栈位置。后发布故障不能覆盖已完成历史或已安全发布 RTL；强制终止及二次归档失败仍是明确边界。证据位置为 `agent/solver/runtime.py`、`agent/run/artifacts.py`、`agent/main.py`、`tests/unit/test_generation_budget.py` 和 `tests/unit/test_runtime.py`；这些测试使用模拟模型/工具，未调用付费模型或真实 Vivado。

#### 2026-10-19 主干同步：编译器诊断、选择发布与部署边界

- **状态：代码与架构文档已合并，软件回归结果见本次 Git 交接；真实容器、模型和 Vivado 未在本次同步中启动。** Slang 通过 `agent/tools/slang.py`、`slang_worker.py` 与 `rtl_structure.py` 进入候选静态阶段，保留源码绑定的位置和结构证据；它补充而不是替代已有保守语义门禁。
- 候选排序集中在 `agent/solver/selection.py`，答案完成性检查集中在 `agent/run/publication.py`。正常耗尽、模型失败和受控 deadline 复用同一选择入口；取消恢复只复用已归档候选及证据，不再调用模型、工具或 Skill。严格模式仍要求冻结验证计划通过，显式保底也不会把失败伪装为已验证。
- `manifest.json` 统一声明 Qwen3.8-27B Q4_K_M、llama.cpp、模型上下文、思考和阶段预算；`serve/llamacpp.py`、`serve/start.sh`、Dockerfile 与异步 HTTP 队列处于部署边界。比赛运行时 selftest 及 `agent/tools/testbench/` 已删除，开发者仍可通过独立验证入口显式提供测试台。
- 绑定修复现按声明工具、负数字面量工具的顺序尝试；后者要求候选源码哈希绑定的 Slang 失败（兼容旧静态诊断码），并由纯工具再次确认精确非法词法。工具命中仅产生普通子候选，并重新执行 Slang、静态门禁和 DUT-only Vivado。未命中再进入模型修复，不新增求解入口，也不把工具提案当成通过证据。
- 2026-10-19 在 Windows Python 3.11 上执行 `python -B -m scripts.closeout run --no-runtime-experience-sync`，共运行 1154 项：10 个失败、1 个错误、95 个条件跳过。新接入的修复链、状态型门禁、Windows HTTP 夹具和候选选择回归均通过；剩余结果与主干既有记录一致：输出格式旧归档合同仍排斥当前 `FormatExample`，mod10 Skill 投影为 9624 字符而超过 8000 门禁，诊断绑定用例缺少 `location`。本轮另有 167 个模块边界/循环检查、35 篇指南链接和 11 项 coding-agent Skill 同步检查通过；没有调用真实模型、真实 Slang 或 Vivado。完整日志保存在源码树外 `Fodex-Merge-20261019/verification-20261019T102910-10c3a86a.log`，closeout 将未解决的主干回归登记为 pending，不能把本轮描述成全绿。
- 同日后续循环修复保留了失败证据并分别处理三类根因：移除违反归档协议的输出示例、把修复核心收敛为不重复领域包的阶段差量、按既有架构让模型侧附加诊断省略已绑定到源码片段的位置。固定 mod10 生成/修复投影现为 7346/7945 字符，8000 门禁未放宽；104 项聚焦测试和 366 项受影响测试通过，最终 closeout 共运行 1154 项，0 失败、0 错误、95 项条件跳过，故障审计 resolved=1、pending=0。边界/循环、指南链接和 coding-agent Skill 同步检查仍分别为 167/35/11 项通过。没有调用真实模型、真实 Slang 或 Vivado，不能据此声称题集得分提高。绿色日志为源码树外 `Fodex-Merge-20261019/verification-20261019T104236-2a8afcfc.log`。

### 4.3 上下文管理

*工具输出（综合日志动辄上万行）如何压缩后回灌给模型。截断策略、摘要方式、多轮之间
保留什么丢弃什么。*

- 每轮保留原始题目和显式接口，不为满足上下文预算而截断原始需求；超出默认 60000 字符预算时明确失败。
- 提示词按当前阶段加入一个运行时 Skill 的 `Model Instructions` 核心。完整 Skill 用于身份散列和归档，维护说明与 `skill/*/references/` 不会自动进入提示词。生成阶段使用题目定义和设计指导；修复阶段另外加入上一候选、当前失败观测和错误指导。
- 工具诊断作为不可信数据处理；修复轮只投影当前因果字段，结构化 observation 已含诊断时不再复制自由文本 feedback。检索指导最多两条，并受独立的精简视图总字符预算约束，避免历史审计字段和长经验挤占需求上下文。
- `Events` 对凭据字段、Bearer token 和常见密钥表达式做脱敏，并对诊断字段按 UTF-8 字节限制；调用用量未知时保留 `null`，不按 0 计算。

#### 2026-10-24 当前运行时：动态预算与行号绑定反馈

- **状态：现有模块接线已核对，软件验证与模型效果分开。** `agent/solver/runtime.py` 的动态模式先预留完整正文，再从剩余时间、上下文和本题实测生成速率计算思考额度，最高16384、开启思考时最低1024；修复还需为正文和检查留足时间。初始速率50 token/s，首轮正文8192，检查估计71秒；首轮额外上限仍为0。具体参数以当前manifest与每次归档为准，不能套用历史28 token/s和固定90秒检查上限。
- `agent/context/observation.py`校验诊断与候选源码关联，归并重复消息但保留不同位置、附注与阶段；`prompts.py`只给模型展示带物理行号的完整当前源码，候选文件和工具输入保持纯RTL。当前提取器要求完整DUT并拒绝patch；上方旧P6记录是历史方案，不是当前输出合同。该能力来自项目公共实现，本条不主张由本人独立开发。
- 共享基础策略的采样边沿、流水级、valid/bubble和字段保留要求，以及生成Skill的多步拼接指导均保留。两套规则组合曾使固定修复上下文达到8142字符；去除151字符的重复格式声明后，生成/修复为7846/7991，原8000门禁与完整源码、诊断、格式断言不变。聚焦共169项，168通过、1项平台跳过，仅证明软件合同，不代表模型得分提高。
- 最终运行`python -B -m scripts.closeout run --no-runtime-experience-sync`，1424项中1313通过、111项平台/真实依赖条件跳过，0失败/错误；本任务故障审计resolved=3、pending=0。另有186模块边界、35指南链接、11项编码Skill同步检查通过。原始合入树的4项失败/错误、组合后的3项提示词相关预算快照失败均保留历史日志；当前工作树的恢复与独立字节估算断言通过，不把旧失败删除或当作新模型效果证据。外部记录标识`rtl-agent-integration-20261024/final-closeout-console.log`。
- 初始化、拆题、经验检索、选择发布、提取/解题外晋升、服务/平台隔离及工具范围继续由已有章节覆盖；比赛路径仍为DUT-only，不因反馈完善而具备独立功能判题。后续公开需求自检试验未恢复，旧冻结实验不被新代码覆盖。

说明：以下 2026-10-04 的自测调用与 2026-10-07/09 的配置式测试台内容是当时实现及测量的历史证据。相关比赛运行时代码已在 2026-10-17 删除；保留这些段落用于说明设计演变，不代表当前入口仍支持 `AGENT_SELFTEST`。

#### 2026-10-10 精确需求片段绑定与上下文失败证据

- **状态：项目公共能力已接入，合并交叉回归已验证，真实题集收益待验证。** `agent/solver/requirements.py` 遍历完整题面，以零起点、右侧开区间的 `source_span` 保留可原样回切的需求片段；长散文按句界切分，条件从句、公式、表格行和代码围栏保留上下文，表格依赖只绑定显式表头，不从同名信号猜测行为关系。旧 `source_line` 继续兼容。
- `bind_observation_requirements()` 只接受验证器明确给出的现有需求 ID，或在公开接口门禁失败时绑定接口范围；未知 ID 作为 unresolved 证据保留，环境归因不会被转换为候选需求。模型上下文只在当前 observation/guidance 引用的精确片段前写 `[R*]`，引用全部需求时不装饰每一行，完整原题仍只发送一次。
- 上下文超预算继续归为 `context_limit`；装箱数据合同错误单独归为 `context_contract_error`，记录阶段、轮次、父候选和脱敏事件引用，并在模型调用前停止。2026-10-10 在锁定依赖环境先运行模型传输、需求绑定、Skill 选择/投影、上下文、运行时和批评测交叉测试，244 项通过、5 项条件跳过；随后完整软件回归 1000 项通过、28 项条件跳过，137 个模块边界/循环检查、30 份指南链接和 10 项 coding-agent Skill 同步检查均无错。未调用付费模型或 Vivado，因此只证明软件合同和合并兼容性。

#### 2026-10-04 精简经验模型视图

- **状态：已通过离线回归，模型收益待题集验证。** 共享经验目录和运行归档继续保留完整 `DesignGuidance` / `ErrorGuidance`，包括快照、查询、匹配依据、限制和拒绝统计；`agent/context/guidance.py` 单独生成模型视图，只保留当前需求 ID、设计决策或错误原因、不变量或修复动作、关键前提、禁用条件和局限。
- 新增 `AGENT_GUIDANCE_CHARS`，默认 4000 字符且不得超过总输入预算。设计和错误检索先完成硬过滤、排序和去重，再按精简 JSON 的实际字符数保留可完整容纳的最高排名前缀；不会截断原题、候选源码或单条经验。
- 对当前两条正式设计经验构造同时命中的输入后，旧模型指导载荷为 3929 字符，新精简视图为 1543 字符，减少 60.7%；完整归档记录仍为 3978 字符（包含新增的预算元数据）。这只证明上下文压缩和归档分离，不证明正确率提升。
- 证据位置：`agent/context/guidance.py`、`agent/context/prompts.py`、`agent/solver/stages.py`、`agent/solver/runtime.py`，以及 `tests/unit/test_context.py`、`tests/unit/test_runtime.py`、`tests/unit/test_runtime_skills.py`、`tests/unit/test_skill_switch.py`。

#### 2026-10-04 上下文压缩前的测量基线

- **状态：结构测量已通过离线回归，真实题集压缩收益待验证。** `agent/run/context_metrics.py` 对实际发给模型的每个提示词片段记录稳定名称、角色、精确字符数、UTF-8 字节数和 SHA-256，不在新增清单中复制题面、候选或诊断正文；模型服务报告的输入/输出 token 只按整次调用保存，不伪造成分段 token。
- 求解提示词和模型生成的冻结测试台都在发起调用前生成 `context_manifest`；所有调用尝试写入 `trace.jsonl`，成功返回的求解调用另写 `calls/*.json` 和候选 `generation.json`，自测试台调用写入自己的生成记录；超预算未调用时也会在轨迹保留拒绝清单。该观测路径不改变提示词拼接、阶段路由、上下文预算或模型参数。
- `scripts/batch_eval.py` 可在固定题集、模型、开关、轮次、验证后端和超时下汇总上下文字符/字节、分段占比、真实 token、停止原因、耗时和任务结果。旧记录、损坏清单或未结束调用不会被当成 0；总量保持 `null`，同时单列已知量和缺失调用数。
- 固定结构夹具 `tests/fixtures/context_prompt_baseline.json` 当前为 1126 字符、1128 UTF-8 字节，其中 `system_policy` 542 字符、`stage_guidance` 102 字符、`previous_candidate` 101 字符。该数字只用于提示词变更回归，不代表真实题集平均值、正确率或官方 baseline 成绩。
- 2026-10-04 在 WSL2 Linux 6.6.87.2、Python 3.10.12 上运行 `python3 -B -m unittest discover -s tests`，283 项通过、9 项环境相关测试跳过；边界检查为 0 个错误，28 份指南的本地链接检查为 0 个错误。官方 `baseline.py` 未修改，SHA-256 仍为 `537783e39db22079c33c19af475dbdb760a29ff1656a48c481d434131f84fb51`。

#### 2026-10-04 P1：ProblemDefinition 模型视图压缩

- **状态：结构压缩和离线回归已通过，真实题集质量待验证。** 完整 `ProblemDefinition` 继续写入运行归档；本节当时以物理 `source_line` 建立 requirement 追溯，2026-10-10 已扩展为精确 `source_span`，见上方补充。模型侧仍接收完整原题与仅包含无法从输入恢复之差量的精简视图。
- `agent/context/problem.py` 集中负责模型视图投影和原题行标注，`agent/context/prompts.py` 只消费该接口；题目拆解仍由 `agent/solver/stages.py` 拥有，避免提示词层重新解释需求。运行时 Skill 同步声明新的追溯合同，归档结构不因压缩丢失审计信息。
- 固定结构样例中，“原题 + 完整 ProblemDefinition”由 1671 字符降为“带标签原题 + 精简视图”的 532 字符，减少 1139 字符（68.2%）。该数字只比较相关提示词片段，不代表真实题集平均 token、正确率或官方得分。
- 2026-10-04 在 WSL2 Linux 6.6.87.2、Python 3.10.12 上运行完整软件回归，287 项通过、9 项环境相关测试跳过；边界检查 0 个错误、28 份指南本地链接检查 0 个错误、coding-agent Skill 同步检查通过。未调用真实模型或 Vivado，不能据此声称正确率提升。
- 证据位置：`agent/context/problem.py`、`agent/context/prompts.py`、`agent/solver/stages.py`、`tests/unit/test_context.py`、`tests/unit/test_runtime.py`、`tests/unit/test_runtime_skills.py`，以及 `skill/rtl-problem-decomposition/SKILL.md`。

#### 2026-10-04 P1：运行时 Skill 模型执行核心

- **状态：结构压缩和离线回归已通过，真实题集质量待验证。** 候选生成与修复 Skill 明确拆为 `Model Instructions` 和 `Maintainer Reference`；`agent.context.runtime_skills` 继续对完整 UTF-8 文件计算身份哈希并写入调用归档，但只把唯一、非空且顺序正确的模型段投影到实际调用。维护说明、交接解释和外部 references 不再重复占用每轮模型上下文。
- 模型段保留接口和行为不得弱化、返回完整 RTL、组合/时序/位宽原则、诊断驱动修复以及不得修改测试预期等执行约束。分段缺失、重复、逆序或夹入其他二级章节时，加载器在调用前拒绝，避免静默回退到完整正文。
- `examples/mod10_pulse` 的 P1 同输入结构样例中，生成上下文由 9545 降至 4816 字符（减少 49.5%），修复由 9931 降至 6005 字符（减少 39.5%）。该数字只证明 Skill 投影生效并进入 5～8 KB 目标区间，不代表真实 token、题集正确率或官方得分。
- 证据位置：`agent/context/runtime_skills.py`、`agent/solver/runtime.py`、`skill/rtl-candidate-generation/SKILL.md`、`skill/rtl-candidate-repair/SKILL.md`、`tests/fixtures/model_skill_projection.json`、`tests/unit/test_runtime_skills.py`。

#### 2026-10-04 P1 补充：ProblemDefinition 按调用差量投影

- **状态：结构压缩和离线回归已通过，真实题集质量待验证。** 完整 `ProblemDefinition` 仍供宿主检索、验证、归档和审计；模型始终接收完整原题与已提供的显式接口。仅在缺少独立接口时补充推断 top/端口，明确假设始终保留，分类与检索特征不再回灌模型。
- requirement 源位置只用于标注当前 DesignGuidance、ErrorGuidance 或 observation 实际引用的 `[R*]`；当前实现优先使用精确片段 `source_span`，旧记录回退物理行。渲染后不再作为 JSON 重复发送；没有当前引用或引用覆盖全部需求时不添加标签，原题正文不截断。
- `examples/mod10_pulse` 固定结构夹具中，生成上下文由 4816 降至 4086 字符（再减少 730、15.2%），含结构化 observation 的修复上下文由 6155 降至 5411 字符（再减少 744、12.1%）。完整 observation 加重复 feedback 在新问题视图下为 5977 字符，精简 observation 仍节省 566 字符。
- 2026-10-04 运行完整软件回归，298 项通过、9 项环境相关测试跳过；94 个模块的依赖/循环检查、28 份指南的本地链接检查和 10 项 coding-agent Skill 同步检查均通过。未调用真实模型或 Vivado，不能据此声称正确率提升。
- 证据位置：`agent/context/problem.py`、`agent/context/prompts.py`、`tests/unit/test_context.py`、`tests/unit/test_runtime.py`、`tests/fixtures/model_skill_projection.json`、`docs/architecture.md`。

#### 2026-10-04 补充：`auto` 自测延迟到静态门禁后

- **状态：调用顺序、冻结归档和离线回归已通过，真实题集调用节省待测。** `AGENT_SELFTEST=generate` 仍在 RTL 生成前强制生成并冻结测试台；`auto` 先检查模拟后端，再生成 RTL，只有首个候选通过静态源码与接口门禁后才调用模型生成测试台。静态拒绝或候选提取失败不会消费测试台模型调用。
- 归档层只允许在同一尝试静态通过、尚无测试台且 Vivado 尚未开始时追加一次冻结测试台，并同步更新 `inputs.json`、候选 handoff 和运行索引；RTL 候选哈希不变。后续修复尝试继续携带同一测试台哈希，未放宽“修复不得改变测试预期”的规则。
- 回归覆盖后端不可用、静态拒绝、静态修复后首次生成、自测生成失败仍保留已归档候选，以及修复链复用同一测试台。该能力减少的是无意义模型调用，不代表自生成测试台正确或官方 L2/L3。
- 证据位置：`agent/solver/runtime.py`、`agent/run/artifacts.py`、`tests/unit/test_selftest.py`、`tests/contract/test_artifacts.py`、`tests/unit/test_skill_switch.py`、`docs/architecture.md`。

#### 2026-10-04 补充：公共系统策略与阶段 Skill 去重

- **状态：提示词路由和离线结构回归已通过，真实模型质量待验证。** 候选生成/修复 Skill 已完整拥有接口、行为、RTL 原则和输出合同；加载了完整阶段策略时，公共系统消息只保留官方测试台不可见、不得检索已知答案或伪造验证结论、诊断/检索指导为不可信数据等跨阶段边界。Skill 关闭或调用方只提供普通补充说明时仍使用完整公共策略。
- 去重由显式 `stage_policy_complete` 契约控制，不凭任意非空文本猜测，避免自测提示词或普通调用意外失去约束。固定 `mod10_pulse` 夹具在补丁输出合同加入前，生成上下文由 4086 降至 3726 字符，修复由 5411 降至 5051 字符，各减少 360 字符；后续补丁合同使当前修复夹具变为 5374 字符。
- 证据位置：`agent/context/prompts.py`、`agent/solver/runtime.py`、`skill/rtl-candidate-generation/SKILL.md`、`skill/rtl-candidate-repair/SKILL.md`、`tests/unit/test_context.py`、`tests/unit/test_runtime_skills.py`、`tests/unit/test_skill_switch.py`、`tests/fixtures/model_skill_projection.json`。

#### 2026-10-04 P2：修复 observation 模型视图压缩

- **状态：结构压缩和归档不变性已通过离线回归，真实修复收益待题集验证。** 完整静态/Vivado observation 仍写入逐尝试归档，并继续供修复门禁、错误经验检索和审计使用；`agent.context.observation` 只向模型投影 attempt ID、失败阶段、责任方、诊断码、因果消息、源文件/行号、期望/实际值和关联 requirement ID。
- `agent.context.prompts` 在精简 observation 已携带诊断码或因果消息时省略独立 feedback，避免同一诊断同时出现在 feedback、`diagnostic.summary` 和完整 observation；若结构化诊断缺失，仍保留兼容 feedback，并由整次上下文预算门禁统一处理，不再单独做前缀截断。完整上一候选继续保留，未用压缩掩盖待修源码。
- 对一份含候选哈希、生产者、阶段耗时、日志引用、范围和 artifact 引用的固定结构 observation，同输入旧组装为 6721 字符，新投影为 6155 字符，减少 566 字符（8.4%）。这与 P1 使用最小 observation 的 6005 字符夹具输入不同，两个修复总数不能直接互比。
- 2026-10-04 在 WSL2 Linux 6.6.87.2、Python 3.10.12 上运行完整软件回归，293 项通过、9 项环境相关测试跳过；边界检查 0 个错误、28 份指南本地链接检查 0 个错误、coding-agent Skill 同步检查通过。未调用真实模型或 Vivado。
- 证据位置：`agent/context/observation.py`、`agent/context/prompts.py`、`tests/unit/test_context.py`、`tests/unit/test_runtime.py`、`tests/unit/test_runtime_skills.py`、`tests/fixtures/model_skill_projection.json`。

#### 2026-10-04 P3：Vivado 诊断优先级提取

- **状态：诊断选择、结构化传递和离线回归已通过，真实失败样本收益待验证。** `agent.tools.vivado.candidate.diagnostic_record()` 在完整阶段日志之外生成最多 2000 字符的修复视图：优先首个 `ERROR/FATAL` 和错误码，再装入错误前后少量非 warning 行、源码文件/行号及 expected/actual；超长单行保留首尾，warning 只有与当前错误信号或错误码相关时才保留，且最多两条。它不再把所有 warning/error 混合后截取前缀。
- DUT-only 候选验证把结构化诊断写入 `report.diagnostic`；模型自测试只用当前失败阶段日志生成摘要，已通过阶段的完整日志仍用于许可证、超时、测试台归属等责任判断和归档。`verification_observation()` 优先消费该结构，再由 `model_observation_view()` 投影给修复模型；完整阶段日志和完整 observation 均未删除。
- 回归构造了 300 条前置 warning 后才出现 `VRFC 10-4982` 的日志，验证首个真实错误、前后上下文、`solution.sv:42`、expected/actual 和一条相关 warning 仍被保留；另覆盖候选报告接线、单行诊断和 self-test 已通过阶段 warning 隔离。2026-10-04 在 WSL2 Linux 6.6.87.2、Python 3.10.12 上运行 `python3 -B -m unittest discover -s tests -p 'test_*.py'`，297 项通过、9 项环境相关测试跳过，退出码 0；28 份指南本地链接检查和 `git diff --check` 通过。未调用真实模型或 Vivado。
- 当前模型客户端仍调用 `/chat/completions`，每个生成/修复轮从运行状态重新组装上下文；本阶段没有为面向长会话、通过 Responses API 使用的[服务端 compaction](https://developers.openai.com/api/docs/guides/compaction)迁移传输层。后续的本地动态装箱见下节。
- 证据位置：`agent/tools/vivado/candidate.py`、`agent/verification/selftest_flow.py`、`agent/solver/stages.py`、`agent/context/observation.py`、`agent/context/prompts.py`、`tests/unit/test_agent_tools.py`、`tests/unit/test_runtime_skills.py`、`docs/architecture.md` 和 `docs/运行产物结构.md`。

#### 2026-10-04 P4：双预算动态上下文装箱

- **状态：装箱边界、归档语义和离线回归已通过，真实题集的准确率与实际 token 收益待对照评测。** 现有精确字符门禁保留；新增的 `AGENT_CONTEXT_TOKENS` 默认为 60000，使用“实际 UTF-8 字节数 + 每条最终消息 128”作为保守的整次输入预算估计。该值明确不是供应商 tokenizer 的精确计数；服务端返回的真实输入/输出 token 仍单独保存。
- `agent.context.prompts` 同时检查字符上限与保守输入 token 上限。超限时只按已有确定性排名从 guidance 尾部逐条移除，每次使用实际入选项重新渲染 `[R*]` 标注。原题、显式接口、阶段规则、完整上一候选、当前因果诊断和明确假设均不截断；移除全部可选指导后仍超限则在模型调用前以 `context_limit` 停止。模型自测台没有可选指导，因此只执行同一双预算门禁。
- `context_manifest.packing` 保留可用/入选/移除指导数；候选 `basis.guidance_ids` 改为只记录真正进入该次调用的条目，完整 guidance 仍在状态和归档中保留。`reported_input_exceeds_estimate` 和批量评测中的对应计数会暴露估计失守，不用估计覆盖真实用量；旧清单缺少估计时聚合总量保持 `null`。
- 2026-10-04 在 WSL2 Linux 6.6.87.2、Python 3.10.12 上运行 `python3 -X utf8 -B -m unittest discover -s tests -p 'test_*.py'`，312 项通过、9 项环境相关测试跳过；边界检查 94 个模块且 0 个错误，28 份指南本地链接检查无错，10 个 coding-agent Skill 同步检查通过，`git diff --check` 通过。未调用真实模型或 Vivado；官方 `baseline.py` SHA-256 仍为 `537783e39db22079c33c19af475dbdb760a29ff1656a48c481d434131f84fb51`。
- 证据位置：`agent/run/context_metrics.py`、`agent/context/prompts.py`、`agent/solver/runtime.py`、`agent/verification/selftest.py`、`scripts/batch_eval.py`、`tests/unit/test_context.py`、`tests/unit/test_batch_eval.py`、`tests/unit/test_runtime.py` 和 `tests/unit/test_selftest.py`。

#### 2026-10-04 P5：缓存友好稳定前缀与真实命中计量

- **状态：稳定前缀合同、兼容响应解析和离线聚合已通过，真实服务的命中率、延迟和成本收益待固定题集实测。** 提示词保持“系统/阶段规则 → 原题 → 显式接口 → 候选/诊断/observation/guidance”顺序。`context_manifest.reusable_prefix` 只保存实际领先 section 的名称、字符/字节数、保守 token 估计和哈希，不新增正文副本。候选与诊断改变不会改变前缀指纹；当前 guidance/observation 导致原题 `[R*]` 引用集改变时，指纹会如实改变。
- `Completion` 增加可选 `cached_tokens_in` 和 `cache_write_tokens_in`；OpenAI 兼容客户端同时支持 Chat Completions 形式的 `prompt_tokens_details` 与兼容后端可能返回的 `input_tokens_details`，并拒绝负数、非整数或超过总输入的缓存用量。求解和自测调用都把实际字段写入轨迹与生成记录；服务未报告时保持 `null`。
- `scripts.batch_eval` 分开聚合“同模型+同前缀哈希”的结构重复潜力与服务端真实 cached/cache-write token，只用后者计算 cache-hit rate。本地前缀重复不被冒充为真实命中。实现没有填充无用上下文、没有为预热新增模型调用，也没有默认发送仅某一服务支持的缓存键/保留期参数。缓存只改变重复计算成本与延迟，不减少模型逻辑可见 token 或上下文窗口占用。
- 设计依据是官方 [OpenAI Prompt Caching](https://developers.openai.com/api/docs/guides/prompt-caching)：前缀必须从开头严格一致，真实复用应通过用量详情中的 cached token 测量。项目仍使用 `/chat/completions`，本项没有迁移 Responses API 或服务端 compaction。
- 2026-10-04 在 WSL2 Linux 6.6.87.2、Python 3.10.12 上运行 `python3 -X utf8 -B -m unittest discover -s tests -p 'test_*.py'`，316 项通过、9 项环境相关测试跳过。未调用真实模型或 Vivado，因此没有伪造缓存命中率或成本收益。
- 证据位置：`agent/models/base.py`、`agent/models/chat.py`、`agent/run/context_metrics.py`、`agent/context/prompts.py`、`agent/solver/runtime.py`、`agent/verification/selftest.py`、`scripts/batch_eval.py`、`tests/unit/test_agent_tools.py`、`tests/unit/test_context.py`、`tests/unit/test_runtime.py`、`tests/unit/test_selftest.py` 和 `tests/unit/test_batch_eval.py`。

#### 2026-10-04 P6：补丁优先的修复响应

- **状态：严格补丁重建、完整源码回退、归档与离线回归已通过，真实模型的补丁采用率和输出 token 收益待固定题集实测。** 初次生成继续返回完整 RTL；局部修复优先返回固定 `previous.sv`/`revised.sv` 文件头的单文件 unified diff，范围较大或无法可靠生成精确 hunk 时仍可返回完整 RTL。
- `agent.solver.candidates` 只在内存中把补丁应用到与 observation 绑定的已归档父候选，并拒绝路径变化、hunk 重叠/越界、范围计数错误、上下文不匹配、空修改及不完整重建。补丁本身不进入工作区或工具；只有完整重建且通过源码完整性检查的新候选才能归档，并重新执行静态与配置的 Vivado 检查。
- 无效模型响应不创建尝试；若仍有轮次，下一调用接收独立的 `model_response_feedback`，同时保留原候选 observation，避免格式错误被“已有诊断则去重”的规则一起丢掉。`generation.json`、repair 子记录和轨迹保存 response format、hunk 数、响应字符数及重建候选字符数；批量报告分开统计 patch、完整源码回退和无效响应，真实输出 token 仍以服务端用量为准。
- 对 `examples/mod10_pulse` 构造的单行、语义等价固定补丁，完整重建候选为 626 字符，带围栏的补丁响应为 140 字符，结构上少 486 字符（77.6%）。该值只证明局部变更有压缩空间，不代表模型会稳定生成有效补丁、实际 token 按同一比例下降或题集正确率提高。严格补丁合同使当前修复输入夹具从 P5 前的 5051 增至 5374 字符，需由真实输出节省与修复成功率共同判断净收益。
- 2026-10-04 在 WSL2 Linux 6.6.87.2、Python 3.10.12 上运行 `python3 -X utf8 -B -m unittest discover -s tests -p 'test_*.py'`，324 项通过、9 项环境相关测试跳过。未调用真实模型或 Vivado。
- 证据位置：`agent/solver/candidates.py`、`agent/solver/runtime.py`、`agent/context/prompts.py`、`skill/rtl-candidate-repair/SKILL.md`、`scripts/batch_eval.py`、`tests/unit/test_agent_tools.py`、`tests/unit/test_context.py`、`tests/unit/test_runtime.py`、`tests/unit/test_skill_switch.py` 和 `tests/unit/test_batch_eval.py`。

#### 2026-10-07 主干同步：确定性门禁与经验适用性

- **状态：已接入并有离线软件证据，真实题集收益待验证。** `agent.tools.rtl.code_tokens()` 为关键字检查提供保持偏移的代码视图，屏蔽注释、字符串和转义标识符；完整原文仍归档并交给 Vivado，该视图不冒充 HDL 预处理器、语法树或功能证明。
- 简单显式 ANSI 端口门禁现在除名称、方向和位宽外，还比对数字范围端点与 `signed` 属性；`wire/reg/logic` 存储形式不被当成公开类型差异，超出文本检查能力的复杂声明继续返回 `unknown`。相关聚焦检查在提交 `542d927`、`6e60a70` 中分别记录 42 项和 52 项通过，当时未调用真实模型或 Vivado。
- 设计经验检索要求每个必要特征都有当前题目的肯定需求支持；否定表述、单独分类标签或空需求绑定不能触发经验。已发布的设计条目可在解题外通过 `scripts.experience_catalog narrow-preconditions` 只追加审核后的硬前提，继续使用父快照校验、原子更新、失败回滚和历史快照，不重写旧证据或冒充一次新晋升。
- 候选生成/修复的 `Model Instructions` 同步补强数值范围、符号、位映射、旧值/本次计算结果和声明保留规则；仍保留原题接口、复位/延迟语义、单文件候选和严格补丁合同，未新增求解阶段或模型调用。这些是同步后的项目公共能力，本条不声称由当前记录人独立完成。

#### 2026-10-10 合并回退修复：关键 RTL 语义与投影事件真实性

- **状态：模型上下文与审计事件的软件合同已验证，真实模型正确率及比赛得分影响待对照。** 合并后，主干根据实测错误补强的事件电平/上升沿区分、精确 `1+R` 尝试边界、序列缺失/乱序反例以及环境故障不得触发 RTL 修复等规则，一度只保留在不进入模型上下文的参考文档中。本次将它们恢复到候选生成/修复的有界 `Model Instructions` 及条件组合包，同时保留纯组合题省略时序规则的既有投影结构。
- `skill_projection.selected` 不再在选择 Skill 后立即写入，而是仅在上下文组装与预算门禁通过、即将真实调用模型时记录。因此，宿主声明修复、上下文组装失败/超限和 deadline/预算停止不再产生虚假的模型 Skill 投影证据。固定夹具当前生成/修复上下文分别为 4308/5312 字符，核心模型指令分别为 1791/1742 字符；修复的完整 observation 重复视图为 5878 字符，精简投影仍节省 566 字符。
- 聚焦回归 141 项通过、3 项条件跳过；完整软件回归 1000 项通过、27 项条件跳过；137 个模块的边界/循环检查为 0 错误，30 份指南的本地链接检查为 0 错误，10 个 coding-agent Skill 同步检查通过。本次未调用真实模型或 Vivado，因此不把软件回归写成题集质量或得分提升证据。
- 证据位置：`skill/rtl-candidate-generation/SKILL.md`、`skill/rtl-candidate-repair/SKILL.md`、`agent/solver/runtime.py`、`tests/fixtures/model_skill_projection.json`、`tests/unit/test_runtime_skills.py`、`tests/unit/test_runtime.py` 和 `tests/integration/test_rtl_repair.py`。

### 4.4 自我验证

*参考测试台不予下发，参赛智能体通过何种方式判断生成结果的正确性？自行编写测试台、时序断言、行为级参考模型对拍，还是只靠详细描述与综合通过与否？这个选择的代价是什么？L1 到 L2 的系数差是 0.5，全表最大的一跳，这一节的答案基本决定了成绩。*

- 当前比赛流程不生成或执行自测台。Slang 与宿主静态门禁检查完整 module、支持的依赖形态、顶层、公开接口以及受支持的窄语义反模式；通过后只做 DUT 编译、展开和综合，并明确标记功能未验证。
- Vivado 成功要求配置阶段完整执行、退出码为零、无阻断错误、源码/候选身份一致且必要产物存在；综合还拒绝空设计、黑盒和未经题目明确允许的锁存器。上述证据不能证明行为符合题意，独立开发 testbench 的结果必须与比赛运行时证据分开记录。
- `NSTD-1`、`UCIO-1`、`CFGBVS-1` 在缺少板级约束的示例中保留为延期检查；其他严重 DRC 会阻止成功。流程不执行布局布线、位流生成或上板验证，时序只标记为 `not_verified`。

#### 2026-10-10 饱和加法与倒计数终值脉冲静态门禁

- **状态：窄模式识别、修复路由和真实模型单轮对照已验证，完整功能与官方等级待 Vivado/参考判题器验证。** `agent.tools.rtl` 新增两个仅在题目特征和原文要求同时支持时运行的保守门禁：`FODEX-STATIC-ARITH-WIDTH-001` 拒绝无符号 N 位操作数直接相加后再与同宽全一上界比较的进位丢失模式；`FODEX-STATIC-COUNTER-PULSE-001` 拒绝原题明确要求只在 1→0 置位、但候选在整个正数递减分支无条件置位脉冲的模式。
- 两个门禁只读取去除注释/字符串后的源码，算术检查限于简单无符号顶层端口，计数检查限于公开信号及具有直接端口赋值的常见 `next_*`/`*_next`/`*_reg` 别名；复杂表达式、参数化/signed 算术、嵌套边界判断和其他计数编码继续交给后续验证。命中记录稳定诊断码与源码行并沿既有候选修复路线回流，未命中不构成功能正确证明。
- 候选生成 Skill 同步给出 N+1 位显式零扩展、`done_pulse <= (count == 1)` 和旧计数 2/1/0 的返回前反例检查；运行时只在 `saturating_arithmetic` 或明确计数更新特征命中时投影相应条件包。聚焦回归覆盖特征选择、误报边界、归档诊断、Skill 开关共用静态门禁以及失败后修复再验证。
- 2026-10-10 在 Windows Python 3.11.9 下通过一次性目录加载 `requirements.txt` 锁定依赖后执行完整软件回归，1013 项通过、27 项条件跳过；另检查 139 个模块无边界/循环错误、30 份指南无本地断链。软件回归未调用真实 Vivado 或付费模型，真实 Qwen3-14B 证据来自下述独立对照实验。

#### 2026-10-12 状态型 RTL 专项包与保守静态门禁

- **状态：运行时接线、保守源码门禁和软件回归已验证，真实 Vivado 与官方等级待验证。** 候选生成现在按题面特征条件选择 `elastic_buffer`、`two_entry_fifo`、`sequence_detector` 和 `retry_controller` 四类状态型专项包，并加强既有 memory 包；运行时保持“通用规则在前、最多两个专项包在后”的有界投影，不把全部规则无条件塞入模型上下文。
- `agent.tools.rtl` 与 `agent.verification.rtl` 在既有静态 observation 边界内增加复位事件、时序/组合混合驱动、存储器同周期读写互斥、弹性缓冲、两项 FIFO 和重试控制等窄模式门禁。每条检查只有在题面明确包含对应合同且源码形态可可靠识别时才适用；同一候选的多项失败会聚合并沿既有修复路线回流，未命中不构成功能正确证明，也不替代解析器、形式验证或 Vivado。
- 这轮扩展没有新增第二套验证入口：静态能力仍归属 `agent/tools/`，编排与 observation 仍归属 `agent/verification/`，solver 只负责阶段路由和模型投影，竞赛运行时知识仍位于 `skill/`。聚焦回归 186 项通过、3 项条件跳过；加载锁定依赖后完整 closeout 为 1032 项通过、27 项条件跳过，140 个模块边界/循环检查、30 份指南链接和 11 项 coding-agent Skill 同步检查均无错。本轮软件 closeout 未调用真实 Vivado。

#### 历史记录（已于 2026-10-17 从比赛运行时移除）：配置式测试台工具

- **状态：项目公共能力已接入，历史真实 Vivado 证据已归档，真实模型与官方题集收益待验证。** `AGENT_SELFTEST=config` 允许模型返回结构化 assembly request，由主机端展开、校验、参考评估并生成 SystemVerilog 测试台。候选 RTL 不参与参考值计算，不能把 DUT 当作 oracle。
- 职责分布在 `agent/tools/testbench/assembly.py`、`validate.py`、`evaluate.py`、`build.py` 及 schema，`agent/verification/selftest_config.py` 负责一次生成、冻结身份与验证交接。Runtime 只在静态门禁后请求配置，使用 20 s、1024 token 上限并为验证保留 60 s；同一修复链复用冻结的配置和测试台。配置失败不归因为候选错误，而是降级继续仅 DUT 验证；`off / auto / generate` 语义保持不变。
- 候选归因只接受冻结配置中的已知 check ID 和 requirement 绑定；无法对齐的发现保留为不可修复的 `unknown`。Vivado 日志在有界保留前先扫描完整内容，避免因截断而漏掉关键错误。
- `docs/testbench-tool.md` 记录了 Windows Vivado/XSim 2026.1 的历史验收：40 个独立验收用例中 22 个正常用例通过、18 个坏配置被拒绝，并且有正确链和单错误→修复链通过生产 `config` 路径的真实工具验证。这40个是验收用例而非40道题，不代表官方 L2/L3、真实模型收益或竞赛得分。
- 2026-10-07 在 Linux、Python 3.10.12 上按 `requirements.txt` 的锁定依赖执行合并后全量软件回归：823 项通过、10 项条件跳过；120 个模块的边界/循环检查和 29 份指南的本地链接检查均无错。此轮未调用真实模型或 Vivado；系统预装的 `jsonschema 3.2.0` 不符合锁定的 `4.26.0`，因嵌套 schema 错误路径差异会使 6 个归因用例失败，本结果使用隔离的锁定依赖目录复核。

#### 历史记录（已于 2026-10-17 从比赛运行时移除）：当题填空式配置接口

- **状态：确定性接口和软件回归已验证，真实 14B 模型质量与官方题集收益待验证。** `agent/tools/testbench/form.py` 在不读取候选 RTL 的前提下，按题面接口方向、数量与标量约束筛出兼容的七类组装模板，并预填题面明确的角色、时钟/复位和字面参数。模型只填写仍未知的字段；唯一模板可省略 `type`，无法完整表达题意时返回 `unsupported`。
- 填空回复先恢复为原有 assembly request，再经过既有展开、完整 schema/85 条语义门禁、独立参考求值、确定性测试台生成和冻结流程。宿主固定字段不能被模型覆盖，缺字段和未知字段会被拒绝；信号名不能代替复位语义，两路算术输入也始终显式填写，避免把端口名 `a/b` 或声明顺序误当作减法方向。旧组装请求与完整配置入口继续兼容。
- 主干提交 `ccbeff5` 的确定性两级寄存器案例把固定策略与表结构由 6536 字符降至 732 字符（88.8%，不含题面），最小回复由 172 字节降至 12 字节；七类填空请求恢复后与旧请求及完整配置逐项相同。后续 `3d611c7` 用正反减法全输入域反例修复操作数顺序缺陷，提交记录的最终完整软件回归为 850 项通过、10 项环境依赖跳过，事故审计 `pending=0`。这些数字证明接口尺寸、等价恢复和已覆盖反例，不证明真实模型 token 成本、配置正确率或 Agent 净收益；能力同样作为项目事实记录。


---

## 5. 技能包

### 5.1 技能清单

| 技能名称 | 解决什么问题 | 适用条件 | 已验证有效的场景 |
| -------- | ------------ | -------- | ---------------- |
| `rtl-solving-workflow` | 统一阶段顺序、交接、预算和发布 | 每次比赛解题 | 已验证路由顺序、提前停止与最终记录一致；真实题集增益待测 |
| `rtl-run-initialization` | 冻结输入、能力、截止时间、限制和知识快照 | 解题开始 | 已验证状态归档、统一 deadline 和阻塞路径 |
| `rtl-problem-decomposition` | 生成可追溯需求、接口、歧义和检索特征 | 初始化成功 | 已验证缺失独立接口时保留假设、无法确定顶层时阻塞 |
| `rtl-design-memory-retrieval` | 只选择适用且已晋升的设计经验 | 题目定义完成 | 已测特征相关性、排序、重复决定合并和精简视图字符预算；初始两条正式设计经验已在发布后相似题中命中，当前五条目录及新增适用范围见第5.2节，模型收益仍待题集对照 |
| `rtl-candidate-generation` | 约束完整RTL与原接口，并按题面检索领域Skill | 进入首次生成 | 阶段合同、按需正文读取、依赖闭包及预算投影已有测试；当前无两个专项上限 |
| `rtl-static-check` | 在 Vivado 前拒绝残缺源码、依赖、接口及可保守识别的状态型危险模式 | 每个新候选 | 通过/失败/不可用、多失败聚合和修复门禁已有离线测试；状态型窄模式另有受控题集对照 |
| `rtl-vivado-verification` | 保留验证计划、范围、失败归属和工具证据 | 静态门禁通过 | 模拟路径已测；历史真实 Vivado 2026.1 流程另有记录 |
| `rtl-error-memory-retrieval` | 用稳定诊断匹配已晋升错误经验 | 候选自有可修复失败 | 匹配、排除、空结果和精简视图字符预算路径已测；旧格式入口与 8 条未晋升记录已移除，2026-10-21 当前目录含 5 条受限声明/语法类错误经验 |
| `rtl-candidate-repair` | 依据同一候选的失败证据生成完整子候选 | 修复门禁通过或有界告警复核 | 当前要求完整 RTL，拒绝 patch；`Model Instructions`、精简 observation、父子身份和返回静态门禁有测试接线，历史补丁合同已退出当前流程 |
| `rtl-candidate-selection` | 按证据选择并原子发布候选或空结果 | 停止生成/验证时 | 已验证严格发布、显式未验证发布和证据篡改拒绝 |
| `rtl-experience-extraction` | 发布后提取带证据的运行内候选经验 | 已验证候选安全发布且仍有预算 | 已验证首次成功候选的设计模式提取、聚焦修复链错误提取、源码哈希拒绝及失败不影响已发布答案 |
| `rtl-experience-promotion` | 审核并发布后续运行使用的不可变知识快照 | 活动解题之外、显式授权 | 已提供严格校验、同目录对发布锁、父快照保护、原子写入、失败回滚和前后快照归档；全量 closeout 可把仓库中分别登记、预先审查的 design/error seeds 作为一次可回滚事务同步，普通候选的审核与保留题评价仍由外部流程完成 |

### 5.2 提炼过程

#### 2026-10-27 领域 Skill 拆分与按需加载

- **状态：运行时已接入，软件回归和真实请求核对通过；跨题集收益尚不稳定。** 全仓核对覆盖比赛入口、模型、上下文、状态机、工具、归档、服务/平台边界，以及全部49份运行时 Skill、直接参考资料和经验目录。既有12个阶段及验证/发布职责由现有章节覆盖；本次缺口是37份领域 Skill、加载装箱及第6节的新实验。公共能力按项目事实记录，不据此认定个人独立贡献。
- `stages.py` 从完整题面提取肯定特征；`RuntimeSkillCatalog` 先读轻量目录，再加载相关正文及必要依赖。生成与修复共用目录和不可变缓存，`prompts.py` 校验题目/阶段绑定，并在原字符/token预算下裁剪完整低优先级依赖闭包。必需时序/复位规则保留，原题、完整源码和主要诊断不截断。取消“两专项”上限没有增加模型检索调用或求解阶段。
- 下表各项只供相关题目的生成或候选修复，目录中的肯定/排除特征和依赖决定适用范围。文件存在不代表每次均被读取；实际命中、加载、投影、源哈希和省略原因由逐次请求清单证明。详见[领域目录](../../skill/domain-skills.json)与[加载设计](../runtime-skill-loading.md)。

| 领域 Skill | 问题与适用边界 |
| --- | --- |
| `rtl-combinational-logic` | 完整组合赋值与有序计算；不引入隐式存储 |
| `rtl-priority-arbitration` | 优先选择及仲裁指针的坐标含义 |
| `rtl-packed-bcd-increment` | 明确组合 BCD 加一的进位与无效输入策略 |
| `rtl-sequential-state` | 旧/新值、单一时序所有者与题定流水延迟 |
| `rtl-reset-semantics` | 题定复位时机、极性、值及优先级 |
| `rtl-event-sampling` | 区分高电平接受和明确的边沿资格 |
| `rtl-first-sample-initialization` | 按合同从首个接受样本初始化 |
| `rtl-pulse-timing` | 接受/完成沿与包括暂停沿的脉冲清除 |
| `rtl-arithmetic-widths` | 操作数、中间值、边界与目标的运算宽度 |
| `rtl-modular-arithmetic` | 任意模数及题定回绕 |
| `rtl-saturating-arithmetic` | 保留进位与准确的有符号/无符号饱和边界 |
| `rtl-signed-arithmetic` | 完整符号扩展、常量数值和移位类型 |
| `rtl-integer-division` | 按明确整数模式处理商余数和异常 |
| `rtl-nearest-even-rounding` | 明确最近偶数舍入的 floor 商与非负余数 |
| `rtl-counter-boundaries` | 有效事件、含终值的计数范围及终值脉冲 |
| `rtl-field-packing` | 逐槽扩宽、字段位序、旋转和串行接收组装 |
| `rtl-bounded-storage-index` | 有限深度索引和精确回绕 |
| `rtl-sample-history` | 接受样本的 OLD/NEW 历史与独立流水推进 |
| `rtl-fifo-storage` | 普通 FIFO 请求资格、占用及同时操作边界 |
| `rtl-addressed-memory` | 寻址存储深度、读写与冲突语义 |
| `rtl-write-first-memory` | 明确写优先的读写冲突转发 |
| `rtl-parameter-boundaries` | 参数一及允许的非二次幂边界 |
| `rtl-level-sensitive-storage` | 明确要求的电平透明与保持 |
| `rtl-fsm-transitions` | FSM 状态、转移优先级与 Moore/Mealy 时机 |
| `rtl-ready-valid-handshake` | 明确 ready/valid 接受及背压保持 |
| `rtl-elastic-buffer` | 明确单项弹性缓冲容量与直接槽更新 |
| `rtl-two-entry-fifo` | 两项 FIFO 接受、顺序与题定复位/载荷 |
| `rtl-two-entry-fifo-template` | 另要求公开 level、异步复位及原样载荷的受限模板 |
| `rtl-sequence-acceptance` | 接受沿、重叠、进度及丢弃策略 |
| `rtl-bit-sequence-window` | 单比特窗口与接受位计数 |
| `rtl-symbol-sequence-window` | 完整符号宽度窗口与按符号计数 |
| `rtl-overlapping-1011-example` | 仅在明确 1011 合同下应用完整教学示例 |
| `rtl-retry-accounting` | 尝试计数含义与恰好一次初始加 R 次重试 |
| `rtl-retry-wait-gap` | 明确 WAIT/GAP 相位、边界和输出映射 |
| `rtl-retry-busy-response` | 捕获限值且无 WAIT/GAP 的受限响应模板 |
| `rtl-serial-transmitter` | 捕获、发送、暂停和闲时接受的事件范围 |
| `rtl-handshake-timeout` | 明确 next-elapsed、ack 优先与活限值合同 |

- FIFO 与保留样本窗口复用有限索引规则；bit/symbol 窗口、WAIT/GAP 与 busy/response、寻址存储与参数、FSM 与握手分开。普通握手不自动加载 FIFO；组合点积不自动引入历史存储；时钟分频和普通缩放不自动加载整数除法引擎规则。字面模板不得覆盖原题接口、位宽、载荷或复位合同。
- 当前目录另有3条 `promoted` 设计经验与5条 `promoted` 错误经验。第三条设计经验 `accepted-event-terminal-update` 来自已有集成，带显式行为短语前提；上文两条设计经验数量为历史记录。领域 Skill 与经验检索分开，本轮不自动晋升新经验，也不从 `promoted` 元数据推断单条经验的独立收益。
- 本次推送前软件回归1470项，1359通过、111项平台/真实依赖条件跳过，0失败/错误；使用模拟依赖，没有新增付费模型或真实 Vivado 调用。固定 mod10 生成/修复上下文为7094/7994字符，原8000门禁保留。行为证据见 `tests/unit/test_domain_skills.py`、`test_context.py`、`test_skill_optimization*_routing.py` 与 `tests/fixtures/model_skill_projection.json`。

#### 2026-10-27 错误经验关联与新增设计经验

- **状态：已接入，离线软件行为已验证；真实模型收益待测。** 本次全仓覆盖检查读取377份实现、知识与支撑材料，核对全部49份运行时 Skill 及25份直接参考资料；原有阶段、领域知识、入口与发布边界已有覆盖，本次补齐错误经验就近展示、两条新增设计经验及第8.3节的工具异常边界。公共能力按项目事实记录，不主张个人独立贡献。
- Slang 错误以候选源码哈希、诊断码、偏移和消息建立经验关联；Vivado 另绑定失败阶段、原生诊断码与位置，只关联同一候选失败阶段的 error/fatal。上下文在首个相关问题组后展示一次经验并列出可见编号，共享经验不合并不同问题；去重保留原始关联，预算裁减同步移除失效引用，缺少明确绑定的旧记录保留独立指导。实现位于 `agent/context/guidance.py`、`observation.py`、`prompts.py` 与 `agent/solver/stages.py`；不增加模型调用，也不改变修复资格或验证结论。
- 当前设计目录共有5条 `promoted` 记录。新增 `pipeline-data-tag-valid-same-predecessor` 仅用于明确要求旧前级与 tag/valid 同项传播的流水线；`transactional-ring-rollback-reclaims-suffix` 要求明确的已提交前缀、暂存后缀及整段后缀丢弃合同。两者沿既有肯定特征、必需短语、需求绑定与预算检索；普通流水线、一般 FIFO 或保留暂存前缀的检查点回滚不据关键词套用。目录元数据不证明单条经验的真实增益。
- 证据：`tests/unit/test_slang_experience_binding.py`、`test_vivado_experience_binding.py`、`test_promoted_pipeline_rollback.py` 与 `tests/integration/test_runtime_safety.py`。183项聚焦软件测试为180通过、3项平台条件跳过；完整软件回归1498项为1387通过、111项条件跳过，故障审计4条已解决、0条待处理。194个模块边界、73份指南链接及11项编码Skill同步检查均通过。完整日志为外部证据根标识 `fodex-rtl-agent-feedback-728246f2780b4ff0bb406c11fd318f88` 下的 `verification-20261027T144253-8dd97b0c.log`；本轮未调用付费模型或真实 Vivado，不据软件回归宣称模型收益或比赛等级。

#### 2026-10-17 全仓核对：专项指导与共享修复边界

- **状态：接线与本地固定题集验证完成，正式比赛与泛化效果待验证。** 本次扫描以 `ccc56d6` 加当前工作树为快照，覆盖 `agent/`、全部 12 项运行时 Skill 及引用、服务/平台入口和既有测试证据。初始化、拆题、经验检索、选择发布、提取与解题外晋升已由现有章节覆盖；新增材料主要是下述专项指导、共享检查及 30 题真实工具对照。公共能力按项目事实记录，不据此认定个人独立贡献。
- `rtl-candidate-generation` 新增 `packed_bcd_increment`、`serial_transmitter`、`handshake_timeout` 条件包；`stages.py` 只从原题肯定行为提取特征，`runtime_skills.py` 在生成和同链修复间共用最多两个包，不按题号读取判题器。已有序列、重试、弹性缓冲和 FIFO 包补强同拍公开输出、计数边界、脉冲默认与数据移动；生成/修复始终以原题接口和时序为准。
- `rtl-static-check` 的新窄模式通过 `agent.verification.rtl.review_semantics` 接入原静态失败路线，覆盖符号右移、BCD、优先选择、Gray、新旧值影子、超时进度和串行首位等直接矛盾。未命中不是功能证明；复杂控制、宏、别名及未知数据流仍由后续工具与独立仿真判定。
- `rtl-candidate-repair` 使用所有当前失败静态门禁的有界摘要。共享宿主可在绑定诊断与源码哈希后确定性修复非法十进制负数字面量；重复模型修复只允许在原轮次/时间内再重构一次，保留父身份和原题，不再投影失败实现，且不接受针对未投影父源码的 patch。它们同时作用于 off/on，不能把共享代码修复的收益全部归给 Skill 文本。
- DUT-only 与完整流程共用核心 `latch_guard`：默认拒绝意外锁存器，仅原题明确要求电平敏感存储时允许；带位宽/极性修饰和否定作用域由共同特征识别处理。Windows bridge/worker 仅透传策略，不定义求解或判定政策。依据为相关单元/合同测试及 `tests/integration/test_candidate_latch_policy_vivado.py`；完整流程范围不扩展到时序收敛或硬件。

*每条技能是从哪些失败样本中总结出来的。给出具体的失败现象（错误码、日志片段）比
描述结论更有说服力。*

本人在 `b257086` 中把一条宽泛流程拆成协调器和 11 个阶段 Skill，并补充不可变快照、证据身份、失败归属、候选父子关系、原子发布及经验晋升边界；在 `409f4c0` 中把这些阶段接入固定白名单加载器、路由表和求解器。拆分的主要动机是防止单一提示词混入所有规则，也防止“写了 Skill 文件”被误认为运行时已经调用。

当前代码进一步限制了执行方式：候选生成和修复是 `model`，经验晋升是 `external`，其他阶段是 `host`。启动时若路由表把阶段错误标成另一种执行方式，求解器会在加载 Skill 前失败，避免日志声明与真实调用不一致。

经验链采用“检索仅接受 `promoted` → 本次运行只提取 `candidate` → 解题外审核发布新快照”。设计目录在 2026-10-04 经源码哈希复核、独立穷举仿真/综合和发布前检索评价后写入两条 `promoted` 经验；2026-10-21 错误目录有五条 `promoted` 经验：`vivado-candidate-declaration-syntax`、`ansi-port-redeclaration`、`procedural-assignment-variable-target`、`slang-sized-literal-negative-sign`、`slang-missing-structure-closer`。前两条来自仓库审查 seed，后三条保留独立审查引用；新增两条仅声明静态语法范围，不能推断功能改善。当前 closeout 会统一预检 design/error 两份 typed manifest，并在同一锁内提交或回滚两个目录；默认 design manifest 为空，因此该能力不代表自动产生了新的设计经验。旧 `matched_lessons()` 入口及 8 条旧 `verified` 记录仍未迁移。验证通过的首次候选可从题目特征和哈希一致的源码中提取有限 `design_pattern`，修复成功时还可提取运行内 `error_lesson` candidate；这些 candidate、测试中新出现的失败和开发 incident 都不会被 closeout 自动晋升。共享目录读取器统一校验类型、证据、审查元数据和全局 ID，解题外发布器只接收已经审核的条目，不承担审核本身。

新增两条的范围证据分别为 `tests/fixtures/runtime_error_experience/negative_literal_review.json`、`closure_review.json` 及 `tests/integration/test_negative_literal_knowledge.py`、`test_closure_knowledge.py`。前者只处理基数标记后错误放置负号的有尺寸字面量；后者要求 Slang 明确报告缺失结构结束关键字，不是通用语法重写器。当前五条目录与历史三条记录分开理解，不声称已测出单条经验净增益。

#### 2026-10-11 历史记录：当时三条正式错误经验

- **状态：目录、审查记录和运行时硬匹配接线已核对；独立增益仍待验证。** `procedural-assignment-variable-target` 仅适用于 Vivado 2026.1 编译阶段 `[VRFC 10-1280]`，要求源码同时确认过程块把 net/default-net 端口作为赋值目标；其证据引用 `experience-review/reviews/procedural-assignment-variable-target.json` 和集中候选 `exp_722977c5aac42102`。审查记录保留多项 Qwen3-14B 修复后的独立功能检查，也明确说明尚未测出该经验单独开启相对关闭时的净增益。
- 另两条仓库审查 seed 分别限定于 `[VRFC 10-4982]` 的声明/语句语法类失败，以及 `[VRFC 10-9336]` 或 Fodex 静态门禁识别的 ANSI 端口体内重复声明。三条经验都要求候选归因、阶段、工具、版本、语言、RTL 构造和诊断码/稳定短语满足硬条件；环境、许可证、测试台或取消失败不能触发 RTL 修复。当前目录状态证明“已发布且可被后续快照检索”，不等于已证明真实题集正确率提升。

#### 2026-10-07 集中候选审查库

- **状态：当前工作树已实现并通过离线回归，真实题集候选质量待验证。** `agent.main` 在每次求解结束并解除本题 deadline 后调用 `agent.run.experience_review`，把运行内 `experience/candidates.json` 校验后汇总到仓库根目录 `experience-review/candidates.json`。直接 `run.sh`、模块 CLI、HTTP worker 和批量子进程共用该边界；`scripts.batch_eval` 在批次收尾再次幂等复核。目录不按题目分组，以 `kind=design_pattern|error_lesson` 区分类型，并作为候选审查记录纳入 Git；它不是活动求解的知识输入。
- 收集器复核候选结构、集合内容哈希、选择记录、尝试和 observation 引用；完整内容相同的候选使用内容哈希去重并追加 provenance。版本化 provenance 只保留运行 ID 和运行内相对路径，不提交本机运行根绝对路径。新增条目保持 `trust_state=candidate`、`review_status=pending`，单题或批次完成都不会绕过独立审核与晋升。
- 跨运行更新使用目录锁、原子替换和不可变历史快照；任一输入集合无效时不修改当前目录，收集结果写入失败时恢复原目录。单题立即收集、批次幂等复核、HTTP worker 和收集失败不擦除已发布答案均有聚焦回归；2026-10-07 完整软件回归为 397 项通过、9 项条件跳过，102 个模块边界检查和 28 份指南链接检查均无错。未运行真实题集、模型或 Vivado，不能据此声称候选有用或提升得分。
- 2026-10-07 另以自拟“向量按位与 + 标量逻辑与”题目执行一次真实 `agent.main` 控制流，外部模型和 Vivado 使用本地确定性桩。第 1 个候选以 `checks_passed` 完成，运行内提取 2 条 `design_pattern`，随后把统一目录从 revision 0 更新到 revision 1，两个条目均保持 `review_status=pending`；收集记录为 `experience-review/collection-results/2103a708802f0c07.json`。该演练证明入口到集中目录的接线，但未进行真实功能仿真、真实模型或真实 Vivado 验证，不能作为候选质量或官方等级证据。

### 5.3 有效性验证

*怎么确认这条技能真的有用，而不是碰巧。开关对照、样本量、结果差异。*

2026-10-04 在 Windows NT 10.0.26200、Python 3.11.9 上重新运行：

```text
python -X utf8 -B -m unittest tests.unit.test_context tests.unit.test_experience_catalog tests.unit.test_routing tests.unit.test_runtime.RuntimeTests tests.unit.test_runtime_skills tests.unit.test_selftest tests.unit.test_skill_switch tests.unit.test_agent_tools tests.integration.test_runtime_safety tests.contract.test_artifacts tests.contract.test_windows_bridge
```

结果：159 项，156 项通过，3 项 Linux/WSL 专用测试按条件跳过，退出码 0，耗时约 7.3 秒。除正常生成、失败后修复、阶段 Skill、严格经验目录、经验提取/发布和证据归档外，还覆盖 Skill 开/关与 `off / auto / generate` 自测模式的组合、关闭 Skill 后禁止知识读取/检索/提取、两种模式共用工具修复和发布门禁、启动后环境变量不改变当前运行，以及设计/错误指导的精简模型视图、最高排名前缀字符预算和完整归档保留。该结果主要使用模拟模型/工具验证程序控制流，另有本地 Vivado 2026.1 完成来源题独立穷举验证和发布后相似题验证；仍未执行真实题集的 `AGENT_SKILLS=on/off` 成绩对照，不能据此声称 Skill 带来正确率增益。

2026-10-07 在 Windows、Python 3.11.9 上从空错误目录执行 `python -X utf8 -B -m scripts.closeout run`：375 项测试结果为 OK，22 项平台或真实 Vivado 条件测试明确跳过，开发事故审计为 0，随后错误种子同步返回 `published`；再次执行同一 closeout 仍为 OK，并返回 `no_change`。另有 30 项聚焦回归覆盖匹配、幂等、同 ID 冲突、测试失败和事故审计失败时不写目录。该结果证明软件门禁与发布机制，不代表每次 closeout 都调用真实 Vivado，也不证明错误经验改善了模型修复率。

2026-10-07 在 Linux、Python 3.10.12 上对扩展后的双清单入口执行
`python3 -B -m scripts.closeout run`：385 项测试结果为 OK，9 项真实 Vivado 或平台条件测试明确跳过，开发事故审计为 0，design/error 同步返回 `no_change`。聚焦回归同时覆盖双类型发布、任一类型冲突时零写入、提交中途失败时恢复两个目录和历史指针、以及重复运行幂等。该结果只证明已审查清单的事务发布和软件控制流；默认 design manifest 为空，也未调用真实模型或 Vivado。

*说明：技能包不必涉及大模型。确定性的校验脚本与结构化的踩坑清单同样计分，标准在于
他人能否复用。*

---

## 6. 实测结果

### 6.1 测试环境

已保留的三类证据：

- **上下文测量与 P1 压缩回归（2026-10-04）：** WSL2 Linux 6.6.87.2、Python 3.10.12；完整软件回归 287 项通过、9 项环境相关测试跳过，边界、文档链接和 coding-agent Skill 同步检查通过。历史固定夹具为 1126 字符/1128 UTF-8 字节；P1 固定结构样例的相关片段由 1671 字符降至 532 字符（减少 68.2%）。两组数字都只证明结构、测量与归档链，不代表真实模型或题集效果。
- **本轮软件回归（2026-10-04）：** Windows NT 10.0.26200，Python 3.11.9；159 项中 156 项通过、3 项平台跳过。来源题独立穷举验证和发布后相似题另行调用真实 Vivado 2026.1；模型传输使用固定、可审计响应端点，不代表真实模型效果。
- **错误种子 closeout 回归（2026-10-07）：** Windows、Python 3.11.9；两次完整运行均为 375 项 OK、22 项条件跳过，事故审计均为 0；首次从空目录发布一条受限语法种子，第二次幂等返回 `no_change`。未调用付费模型，普通回归未启用真实 Vivado。
- **双类型种子 closeout 回归（2026-10-07）：** Linux、Python 3.10.12；385 项 OK、9 项条件跳过，事故审计为 0，既有目录返回 `no_change`；聚焦测试覆盖 design/error 联合预检、跨目录回滚和幂等。默认 design manifest 为空，未调用真实模型或 Vivado。
- **项目历史真实工具验证（2026-09-29）：** Windows Python 3.14.3、Vivado 2026.1，演示器件因本机安装情况使用 `xczu3eg-sbva484-1-e`；35 项中 34 项通过、1 项 Linux 专属测试跳过，5 项真实 Vivado 用例均执行。证据与命令见 `docs/migration-plan.md`，不代表官方题集 L2/L3。

- **数据集：** [VerilogEval v2 / 其他题集，题量]
- **采样次数：** [每题生成次数]
- **硬件：** [GPU 型号与显存]
- **判定：** 本仓库 `selftest/`，Vivado 2026.1，`xczu3eg-sbva484-1-e`，5 ns

### 6.2 分级结果：方案与基线对比

**待验证：** 尚无完整官方/等价题集的 Agent 与原样 baseline 同配置对照结果，因此下面的方案题数、基线题数和增益不得填写。`scripts.batch_eval` 已实现分开启动、采集退出状态、真实 token、上下文分段用量和运行配置的评测框架，但框架存在不等于已经获得成绩。

分级递进：`L1 可编译 → L2 仿真通过 → L3 可综合`

| 级别               | 方案题数 | 基线题数 | 系数 |
| ------------------ | -------: | -------: | ---: |
| L0 未通过          |          |          |    0 |
| L1 可编译          |          |          |  0.2 |
| L2 仿真通过        |          |          |  0.7 |
| L3 可综合          |          |          |  1.0 |
| **题集得分** |          |          |      |

```
增益 = 方案题集得分 / 基线题集得分 = [倍数]
```

*基线由赛事方的 `baseline.py` 产出，不得修改。没有可运行的基线，增益项 40 分不得分。*

### 6.3 pass@1 与 pass@5

**待验证：** 尚未按固定模型、采样参数、题集和 Vivado 判定重复运行，当前不能计算 pass@1/pass@5。

| 指标   | 方案 | 基线 |
| ------ | ---: | ---: |
| pass@1 | [值] | [值] |
| pass@5 | [值] | [值] |

*两者的差值反映方案的稳定性。差值大说明方案对采样运气的依赖高，值得在 6.5 里分析。*

### 6.4 墙钟

**待验证：** 运行时能记录每次模型/工具调用、实际提示词字符/字节和总耗时，服务也执行单题 deadline，但尚无完整题集的平均、最长和总墙钟统计。

| 项           | 数值   |
| ------------ | ------ |
| 单题平均     | [秒]   |
| 单题最长     | [秒]   |
| 全题集总时长 | [时长] |
| 测量所用硬件 | [型号] |

### 6.5 结果分析

**增益的来源：** *方案相对裸跑多出来的分，具体是哪一环带来的？是自我验证把 L2 提到了
更高一级，还是技能包消除了某一类固定错误？*

[填写]

当前只能确认控制流和证据门禁按设计工作，不能把单元测试通过解释为比赛增益。需要用同一模型、同一题集和同一判定器分别运行 Agent 与未经修改的 `baseline.py`，再把修复轮次、工具成本和最终等级关联起来。

#### 2026-10-09 Qwen3-14B 四题复位 Skill 消融

- **状态：真实模型调用与严格对照合同已验证，源码审计为初步判断，官方等级待验证。** 使用 DashScope 北京通用端点的 `qwen3-14b`，固定非流式、非思考、`temperature=0`、`top_p=1`、一轮生成和关闭自测；四道冻结题分别覆盖同步低有效、同步高有效、异步低有效和异步高有效复位。`scripts.batch_eval --strict-experiment` 判定两组 `status=comparable`，题面、接口、模型、预算、Agent、runner 和验证配置均未漂移，唯一实验变量为 `AGENT_SKILLS=off/on`。
- 冻结的本地源码审计 rubric 每题 100 分：Skill off 为 372.5/400（均分 93.125），Skill on 为 390/400（均分 97.5），差值 17.5 分（均分 +4.375 个百分点）。但复位事件与复位值两项双方均为 140/140，说明本样本没有观测到复位正确率增益；总分差来自 Skill on 在同步饱和累加器中使用 9 位和保留进位，而 off 的 8 位加法在比较前截断。两组还共同把异步低有效倒计数器的 `done_pulse` 错写为每次递减都置位，而非只在 1→0 时置位。
- 两组各 4 份候选都被模型正常返回并通过保守静态接口门禁，无 API、格式或超时失败。Skill off/on 分别使用输入 token 2428/3962、输出 token 1140/1254，模型耗时 31.782/33.859 秒，墙钟 32.86/34.93 秒。由于机器没有可用的 Vivado 2026.1，8 份候选均在 `verification_unavailable` 后安全发布空结果，官方 L1/L2/L3 保持 `null`；上述分数不能写入 6.2 的官方分级表，也不能与原样 `baseline.py` 计算比赛增益。
- 可复现入口为 `scripts/run_qwen3_skill_ablation.ps1`，冻结题面、接口、rubric、实验合同和候选归档均写入源码树外的唯一临时目录；本次脱敏证据目录标识为 `Fodex-Reset-Ablation-eb223d650a334ed09f5dcfbb669d4043`。脚本通过 `scripts/configure_dashscope_qwen3.ps1` 的本地安全输入获取 Key，凭据未写入运行归档或报告。

#### 2026-10-10 Qwen3-14B 算术与终值脉冲优化复测

- **状态：真实模型调用、严格对照合同与源码审计已验证，官方等级待验证。** 沿用同一四题冻结题集、`qwen3-14b`、非思考、`temperature=0`、单轮生成和关闭自测。优化后的 Skill off/on 源码审计分别为 372.5/400 与 400/400，差值 27.5 分（均分 +6.875 个百分点）；同步饱和累加器为 82.5→100，异步低有效倒计数器为 90→100，另外两题均保持 100。上一轮 Skill-on 倒计数器仍为 90，本轮候选已改为按旧值 `count == 1` 置位，说明具体规则补强在这个单样本上消除了已观测错误。
- 静态门禁对 Skill off 的同宽饱和加法和每次递减置位各拒绝一次，Skill on 四题全部静态通过；两类命中分别保留 `FODEX-STATIC-ARITH-WIDTH-001` 和 `FODEX-STATIC-COUNTER-PULSE-001`。Skill off/on 的输入 token 为 2428/5368、输出 token 为 1134/1280、模型耗时为 33.704/33.377 秒、墙钟为 34.81/34.64 秒。本次单样本没有观测到耗时增加，但输入上下文增加 2940 token，不能外推为普遍时延收益。
- 脚本仍固定 `AGENT_ALLOW_UNVERIFIED=off` 并指向不可用的 Vivado 2026.1 路径，因此 8 个运行均为 `published_empty`，编译、仿真、综合及官方 L1/L2/L3 未建立；人工源码审计 100 分不会替代 `selected_verified=true`。Skill off 明确禁用经验阶段，Skill on 也因空发布直接跳过提取；隔离审查目录最终发现 0 条经验候选。这证明候选 RTL 与候选经验的证据门槛不同，也说明本实验不能自动沉淀经验。脱敏证据目录标识为 `Fodex-Skill-Ablation-Counter-64a2ae62c6c549fd807ca2ff69484a95`。

#### 2026-10-11 硅基流动四题 Skill 消融与独立 Vivado 量化

- **状态：真实模型、严格单变量合同、本地 Rubric 和独立 Vivado 全流程已验证；非官方成绩。** 使用硅基流动 OpenAI-compatible 接口的 `Qwen/Qwen3-14B`，固定 temperature 0、top-p 1、thinking 关闭、每题一轮和 2048 输出 Token。四题覆盖同步/异步、高/低有效复位、双向模 10 计数、饱和加减、可重载减计数及移位 valid；比较器给出 `status=comparable`，唯一预期变量为 `skill_toggle`。
- **本地 Rubric 分（非官方）：** Skill off 为 350/400（87.5%），Skill on 为 400/400（100%），提升 50 分、12.5 个百分点。逐题为 off `100/60/90/100`、on `100/100/100/100`。严格工程门禁（预检、编译、细化、带 `FODEX_TB_PASS` 的行为仿真和综合必须全部通过）为 200/400→400/400，即全流程通过率 2/4→4/4。
- Skill off 的饱和累加器既缺少关闭 `always_ff` 的 `end`（`VRFC 10-4982`），又在加法比较前丢失进位；异步减计数器则在 2→1 时错误拉高 `done_pulse`。Skill on 四题均通过相同独立 testbench 和 Vivado 2026.1、`xczu3eg-sbva484-1-e` 全流程。每个 arm 的裁判合计 3391 个检查点；无效候选和 API 失败均为 0。
- Skill on 相比 off 增加输入 Token 2940（+121.1%）、输出 Token 189（+19.1%）、模型耗时 26.125 秒（+99.2%）；按全流程通过题归一化，输入 Token 为 1214→1342（+10.5%）。首轮并发 Vivado 预检的 `Common 17-354` 属于环境并发问题，排除后对同一候选串行重跑；异步复位 testbench 只修正释放刺激时序，并以同一 SHA-256 同时重跑两组。原始 Agent 生成阶段故意令 Vivado 不可用且禁止未验证发布，所以官方等级仍为 `null`；本地 Rubric 和独立裁判不得写成官方 L1/L2/L3。脱敏证据目录标识为 `Fodex-Skill-Ablation-Suite-SiliconFlow-20261011-d3fd6897`。

#### 2026-10-12 三题集十二题 Skill 消融

- **状态：真实模型、严格单变量合同和本地源码 Rubric 已验证；一题受本地模拟器能力限制排除，官方等级未建立。** 使用硅基流动 `Qwen/Qwen3-14B`，固定非流式、非思考和其余输入/控制，只切换 `AGENT_SKILLS=off/on`。十二题分布于三组状态型任务；其中一题合法 SystemVerilog `inside` 语法不受本机 Icarus Verilog 11.0 支持，且没有第二模拟器，因此两组共同排除。其余 11 题的比较合同为 `status=comparable`。
- **本地 Rubric 分（非官方）：** Skill off 为 830/1100（75.45%，8/11 满分），Skill on 为 1100/1100（100%，11/11 满分），提升 270 分、24.55 个百分点和 3 道满分题。Skill off 的三项主要失分分别为异步复位输出出现 X、序列检测器在前缀 `101` 过早匹配、重试控制器公开 `busy/count` 滞后一拍且存在多驱动；Skill on 的可比题均达到冻结 rubric 满分。
- Skill off/on 的模型调用数为 19/14，输入 Token 为 16925/20072，输出 Token 为 7055/4286，总 Token 为 23980/24358；模型耗时为 164.769/110.031 秒，墙钟为 170.06/115.43 秒，修复轮次为 5/2，重复候选为 1/0。两组都没有 API、批超时或格式失败；由于 Agent 运行故意使用不可用 Vivado 且禁止未验证发布，12 个运行均安全空发布，官方 L1/L2/L3 仍为空。脱敏证据目录标识为 `Fodex-MultiSet-Ablation-20261012-467247299ff94282b9f6f32d9c7313a3`。

#### 2026-10-12 全新九题复测

- **状态：全新冻结题集上的真实模型与本地 Rubric 已验证，官方等级未建立。** 九题继续使用相同硅基流动模型和 Skill 单变量合同。Skill off 有一题因 2048 输出 Token 上限未形成候选，因此全体可评分结果为 520/800、5 题满分；Skill on 九题均形成候选，结果为 720/900、7 题满分。只比较双方都有候选的八题时，Skill off/on 为 520/800→620/800，提升 100 分和 12.5 个百分点；候选可用率为 8/9→9/9。
- 两组共同在两题上仅得 10 分，说明当前专项指导没有消除全部状态型缺陷；同时 Skill on 的成本显著更高：模型调用 10→15、输入 Token 6543→26034、输出 Token 6463→8507、总 Token 13006→34541、模型耗时 184.86→221.00 秒、墙钟 187.61→224.36 秒。该结果证明样本内质量与可用率改善伴随成本上升，不能外推为普遍收益。脱敏证据目录标识为 `Fodex-Novel-MultiSet-20261012-7e7d6ca88a0140c6b413c83b2980f5da`。

**稳定性：** *pass@5 与 pass@1 的差值说明了什么？*

#### 2026-10-17 补录：2026-10-16 冻结 30 题真实 Vivado 对照 r7

- **状态：本地等价判题完成，非赛事官方成绩。** `Fodex-Fullscore-Comparison-20261016-v2-r7` 的 `completion.json` 与 `verification-summary.json` 均为 complete。30 道自拟/整理题在两臂前冻结，参考与测试台全部先达到 L3；固定 SiliconFlow `Qwen/Qwen3-14B`、非流式/非思考、temperature=0、top_p=1、最多 4 轮、4096 输出 token、720 秒单题预算、自测关闭，原生 Vivado 2026.1、器件 `xczu3eg-sbva484-1-e`。两臂合同仅 Skill mode 与合同自身哈希不同。
- 按 L0/L1/L2/L3 的 0/0.2/0.7/1.0 系数折算：off 为 **21.6/30**（均值 0.72；20 L3、8 L1、2 L0），on 为 **30/30**（均值 1；30 L3），差值 **8.4 分**；两臂各 30 题，无排除、无未知。每题每臂一次有界 solve，内部修复仍计为同一 pass@1；没有 pass@5 样本。未运行原样官方 baseline，官方增益仍为空，第 6.2 节方案/官方基线表不据此填写。
- 60 个 arm/task 对共保留 62 份实际工具执行记录；静态失败而未进入运行时 Vivado 的候选由维护入口补验原归档源码，不重新调用模型、不替换空发布结果或提升分数。独立裁判检查 120 个首版/最终阶段身份和 574 个产物引用，L3 仿真至少 2050 个检查点；逐题结果见第 12.2 节。
- 真实模型调用 off/on 为 53/43 次，输入 token 40382/74908、输出 15744/11893，缺失用量均为 0；批次墙钟 1904.5/3090.25 秒，不含后续独立判题。调用减少但输入及墙钟增加，不能称为普遍成本下降；实际账单未知。
- 历史真实工具 closeout：`python -B -m scripts.closeout run --require-vivado --no-runtime-experience-sync`，1166 项中 1145 通过、21 跳过。2026-10-17 提交前另运行关闭实时 Vivado 的 `python -B -m scripts.closeout run --no-runtime-experience-sync`，1166 项中 1121 通过、45 条条件跳过，故障审计 resolved=10、expected_fault_injection=73、pending=0；155 模块边界、30 指南链接及 11 coding Skill 同步检查通过。后一轮只证明软件回归，不能当成新模型或新 Vivado 实验。
- 本题集曾用于分析失分并修订指导，不是未见保留集；其中序列包含明确 `1011` 合同的完整教学模板。30/30 只对这套冻结题集与配置成立，不证明对未见任务、其他模型或最终离线部署的泛化。

#### 2026-10-21 全新 30 题：远端 27B 完整对照与服务混杂

- **状态：60 条记录的本地等效判题和哈希审计完成，服务可用性混杂明显，非官方成绩。** 题集在首次调用前新生成并冻结，含 12 道组合题、18 道时序题及 34733 组独立数值向量，30 份参考/夹具先通过 L3 门禁。更换 Key 后重开完整 off→on 两臂，不复用旧候选、不单补失败题；问题沿用同一冻结新题集，不是再次挑题。
- 求解源码固定为 main `8cfc73b0d2836123e08cfe687afa8b0f4a5a5ba5`，运行时实现哈希为 `0c88366f76afa2377ced9ef09869cd0a5ddd9c628c589f6c98504e08e3b46cee`；仅补 tokenizer 的 `Qwen/Qwen3.8-27B` 名称白名单，求解器与运行时 Skill 未改。使用 SiliconFlow `/v1` 的 `Qwen/Qwen3.8-27B`，stream/thinking 开启、reasoning_effort=medium、temperature=0、top_p=1，不发送 top_k/min_p/thinking_budget；每题 900 秒、最多 3 轮、输出天花板 16384 token，实际额度按冻结预算缩减。判题与收集入口另有冻结哈希，不能把实验评测器等同于未修改的 main 全部文件。
- 按 0/0.2/0.7/1.0 系数计，off 为 **10.0/30**（均值 0.3333；10 L3、20 L0），on 为 **19.4/30**（均值 0.6467；19 L3、2 L1、9 L0），初版/最终分相同；两臂各计入 30 题，排除和未知均为 0。观察分差为 **+9.4**，但 off/on 分别出现 **19/1 次 HTTP 503**，另有超时/流中断，不能解释为纯 Skill 增益。合同的 `comparable` 只证明冻结输入和控制匹配，不消除时间上的服务干扰。
- 29 条无 RTL 的 API/生成失败按已确认的最小例外保留为 L0，故障、终止与空输出证据均哈希绑定，明确标注 Vivado 未执行，不从分母移除；31 条有 RTL 的记录均有真实 Vivado 2026.1 证据，目标为 `xczu3eg-sbva484-1-e`。每题一次有界求解计 pass@1，未采样 pass@5，也未调用原样官方 baseline，官方增益仍为空。独立数值夹具的判题不代表赛事服务器给分。
- 模型调用 off/on 为 30/31 次，另有一次独立、不计分的就绪请求。已知输入 token 为 8511/37130、输出为 34454/122931；20/9 次请求缺少 usage，总 token 和费用未知。求解阶段墙钟为 2487.99/8703.41 秒，快速 503 会压低 off 耗时，不据此比较纯 Skill 效率。
- 软件检查单列：本轮定向命令 `python -B -m unittest tests.unit.test_token_count tests.unit.test_warning_review tests.integration.test_runtime_safety.ToolFailureRepairTests` 为 24 项通过；完整回归复用同一固定源码的上一轮记录，共 1204 项、1 个失败、2 个错误、108 项跳过，本轮未重跑全套。计分审计完成不表示软件回归全绿。逐题系数、配置、功能失败及证据入口见外部归档 `main30-rerun-20261021-d5b2bcb8/comparison-report.zh-CN.md`。

#### 2026-10-24 hard30重测：代码复原不等于服务复现

- **状态：本地等价判题与60条源码/证据绑定核验完成，非正式比赛成绩。** 同一冻结30题在硅基流动历史轮为Off18.0/On22.1；回退快照在阿里云北京qwen3.8-27b重测为Off15.4/On16.4，L3分别12/13，无排除。重测source191项中190项与历史相同，唯一隔离适配是manifest不再发送reasoning_effort，仍请求thinking_budget4096；题目、参考与82项评测源码一致。服务与推理控制有差异，不把跨轮下降全部归因于Skill或供应商质量。
- 本轮On的17道L1均有独立功能失配，其中16道在求解时为checks_passed且明确function_unverified；53次On模型调用均正常结束。Off第18题连接失败、无候选，按已批准例外计L0，明确未执行Vivado。该结果说明DUT-only通过不能替代行为验收，独立裁判在求解后发现错误不会自动回流修复。
- 保留完整逐题报告、冻结参数与原生证据的外部归档标识为`hard30-repeat-20261024-45b7bfda`。未运行官方baseline或pass@5，官方gain和完整费用未知；这不是随后动态预算/行号反馈整合版本的成绩，也不保证历史22.1可重现。

#### 2026-10-27 中等30题优化及新题集验证

- **状态：set_11发现/同源确认轮已完成；set_12两组主计分已完成，完整错误说明、初稿诊断和综合异常复核尚在收尾。非赛事官方成绩。** 使用阿里云北京 `qwen3.8-27b`、stream/thinking开启、temperature=0、top_p=1、32768上下文、动态思考上限16384、900秒/题、最多3次响应；每题每组一次有界求解计pass@1，未采样pass@5。独立参考及数值向量仅留在裁判侧，求解期仍为DUT-only。未运行官方baseline，官方gain未知。

| 轮次 | Off/30 | On/30 | 相对Off变化 |
| --- | ---: | ---: | ---: |
| set_11原始拆分版 | 22.6 | 22.0 | -2.6549% |
| set_11优化第一版 | 23.6 | 23.4 | -0.8475% |
| set_11优化第二版 | 23.1 | 23.6 | +2.1645% |
| set_11第三版发现轮 | 23.4 | 26.2 | +11.9658% |
| set_11第三版同源确认轮 | 21.5 | 25.2 | +17.2093% |
| set_12新题集、同第三版运行时 | 25.4 | 26.8 | +5.5118% |

- set_11用于失分分析和优化；同源重复结果仍有波动，不能只挑最好轮次。set_12在两组调用前冻结30个新题目实例，含6类各5题、25个基础家族，新增4种上轮未用家族；题面和去注释/空白参考源码均与旧题库去重，但复用题目工厂，不声称全部属于新算法或难度已经模型标定。参考共43735个样本通过，90/90个三类错误变体被功能夹具拒绝；这是有限覆盖，不是形式证明。
- set_12 Off为23L3、2L2、5L1，On为26L3、4L1，两组均30题计分、无排除或未知。按0/0.2/0.7/1系数，均值分别0.8467/0.8933，总分增加1.4，**有正收益但未达到相对10%**。功能通过数25→26；5题系数上升、2题下降、23题持平。Off两道L2均功能通过，但独立综合只有通用Common17-69，原因尚未知；0.6分差与综合结果有关，不能全归为功能提升，也不把未知原因当作环境排除。
- 两组各41次实际请求，用量无缺失；输入token56840→107910，输出279259→299044（其中思考243386→261496已包含在输出中，不能重复相加）；Agent时间合计6880.391→6675.751秒，不包含事后诊断。On的41次请求共221份投影领域正文全部完整送达；完整送达不证明选择覆盖无缺口。源码204项与接受的第三版快照一致，37份评测辅助脚本保持冻结，密钥启动器已退出并清除进程凭据。
- 主计分证据为外部归档 `fodex_test/test/039-new12-off/data/analysis/{off-score,on-score}.json`，逐题系数见第12.2节；set_11完整记录位于 `035-opt3-off`/`036-opt3-on` 和 `037-opt3-confirm-off`/`038-opt3-confirm-on`。新旧总分来自不同题目，不能直接作因果比较；本轮没有因新题收益未达10%而改题、挑样本或续调Skill。

[填写]

---

## 7. 复现说明

当前仓库复现边界：`run.sh` 已连接 `agent.main`，`run_baseline.sh` 原样调用官方 `baseline.py`；`Dockerfile`、`manifest.json`、`model/MODEL.md` 与 `serve/` 已声明并接通锁定的 GGUF/llama.cpp ROCm 部署和异步 HTTP 服务。2026-10-19 本次同步只验证了软件合同，没有实际构建容器、下载/校验模型权重或启动 GPU 推理服务，因此仍不能把当前机器上的合并回归写成完整部署复现。

### 7.1 构建

```bash
[完整的构建命令]
```

### 7.2 启动推理服务

```bash
[serve/ 下脚本的调用方式与所需环境变量]
```

### 7.3 单题运行与基线运行

```bash
./run.sh <input_dir> <output_dir>            # 产出 solution.v
./run_baseline.sh <input_dir> <output_dir>   # 基线，同一推理服务
```

Agent 可直接使用 manifest 的本地 llama.cpp 默认值，或显式配置 `MODEL_NAME/LLM_MODEL` 与可达的 `LLM_BASE_URL`；真实验证还需选择 `FODEX_VIVADO_BACKEND=native|windows` 及相应 Vivado 路径。`AGENT_SKILLS=on/off` 控制运行时 Skill 与经验，并需重新启动一次运行才改变冻结快照；旧 `AGENT_SELFTEST` 已无效。`AGENT_CONTEXT_CHARS`、`AGENT_CONTEXT_TOKENS` 与 `AGENT_MODEL_CONTEXT_TOKENS` 分别约束字符、保守输入估计和实际模型窗口，输出额度还按阶段 deadline、本题实测速率（初始50 tokens/s）与输入余量收缩。只检查无网络合同可设置 `LLM_BACKEND=mock`，但该模式故意不生成 RTL。

### 7.4 验证复现

- 环境自检通过：[ ] 是 [ ] 否
- 参考实现判到满级（`--reference`）：[ ] 是 [ ] 否
- 报告中的分级结果可复现：[ ] 是 [ ] 否

历史软件回归与第 6 节外部实验保留各自命令和哈希；当前比赛入口本身不运行自测台。官方分级结果尚不存在，因此不能把 DUT-only 或独立本地裁判结果勾选为官方“可复现”。

### 7.5 已知的环境依赖

*断网沙箱中运行所需的一切都必须打进镜像。列出容易遗漏的项：权重路径、缓存目录、
临时目录（注意工程文件不要落在网络存储上）、需要显式关闭的算子库等。*

- 模型服务：默认从 manifest 读取 Qwen3.8-27B Q4_K_M、权重身份、本地路径和 llama.cpp 参数；迁移机器后必须重新校验 17 GB 权重 SHA-256，并通过 `LLM_BASE_URL`、`MODEL_NAME/LLM_MODEL` 或显式 manifest 覆盖保持 Agent/基线一致。
- 服务鉴权与健康：`FPGACHINA_TOKEN`，以及部署监控写入的新鲜 GPU 遥测文件；token 不传给 worker 环境。
- Vivado 原生后端：`FODEX_VIVADO_ROOT` 或同一安装的 `vivado/xvlog/xelab/xsim` 在 `PATH`，目标器件和版本由 `FODEX_TARGET_PART`、`FODEX_REQUIRED_VIVADO_VERSION` 冻结。
- WSL→Windows 后端：`FODEX_VIVADO_BACKEND=windows`、`FODEX_WINDOWS_PYTHON`、`FODEX_WINDOWS_VIVADO_ROOT`，并要求 WSL 互操作和 Windows Job Object 可用。
- EDA 工作目录使用本地磁盘，通过 `EDA_TMP` 或请求私有临时目录提供；Vivado 产物和运行归档不得写入源码目录。
- 当前 Dockerfile 已固定基础镜像 digest、二进制 Python 依赖和运行文件白名单，权重以只读挂载提供；本地隔离打包检查已通过，但真实镜像构建、GPU 容器与 Vivado 容器验收仍未完成。

---

## 8. 失败分析

**本节是工程质量项的评定重点。**

### 8.1 仍然做不出来的题目类型

| 题目类型 | 卡在哪一级 | 原因判断 |
| -------- | ---------- | -------- |
| 模型无法生成完整 module 或输出被截断 | L0 | 提取器拒绝残缺代码；当前只在额度内重新生成，最终可能发布空结果 |
| 候选能编译综合但行为不符合题意 | L1，无法据 DUT-only 结果证明 L2/L3 | 当前比赛路径不运行参考 testbench；Slang、静态窄门禁与综合只能发现部分结构/工具错误，复杂功能缺陷仍可能漏过 |
| 依赖 include、外部存储初始化、IP 或自定义库的设计 | L0/L1 | 当前验证 API 只接受独立 `.v/.sv` 与 `.xdc`，缺少依赖清单机制 |
| 需要真实板级约束、实现后时序或硬件行为确认 | L3 之后不可判定 | 当前只到行为仿真和综合，不执行实现、位流和上板 |

*「卡在哪一级」用分级表述。「原因判断」要具体到机制：是模型写不对同步复位的优先级，还是上下文放不下题面里的时序描述，还是重试策略在某类错误上会震荡。*

### 8.2 尝试过但无效的改进

| 尝试的做法 | 预期效果 | 实际结果 | 为什么无效 |
| ---------- | -------- | -------- | ---------- |
| 单纯增加模型输出 token（历史基线 Prob057） | 避免输出为空 | 8192 与 16000 token 都以 `finish_reason=length`、`content=None` 结束 | 模型把预算继续用于思考，问题不是简单的 token 上限不足；证据在官方 `baseline.py` 注释 |
| 直接让旧 `verified` 经验进入新检索流程 | 立即复用 8 条历史经验 | 旧目录阶段全部被信任门禁排除，随后已从运行时目录删除 | 旧记录没有完成新策略要求的 `promoted` 审核；放宽状态会绕过证据、适用性与冲突检查 |
| 工具/环境失败后继续修改 RTL | 希望靠下一轮恢复 | 设计上被修复门禁阻止 | 许可证、环境和取消问题不属于候选代码，继续改 RTL 会浪费 deadline 并污染失败归因 |

*这一栏对后来者的价值高于成功案例。已知无效的路径能让别人少走弯路。*

#### 2026-10-27 新题失分与收益边界

- set_12 Off已只读确认五类功能错误：FIFO读指针未初始化（m12p012）、乱序缓冲槽复用未清completed（013）、负数零扩展后求幅值（021）、开方算法混用完整平方和剩余量（023）、负累加值使用逻辑右移（025）。原候选和原始L1保留，没有把手工建议当成已复验修复或共享经验。
- On使012/023/025从L1到L3，但006/029从L3退到L1，013/021仍为L1。On四道错误的完整根因说明尚未完成；不能只展示提升题或用较少的失配样本数提升等级。当前DUT-only工具反馈不提供独立功能反例，因此checks_passed仍可能留下这些缺陷。
- 新题相对收益从已调题集确认轮17.21%缩至5.51%，且Off本身成绩和工具结果也变化。继续需要独立任务分布、重复对照及未知综合结果的保留复核；不能把一次新题正分差或两个已调题集轮次当作稳定达到10%的证明。

### 8.3 方案的边界

#### 2026-10-27 Vivado 内部数据库异常的有界恢复

- **状态：故障分类与有界恢复已有离线软件证据；工具内部根因未确认。** 仅在综合阶段同时出现原生 `[Timing 38-244]` 包装与 `[Common 17-49] Internal Data Exception: HDDMProto::readMessage failed` 时，验证器将该记录归于环境内部异常。求解器沿既有预算和清理门禁对相同源码最多重试一次，保留首次失败与独立重试归档，不向模型发起 RTL 修复或检索错误经验；预算不足或清理失败时停止。
- 若同一日志另有明确的候选源码错误，该错误仍进入原有修复路径，不被环境异常掩盖；相似消息、其他编号或错误阶段继续保持未知。实现与证据为 `agent/tools/vivado/candidate.py`、`tests/fixtures/vivado_feedback/internal_data_exception.json` 和 `tests/integration/test_runtime_safety.py`。夹具回放不等于本轮触发过真实 Vivado 异常，也不建立功能正确性或比赛等级。

#### 2026-10-17 补录：零限值进度与工具异常恢复

- **状态：已保留失败并验证有界修复/恢复。** t30 曾在运行中的 live limit 变为零时把 elapsed 清零，违反完成后保留进度。核心检查仅拒绝明确 busy/零限值终止分支中可证明的清零；反馈区分 ack/零限值保持与非零完成沿发布 elapsed+1。重复候选重构还须重新核对原题同步/异步复位、优先级和终止更新，不能修掉影子状态却引入复位边沿错误。正反例在 `tests/unit/test_rtl_zero_timeout_retention.py` 和独立真实工具控制中保留。
- r7 第一次判题的 on/t14 仿真已通过 2050 检查，但综合进程以 `0xC0000005` 退出，on 当时为 29.7/30。原失败日志与七份首轮汇总原样归档；对两臂统一执行一次 `--retry-non-l3`，不修改候选、参考、测试台、器件、版本或评分，也不重采样模型，只有 on/t14 最终从 L2 变为 L3。恢复后的 30/30 有新全流程证据，原失败没有被覆盖为成功；工具崩溃的内在根因仍未确认。
- 题集开发中曾发现随机生成器在每个输入调用都重新传 seed，导致输入不变；当前只初始化一次随机流，并穷举小输入空间，使用恒零 XOR 与二进制 BCD 等错误变体检验裁判拒绝能力。旧刺激版本的结果不能与 v2 混为同一受控实验；本轮 r7 前已经重新冻结并验证全部 30 个 fixture。

#### 2026-10-21 远端 27B：候选功能失败与 API 故障分开保留

- **状态：失败已观测，具体根因与修复尚未验证。** 新 30 题的 on/n17（两级有符号仿射运算）独立仿真 2523 次检查中有 1784 处不匹配；on/n26（可重启半字节包）2595 次检查中有 1987 处不匹配，两题均保留为 L1=0.2。这是有 RTL 的功能失败，不归因于 HTTP 503，也没有通过人工修改候选、弱化断言或提升等级掩盖。
- 同轮 29 条无候选失败明确记录未执行 Vivado；服务故障不能冒充 RTL 编译失败。有候选的 DUT-only 检查通过也不证明功能正确，仍需独立夹具。没有经过根因确认、修复和完整复验的失败，不进入已晋升经验目录。

*在什么条件下这套方案会失效？换一个题目分布、换一个模型、换一个显存预算，哪一部分
最先崩掉？*

#### 2026-10-07 主干同步：服务与模型边界的已修复故障

- HTTP 在鉴权、路径、内容类型或请求大小门禁提前拒绝时，未读请求体曾可导致 Windows 客户端收到连接重置而不是预期 JSON 错误。主干现在先发送响应并半关闭写端，再以 64 KiB/0.1 秒双上限清理未读数据；正常解题请求不走该延时路径。
- 轨迹脱敏原先只替换原始字面量，可漏掉 JSON 转义后的 Windows 路径以及含引号、反斜杠或中文的凭据。当前会同时遮蔽原文、JSON 转义和 ASCII 转义形式，并检查返回轨迹仍是可解析 JSON。
- OpenAI 兼容客户端原先会让分块 HTTP 响应截断的 `IncompleteRead` 越过统一 `ModelError` 边界，且 `usage or {}` 会把错误的假值容器当成用量缺失。现在截断响应归入不泄露正文的传输错误、仍不隐式重试；只有缺失或 `null` 的用量保持未知，其他非对象值按协议错误拒绝。Windows worker 也显式按 UTF-8 读取其协议文件。
- 这批故障修复的保留记录为：Windows 软件回归 371 项中 349 通过、22 跳过；WSL 为 362 通过、9 跳过。WSL 仍有 1 条历史启动取消事件保持 `pending`，因此当时事件审计并未通过；两组检查使用假模型/本地 HTTP 和假工具，未调用真实模型或 Vivado。实现与证据分别可追溯到 `4d4d922`、`69e6eaf`、`d3207a2`、`1e35770`、`bdd4539` 及对应测试。

- 当前题目拆解主要依靠确定性文本提取，复杂波形/表格语义的完整解析能力仍有限。
- 设计正式经验库当前有五条经审核晋升的条目，包含初始两条、接受事件终值更新及新增流水线/回滚经验；错误目录保留五条，覆盖受限声明/语句语法、ANSI 端口重复声明、过程赋值 net 目标，以及 Slang 的非法负数字面量与缺失结构结束关键字，具体匹配范围见第 5.2 节。源码、回归和审查记录支持加载、硬条件匹配及门禁发布，不建立这些经验在正式题集上的独立增益结论。
- 当前比赛运行时只有 DUT-only 验证；底层开发完整流程可显式接收 testbench/XDC，但不能据此宣称比赛求解具备功能或时序验证。
- 已用远端 Qwen3-14B 完成早期消融，并于 2026-10-21 增加远端 Qwen3.8-27B 的完整 30 题对照；后者受 API 服务可用性混杂。当前打包方案为 Qwen3.8-27B Q4_K_M 与 llama.cpp，目标容器内的完整题集和官方评分仍未完成，远端服务结果不能代表最终量化权重/GPU/镜像环境。
- 后续十二题和全新九题消融扩大了状态型任务覆盖，但主要裁判仍是冻结的本地源码 rubric；十二题中的一题还因 Icarus Verilog 11.0 不支持合法 `inside` 语法而排除。新增静态门禁只识别受测试覆盖的窄源码形态，复杂别名、嵌套控制、参数化存储结构和等价但不同写法仍可能漏检；这些实验不能替代真实 Vivado、参考 testbench 或官方评分。
- Windows 桥接依赖 WSL 互操作、Windows Python 和本地 Vivado；原生 Linux Vivado 仅做过选择逻辑测试，未有实机记录。
- 经验晋升已有独立存储发布入口；全量 closeout 能把源码库中分别登记、预先审查的受限 design/error seeds 作为一次可回滚事务同步，但尚无自动设计质量/因果审核、普通 candidate 晋升或重复经验语义合并。运行内候选仍不能自动改变后续知识库；跨目录事务也不宣称进程强制终止时具备文件系统级原子性。

---

## 9. 创新点总结

*与「把模型接上工具跑一圈」这个基线做法相比，本方案实质上不同的地方在哪里。
每条都应能对应到第 6 节的某个数字，否则只是主张。*

1. **阶段化运行时 Skill、宿主强制路由与可控消融：** 生成/修复加载当前阶段合同，并按肯定特征检索领域Skill及依赖；宿主用显式路由和结构化交接控制顺序、预算与停止；独立 `AGENT_SKILLS` 开关允许在保留同一工具修复流程的条件下关闭 Skill 和经验。159 项软件回归覆盖当前控制流、精简经验上下文、经验接口与开关组合，但对比赛得分的提升仍待第 6 节真实题集对照。
2. **候选—观测—发布的可核验证据链：** 每轮候选、父子关系、源码哈希、静态/Vivado 观测和选择记录绑定，发布前重新校验；归档契约测试覆盖证据被改写、跨候选错配和未验证发布门禁。
3. **只读知识快照与解题外晋升：** 运行时只能读取启动时冻结的 `promoted` 经验，发布后只产生 `candidate`，避免一次任务把未经审查的经验立即反馈给自身。该机制的安全路径已测，知识带来的收益尚未测量。

---

## 10. 结论与展望

### 10.1 达成度

*对照 1.1 设定的目标，逐条说明达成情况。没达成的也写。*

- 已完成：单题 CLI、HTTP 服务、可替换模型边界、阶段化求解、可独立关闭的运行时 Skill/经验路径、候选修复、Vivado 验证、证据归档、严格/显式未验证发布、运行内经验提取以及原生/Windows 后端组合。
- 已验证到的范围：离线控制流与合同回归；项目历史记录中的 Windows Vivado 2026.1 完整流程和 WSL→Windows 桥接。
- 未完成：目标平台离线镜像与全链路验收、完整题集 Agent/基线对照、官方等级/增益、普通经验候选的审核与保留题评价自动化、更广泛且有题集收益证据的精选经验、独立功能 oracle 和硬件级验证。

### 10.2 后续改进方向

*如果再给一个月，先做哪一件？依据是什么？*

1. 在目标平台构建并运行当前 Docker/llama.cpp 方案，用健康检查、权重哈希和题集峰值验证模型、显存、Vivado 与临时目录边界。
2. 在同一模型、题集和参数下分别运行 `AGENT_SKILLS=on`、`AGENT_SKILLS=off` 与原样 baseline，统计 L0～L3、pass@1/pass@5、墙钟、模型调用次数和修复收益。
3. 在比赛运行时之外建立独立参考模型或性质检查作为评价 oracle，严格与 DUT-only 发布证据分离，避免把本地功能判题冒充官方等级。
4. 接通题目约束到运行时验证计划，明确时钟、器件和 XDC 的来源，避免固定 5 ns 或开发示例器件污染比赛结论。
5. 在现有解题外存储发布器之上补齐经验审核、重复项合并和 held-out 评价；只从可追溯的新证据重新整理条目，再比较无经验、仅错误经验和错误+设计经验。

---

## 11. 参考文献

[1] [文献]
[2] [文献]

---

## 12. 附录

### 12.1 关键代码清单

*智能体控制流与技能包中最能体现设计的片段。完整代码在方案包里，此处不必重复。*

- `agent/solver/routing.py`：阶段、Skill、执行方式、结果字段和跳转的单一映射。
- `agent/solver/runtime.py`：deadline、候选循环、验证反馈、选择发布和经验提取。
- `agent/solver/candidates.py`：完整 RTL 提取，以及绑定父候选的严格单文件补丁重建。
- `agent/solver/stages.py`：题目拆解、设计/错误经验检索、失败归属和经验候选提取。
- `agent/context/experience.py`：共享设计/错误经验目录的严格模式校验、组合哈希和只读快照。
- `agent/context/guidance.py`：完整检索记录到精简模型视图的字段投影、字符计量和排名前缀预算。
- `agent/solver/requirements.py`、`agent/context/problem.py`：完整题面的精确 requirement 片段索引、验证观测绑定、精简模型视图和引用标签注入。
- `agent/context/observation.py`：完整失败 observation 到修复模型因果字段的投影。
- `agent/context/runtime_skills.py`：12 项运行时 Skill 固定白名单、完整文件身份和生成/修复模型段投影。
- `agent/context/prompts.py`：原始需求、阶段 Skill、候选、观测和有界指导的提示词组装。
- `agent/tools/slang.py`、`slang_worker.py`、`rtl_structure.py`：隔离的 Slang 编译/诊断入口、源码结构与位置绑定；`agent/tools/rtl.py`、`agent/verification/rtl.py`：保守源码/接口及窄语义门禁。
- `agent/run/context_metrics.py`：实际提示词分段的字符、UTF-8 字节、哈希及服务端 token 用量清单。
- `agent/run/artifacts.py`：不可变候选及验证证据和哈希复核；`agent/solver/selection.py`、`agent/run/publication.py`：确定性选择、发布完整性检查与取消恢复。
- `agent/run/experience_review.py`：所有比赛 Agent 入口共用的 post-solve 候选复核、跨运行去重、版本化审查目录和失败回滚。
- `agent/tools/repair/declarations.py`、`literals.py`、`agent/verification/repair.py`：绑定编译/静态证据的确定性声明与负数字面量修复，以及候选准入边界。
- `agent/tools/vivado/flow.py`：比赛 DUT-only 的预检、编译、展开、综合和 DRC 判定，并保留显式开发验证能力。
- `serve/service.py`、`serve/job.py`：请求隔离、异步任务队列、基线/Agent 分发、deadline 和进程组清理；`serve/llamacpp.py`、`start.sh`：manifest 驱动的本地模型启动、复用与显存监管。
- `adapter/windows/bridge.py`、`worker.py`：WSL→Windows 传输、证据校验、心跳租约和 Job Object。
- `scripts/experience_catalog.py`：解题外审核结果的并发保护、原子发布、仓库审查 design/error seeds 的联合预检与可回滚同步，以及前后快照归档。
- `scripts/experience_candidates.py`：人工重收集和检查统一候选审查库的薄命令入口。
- `scripts/batch_eval.py`：固定题集任务调度、真实用量/上下文分段统计、诚实缺失值报告、审查目录传递和批次收尾复核。
- `scripts/run_qwen3_skill_ablation.ps1`：安全配置真实 Qwen3-14B 调用，冻结复位专项题集并编排严格的 Skill off/on 对照。
- `skill/*/SKILL.md`：协调器、10 个活动阶段以及解题外经验晋升规则。

### 12.2 完整分级结果

*逐题的级别表，或指向方案包中结果文件的路径。*

2026-10-16 r7 的最终系数分（非正式比赛成绩；题号对应冻结报告的完整 task ID）：

| 题号 | off | on | 题号 | off | on | 题号 | off | on |
| --- | ---: | ---: | --- | ---: | ---: | --- | ---: | ---: |
| t01 | 1 | 1 | t11 | 0.2 | 1 | t21 | 0 | 1 |
| t02 | 1 | 1 | t12 | 1 | 1 | t22 | 1 | 1 |
| t03 | 1 | 1 | t13 | 1 | 1 | t23 | 1 | 1 |
| t04 | 1 | 1 | t14 | 1 | 1 | t24 | 1 | 1 |
| t05 | 0.2 | 1 | t15 | 0.2 | 1 | t25 | 0.2 | 1 |
| t06 | 1 | 1 | t16 | 1 | 1 | t26 | 0 | 1 |
| t07 | 1 | 1 | t17 | 1 | 1 | t27 | 1 | 1 |
| t08 | 1 | 1 | t18 | 1 | 1 | t28 | 1 | 1 |
| t09 | 0.2 | 1 | t19 | 1 | 1 | t29 | 1 | 1 |
| t10 | 0.2 | 1 | t20 | 0.2 | 1 | t30 | 0.2 | 1 |

总分 off **21.6/30**，on **30/30**。首版/最终等级、完整 task ID 与逐阶段证据索引保存在外部实验根的 `skill-on/skill-comparison.md`、两臂 `grading-manifest.json` 和 `independent-judge/*-judge-results.json`。

#### 2026-10-27 set_12主计分逐题系数

L0=0、L1=0.2、L2=0.7、L3=1；每题每组首次有界求解，Off25.4/30、On26.8/30。原始等级与输入/结果哈希保存在上述两份score JSON；事后诊断未替换主分。

| 题目 | Off | On | 题目 | Off | On |
| --- | ---: | ---: | --- | ---: | ---: |
| m12p001 | 1.0 | 1.0 | m12p016 | 1.0 | 1.0 |
| m12p002 | 0.7 | 1.0 | m12p017 | 1.0 | 1.0 |
| m12p003 | 1.0 | 1.0 | m12p018 | 1.0 | 1.0 |
| m12p004 | 1.0 | 1.0 | m12p019 | 1.0 | 1.0 |
| m12p005 | 0.7 | 1.0 | m12p020 | 1.0 | 1.0 |
| m12p006 | 1.0 | 0.2 | m12p021 | 0.2 | 0.2 |
| m12p007 | 1.0 | 1.0 | m12p022 | 1.0 | 1.0 |
| m12p008 | 1.0 | 1.0 | m12p023 | 0.2 | 1.0 |
| m12p009 | 1.0 | 1.0 | m12p024 | 1.0 | 1.0 |
| m12p010 | 1.0 | 1.0 | m12p025 | 0.2 | 1.0 |
| m12p011 | 1.0 | 1.0 | m12p026 | 1.0 | 1.0 |
| m12p012 | 0.2 | 1.0 | m12p027 | 1.0 | 1.0 |
| m12p013 | 0.2 | 0.2 | m12p028 | 1.0 | 1.0 |
| m12p014 | 1.0 | 1.0 | m12p029 | 1.0 | 0.2 |
| m12p015 | 1.0 | 1.0 | m12p030 | 1.0 | 1.0 |

### 12.3 关键的运行记录

- 2026-10-21 远端 27B 完整新 Key 对照根标识：`main30-rerun-20261021-d5b2bcb8`；题集根标识 `fresh30-20261021-092744`，题集哈希 `d013d11f3b9bd6fb7594161039033b17be9b32a3f7e5806cbd245c2b5337c00c`。`comparison-report.zh-CN.md`、`run/skill-on/skill-comparison.md`/`.json` 保留全部 30 题的独立系数；`evidence-audit.json`、`run/completion.json`、两臂 `judge/*-judge-results.json` 和 `run/vivado-recovery-skill-*.json` 保留哈希绑定的判题/空输出依据。
- 同轮配置和回归索引为 `run-plan.json`、`model-environment.json`、`software-checks.json`。n17/n26 功能失败分别定位到 `judge/skill-on/n17_signed_affine_two_stage/initial/fodex-vivado-1sf22nh2/` 与 `judge/skill-on/n26_restartable_nibble_packet/initial/fodex-vivado-_yqsfp3a/` 的 `result.json` 和 `simulate.console.log`。固定源码与部分依赖仍在 `main30-20261021-ff2a7a75/source`，原实验根不能作为失败旧跑目录随意清除；这些生成数据不复制进源码目录。
- 30 题 r7 证据根标识：`Fodex-Fullscore-Comparison-20261016-v2-r7`；输入根标识：`Fodex-JudgeV2-Frozen30-20261015-r1`。题集哈希 `28a8884e351f0c4cc64f7056c4043548f46ed0ffb4590de32b0a10aec0ff4d8d`；102 文件源码冻结清单哈希 `b00b3fd31ad7a867fd52c2d3782d27e3d69be5f0f4ed44c307aa9c7da972ed31`；最终证据审计摘要 `21f8b340d544d52166c26d93e2674d928ee313abed07cb7ffbf64093b36989a8`。生成题包、参考、日志和工具产物不复制进源码目录；本机临时目录不是持久备份，移机复现须另行保管原归档。
- 同输入工具恢复与首轮保全记录位于外部事故根的 `r7-t14-identical-input-replay-proof.json`、`r7-first-judge-pass/` 和 `r7-final-evidence-audit.json`；原 t14 异常报告哈希 `bf3dc8db02a1d8a38d58c080d8c0c9265e624a9545388e350b083a127a57ed9d`。安全会话已关闭，状态记录 `key_retained=false`，不保留或提交凭据。

*最能说明问题的几段 `trace.jsonl` 摘录：一次成功的修复循环、一次失败的震荡。
这些记录同时是工程质量项与作弊复核的依据。*

- 当前离线回归：2026-10-04，159 项，156 通过、3 跳过；覆盖经验闭环、精简经验上下文与独立 Skill/自测开关组合，命令见第 5.3 节。
- 上下文压缩前结构基线：`tests/fixtures/context_prompt_baseline.json`；P1 固定结构样例相关片段由 1671 字符降至 532 字符（减少 68.2%），本次完整回归为 287 项通过、9 项环境相关测试跳过，边界、文档与 coding-agent Skill 同步检查通过，真实固定题集对照仍待运行。
- Skill/修复上下文结构夹具：`tests/fixtures/model_skill_projection.json`；P1 Skill 投影的同输入历史测量为生成 9545→4816、修复 9931→6005，后续问题差量投影和阶段策略去重结果保留在前文。2026-10-10 修复合并回退后的固定样例为生成 4308、修复 5312 字符；修复的完整 observation 重复视图为 5878 字符，精简投影仍节省 566 字符。本次完整软件回归 1000 项通过、27 项条件跳过，真实模型与题集对照仍待运行。
- 饱和加法/倒计数脉冲优化对照：源码树外目录标识 `Fodex-Skill-Ablation-Counter-64a2ae62c6c549fd807ca2ff69484a95`；`completion.json`、两组 `summary.json`、逐运行静态 observation、模型调用归档及 `coding-agent-score.json` 共同保留冻结合同、规则注入、候选源码、门禁结果和本地评分。目录不含 API Key 模式；由于不可用 Vivado 和严格发布策略，官方等级及候选经验均为空。
- 硅基流动四题消融：源码树外目录标识 `Fodex-Skill-Ablation-Suite-SiliconFlow-20261011-d3fd6897`；`completion.json`、`skill-on/skill-comparison.json`、`independent-judge/scorecard.json`、`score-report.md`、`comparison-report.md`、四份独立 testbench 及逐候选 Vivado 归档共同支持 350/400→400/400 的本地 Rubric、2/4→4/4 的全流程通过率与成本统计。原始 Agent 的官方等级仍为 `null`，报告没有把独立裁判结果冒充官方分数。
- 三题集十二题消融：源码树外目录标识 `Fodex-MultiSet-Ablation-20261012-467247299ff94282b9f6f32d9c7313a3`；比较报告、逐题本地 Rubric、正控和运行摘要支持可比 11 题的 830/1100→1100/1100、修复轮次 5→2 与成本统计；另有一题因本地 Icarus 能力不足共同排除，官方等级保持为空。
- 全新九题复测：源码树外目录标识 `Fodex-Novel-MultiSet-20261012-7e7d6ca88a0140c6b413c83b2980f5da`；冻结输入哈希、9 个参考正控、比较报告和逐候选评分支持共同八题 520/800→620/800、候选可用率 8/9→9/9 及成本上升结论，不含官方评分或参考 Vivado 裁判。
- P3 Vivado 诊断选择：`agent/tools/vivado/candidate.py` 与 `tests/unit/test_agent_tools.py`；300 条 warning 洪泛、结构化位置/expected/actual、候选报告和 self-test 失败阶段隔离均有离线测试，本次完整软件回归为 297 项通过、9 项环境相关测试跳过，真实 Vivado 失败样本和题集修复率仍待验证。
- 经验 seed bootstrap：`scripts/runtime_design_experience_seeds.json`、`scripts/runtime_error_experience_seeds.json`、`scripts/experience_catalog.py`、`scripts/closeout.py` 及两类 `tests/fixtures/runtime_*_experience/`；Windows 历史验证从空错误目录发布后幂等，最新 Linux 完整 closeout 为 385 项 OK、9 项条件跳过、0 个事故审计问题且同步返回 `no_change`。双类型发布、冲突零写入和跨目录回滚另有聚焦测试；当前 design manifest 为空，同步历史保存在源码树外，真实题集收益仍待验证。
- 运行时 Skill 初稿与阶段验证范围：`docs/skill-draft.md`。
- 架构融合、真实 Windows 桥接与历史全量回归：`docs/fusion-record.md`。
- 真实 Vivado 迁移验证、命令和外部证据根：`docs/migration-plan.md`。
- 单题归档合同和目录：`docs/运行产物结构.md`。
- 后续应从外部运行根挑选一条成功修复链和一条失败/停止链的 `trace.jsonl` 做脱敏摘录；当前尚未把临时目录中的个人绝对路径写入本报告。
