# 个人素材记录说明

记录人：lxm。本文件用于积累本人开发过程中的报告素材，请在完成阶段工作、实验或问题排查后及时记录，避免最后遗漏过程和依据。

- 按下面的 REPORT 章节填写自己实际参与的内容，暂时没有材料的部分留空；不必现在完成整份报告。
- 可以先用要点记录，不必写成正式报告语言。优先留下设计取舍、技能提炼、验证过程和无效尝试等事后不容易补全的材料。
- 区分已验证的结果、初步判断和待验证的想法；没有依据的内容不要填写。
- 涉及实验、技能验证或失败案例时，尽量附上日期、代码版本、实验配置和原始证据位置。原始日志、波形等运行产物保存在工作树外，本文件只保留必要摘要和证据位置。
- 本素材文件纳入 Git 管理，不要加入 `.gitignore`；请随阶段工作一起提交并推送，方便备份和后续汇总。
- 每个人主要维护自己的文件，项目后期共同核对，再统一汇总到根目录的 [REPORT.md](../../REPORT.md)。最终方案和结论在汇总时确认。

下方完整保留 REPORT 模板的章节、编号和表格。模板中的提交要求用于最终报告，本文件作为个人过程素材保存。

**2026-10-12 补记：** 已按本地历史对话补充 10 月 8—11 日的开发日记。日期统一采用北京时间，跨日工作的完成状态记在实际完成当天；8 日原有日记继续保留，新增内容从该日第 7 项接续。10 日未检索到可归属的项目开发对话，单列检索结果。文末附本次日记与 REPORT 章节的对应关系、实验目录及对话来源。这里积累过程和证据，根目录 `REPORT.md` 留待后续统一编写。

**本次记录：2026-10-03。** 范围是完善比赛用 Skill、整理经验目录、补齐显式路由，以及接入后的状态处理和小规模试跑。当前仍是供队友审查、继续细化的初稿。

版本依据：`cbec25d197b0ea5b4710d23258e663de2ac8338c`，包含 `72c7790` 的路由交接改动及后续四项状态修正。下文时间均为北京时间。先看[接入交接](../skill-draft.md)可以快速了解主要变动；本文件保留更完整的报告素材。

**2026-10-04 补充说明：** 下列同日条目依据同步后的 `09db363` 和保留的工作树改动补记项目现状；上方及后文的 2026-10-03 记录保留为历史。团队既有实现、继承的未提交改动与本轮 ROSS 指令改进分别说明，不将它们合并为本人本轮新增成果。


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

**本阶段实际目标：**

- 让 Agent 接到题目 prompt 后，按接口和行为要求生成完整、可检查、可综合的 Verilog/SystemVerilog；开发时用独立参考测试检查功能。
- 在队友已有架构上完善 Skill 内容和阶段交接，先确认各阶段能够接通，再评估是否提高正确率。
- 控制无效模型调用和重复上下文。本阶段默认最多三次写代码调用，总预算 360 秒，其中预留 5 秒结束和保存。
- 尚未完成同模型、同配置的全题集对照，暂不填写得分目标的达成值和增益倍数。

## 2. 总体架构

*一张图加一段文字。图里要能看出：题面从哪里进来、经过哪些环节、代码从哪里出去、
工具反馈在哪一步回流。*

```
题目 prompt.txt + 可选 interface.txt
                 |
                 v
运行初始化 -> 拆题 -> 设计经验检索 -> 初版生成（模型）
                                           |
                                           v
                                       静态检查
                                           |
                                           v
                                       Vivado 检查
                                           |
                    可修复的代码错误 ------+---- 通过/停止
                           |                       |
                           v                       v
                     错误经验检索             候选选择
                           |                       |
                           v                       v
                     候选修复（模型）          solution.v
                           |                       |
                           +--> 重新静态检查       v
                                              本题经验提取

静态检查失败也可进入修复；默认初版一次、修复最多两次。
经验审查与晋升放在单题之外，供以后运行使用。
```

入口沿用 `agent.main → agent.bootstrap → agent.solver.runtime`。Python 控制阶段顺序，模型负责生成和修复代码，工具负责检查。服务层与命令行共用求解核心；官方 baseline 入口保持独立。

职责沿用现有[系统架构](../architecture.md)：`agent/solver/` 管决策，`agent/context/` 管模型上下文，`agent/tools/` 管检查，`agent/run/` 管归档，`adapter/` 管环境对接。比赛用内容放在 `skill/`，开发用 Git、回归和维护流程放在 `.agents/skills/`。

### 2.1 设计依据

#### 2026-10-03：补充现有运行基础设施

以下为全仓源码与覆盖检查补录的项目事实，不表示这些模块均由本人开发，也不表示本轮重新完成真实环境验证。

| 能力 | 当前实现与接线 | 证据与边界 |
| --- | --- | --- |
| 服务隔离 | `serve/service.py` 为请求创建独立工作目录，拒绝忙时请求和重复 nonce，将剩余预算传给 worker；worker 异常、超时或清理失败时返回空方案 | 服务测试位于 `tests/integration/test_service.py` 和 `test_service_edges.py`；本轮仅检查源码，未重跑 HTTP 端到端测试 |
| 就绪检查 | `serve/health.py` 检查本地模型列表与匹配模型的外部 GPU 遥测；遥测缺失或过期不报 ready | 遥测来自部署监测文件，代码不把配置值当成测量值；最终部署仍待验证 |
| Windows 工具适配 | `bootstrap` 选择后端，Windows worker 调用核心工具；`adapter/windows/protocol.py` 只打包声明的日志和产物，以哈希及传输大小边界检查证据 | 历史融合范围见 `docs/fusion-record.md`，测试入口为 `tests/contract/test_windows_bridge.py`；本轮未启动真实 Windows Vivado |
| 批量评估 | `scripts/batch_eval.py` 调用指定 runner，在各题独立目录汇总；未知 token 用量保留为空，级别需与输出哈希匹配 | 此层属于评估命令，不进入求解循环；软件测试在 `tests/unit/test_batch_eval.py`，不代表已经取得全题集成绩 |
| 交付准备 | 当前 `Dockerfile` 和 `model/MODEL.md` 尚为空；模型客户端可配置不等于离线模型和镜像已交付 | 保留待完成状态，不能用本轮 Skill 开关软件测试替代部署验收 |

**这次主要沿用和调整的设计：**

1. **沿用现有架构。** 队友已建立 Skill 骨架和分阶段运行时；这次重点是补充内容、核对接口、完善门禁及失败分支，没有另建一套调度框架。
2. **程序决定何时使用 Skill。** 生成时注入生成 Skill，修复时注入修复 Skill。其余阶段由现有 Python 函数执行，并记录对应 Skill 的使用情况。
3. **拆开“怎么做”和“已经学到什么”。** `SKILL.md` 写本阶段步骤，`references/` 放较详细的规则；设计经验和错误经验分别存放，按本题条件选择。
4. **调整原知识库组织。** 移除独立 `rtl-knowledge`，原 8 条错误经验迁入错误检索目录，新建设计经验目录，使目录职责更集中，便于按阶段维护。此前也已按条目检索经验；尚未做耗时对照，不能据此声称已提速。
5. **用题目实际形式完善内容。** 以本地 spec-to-RTL prompt 检查拆题规则。题号只用于开发记录，参考 RTL 和测试台用于独立评估，不进入解题模型上下文。

---

## 3. 模型与推理栈

### 3.1 最终选用的模型

| 项                | 内容                         |
| ----------------- | ---------------------------- |
| 模型              | [仓库 ID]                    |
| 来源与版本        | [链接与 commit / 校验和]     |
| 量化方式          | [none / AWQ / GPTQ / FP8 …] |
| 实测显存占用      | [GB]                         |
| `max_model_len` | [token]                      |
| 单次输出上限      | [token]                      |
| RoPE 外推         | [无 / 方式]                  |

*本表须与 `model/MODEL.md` 一致。*

**开发阶段接入记录：** 使用 AMD 云端 OpenAI 兼容 API，地址为 `https://developer.amd.com.cn/radeon/api/v1`，模型名称为 `Qwen3.8-27B`。本次调用配置为 `temperature=0`、`top_p=1`、`max_tokens=8192`。这只是路由试跑所用模型，最终本地模型表仍待团队确定。服务端权重版本、量化方式、GPU 和显存占用未取得记录。API 密钥由本机运行环境提供，不写入材料。

### 3.2 评估过并放弃的候选

| 候选模型 | 放弃原因   |
| -------- | ---------- |
| [模型]   | [具体原因] |
| [模型]   | [具体原因] |

*这一栏是本节的价值所在。「试了 A，因为显存/上下文/Verilog 生成质量的具体问题而换成 B」
较之仅说明最终选择，信息量更高。*

本阶段没有完成模型横向对比，也没有据此淘汰某个模型。第 4 题和第 142 题遇到连接失败，不能作为模型 RTL 能力差的依据。

### 3.3 是否微调

*未微调则写「否」。微调则须写明：基座模型、微调方式、训练数据来源与规模、微调权重的
开源地址。数据来源须可核查。*

[填写]

本阶段未进行微调。Skill 整理、经验提取和路由接入均未更新模型权重；后续若开展微调，另补训练数据、配置与评测记录。

### 3.4 推理栈

| 项           | 内容                 |
| ------------ | -------------------- |
| 推理后端     | [vLLM  / llama.cpp] |
| 版本         | [版本号]             |
| 关键启动参数 | [参数]               |
| 并发策略     | [策略]               |

*说明为什么选这个后端。若在 ROCm 上遇到过与 CUDA 不一致的行为（算子不支持、量化内核
不可用、FP8 被静默反量化等）请填写于此，此类信息对其他队伍与赛事方均有参考价值。*

**本阶段实际推理方式：** 本地 Python Agent 请求远端模型服务，未在本机启动 vLLM 或其他本地推理后端。现有模型客户端由启动层注入求解器，后续切换本地服务时需要重新核对模型名称、上下文、输出长度和耗时。

---

## 4. 智能体设计

### 4.1 控制流

*一次解题的完整流程。哪一步调模型、哪一步调工具、循环的退出条件是什么。*

- 单题开始时读取输入、预算、工具配置和经验快照，形成 `SolveState`；拆题形成 `ProblemDefinition`，设计检索形成 `DesignGuidance`。
- 生成阶段只把 `rtl-candidate-generation` 的主文件加入本次模型上下文，输出完整代码。程序提取 RTL、计算哈希，形成 `CandidateAttempt` 并归档。
- 静态检查先确认源码和接口；通过后调用 Vivado。失败记录区分代码错误、工具环境问题和调用异常。
- 只有明确属于当前候选、可以指导修改的诊断，才进入错误经验检索和 `rtl-candidate-repair`。修复前核对候选编号、代码哈希和失败记录，修复后重新检查。
- 通过检查或触发停止条件后，选择并保存输出。随后提取本题可复用经验；经验晋升没有放进解题循环。

`RuntimeSkillCatalog` 使用固定的 12 项名单，校验名称和用途，缓存主文件及 SHA-256。轨迹中的“进入 Skill 阶段”表示路由已到达该步骤；具体规则是否执行，要看对应 Python 实现和模型上下文。当前只有生成、修复两类阶段把 Skill 正文交给模型，`references/` 不会自动载入。

**主要交接对象：** `SolveState → ProblemDefinition → DesignGuidance → CandidateAttempt`；检查返回 `StaticObservation` 或 `VerificationObservation`，错误检索返回 `ErrorGuidance`，选择输出 `SelectionRecord` 和 `solution.v`，提取输出 `ExperienceCandidates`。候选编号、哈希、父候选和证据路径用于把每次反馈对应到正确代码。完整关系见[流程与接口](../skill-references/workflow.md)。

#### 2026-10-07：运行结束后的候选经验收集

团队主分支新增 `agent/run/experience_review.py`，由 `agent/main.py` 在运行结束后
收集本题已有的经验候选；批评估和 `scripts/experience_candidates.py` 共用这个入口。
收集按来源与内容身份去重，保存候选、历史快照和收集结果，供解题外审查。
该步骤不调用模型，不修改本题已发布代码，也不会直接晋升为运行时知识。
本地的异常阶段和求解历史记录与这个收集入口同时保留。
证据为 `tests/unit/test_experience_candidates.py`、`tests/unit/test_batch_eval.py`
以及 [经验策略](../runtime-experience-policy.md)。

### 4.2 重试与回退策略

*失败之后做什么。是重新生成、局部修补，还是换一条思路？重试上限是多少，依据是什么？
墙钟预算怎么分配到各次重试？*

**本阶段采用三轮：初版一次，之后最多修复两次。** 提前通过就结束；空回复或无法提取完整 RTL 也消耗一次写代码机会；重复代码会停止。开启自生成测试台时，测试台另有一次模型调用。三轮是本次默认配置，轮数本身可以配置。

每次调用前检查剩余时间。入口统一计算单调时钟截止时间，读题和启动消耗也计入 360 秒；预留 5 秒用于结束和保存。模型与工具使用剩余预算，不把三轮机械地平均分时。

默认只选择通过当前验证计划的候选。只有显式开启 `AGENT_ALLOW_UNVERIFIED`，才允许选取静态通过、且未被验证明确判失败的候选。本次真实试跑未开启该选项。修复回复为空时保留原候选，后续反馈仍对应原代码。

**接入后补了四处状态处理：**

- 已保存的答案可能被后续经验提取异常清空：提取异常单独记录，入口用当前发布记录和输出哈希确认已有答案并保留。
- 普通代码中的 `timeout`、`cancel`、`license` 被当成环境故障：改用工具超时、进程清理等结构化结果，许可证问题按明确报错语句识别。
- 检查失败后，下一次模型调用失败导致上一轮结果丢失：每次检查后立即保存结果，最终停止原因与候选验证状态分别记录。
- 入口和求解器重复计算完整时限：传入同一个截止时间，调用前再次检查剩余预算。

#### 2026-10-04：修复输出与完整候选

同步的 main 已支持局部修复返回固定文件头的单文件 unified diff，并保留完整 RTL 回退。`agent/solver/candidates.py` 只在内存中对已归档父候选严格核对 hunk 范围、计数和上下文；完整重建后才归档、计算哈希并重新执行静态和 Vivado 检查。补丁格式反馈与候选失败诊断分开，未增加模型调用轮数。见[候选修复说明](../skill-references/rtl-candidate-repair.md)。

#### 2026-10-08：声明工具修复与本地优化共同接入

基础更新为团队 main `b00b1bdf24d1c7fa9ada2f312d1f50e98164d1b4`。保留团队新增的纯声明修复工具：受支持且绑定当前候选的编译诊断先尝试确定性修正，形成子候选并重新验证；工具未处理的情况再进入模型修复。本地诊断归属、父候选身份、异常阶段记录和上下文选择继续作用于该流程。

修复调用保留 main 的分阶段时间上限与再验证预留。小源码及补丁格式恢复优先完整源码，合法补丁仍可接收；本地 Skill 按条件选择、原题与接口保留、模型用量记录继续接入。相关验证见 `tests/integration/test_rtl_repair.py`、`tests/unit/test_runtime.py` 与 `tests/unit/test_skill_selection.py`。

### 4.3 上下文管理

#### 2026-10-19：固定模型窗口下的重复诊断归并与输出预留

后续小范围完善（`56ee986`、`6264db2`）：源码片段引用归并组的代表编号，复用已有位置校验与片段合并；多个归并组共享阅读说明，各组原生诊断、信号和次数保持独立。026/027 的 Prob008 原始静态诊断离线重放中，反馈分别由1295降至1073字符、2038降至1540字符；单组输出与原版一致，代表诊断完整保留。相关137项软件测试和155模块边界检查通过。这是离线展示验证，未运行新的模型或Vivado测试，不能作为得分提升证据。

状态：已实现，单题真实 API 验证完成。基于 `4f4ed91` 的现有反馈投影修复，不增加模型总结调用或检查阶段。

- `agent/tools/slang.py` 将编译器确认的标识符、声明及报错偏移传入反馈；`agent/context/observation.py` 仅对同一候选、声明和消息的 `AssignToNet` 归并，展示代表诊断和次数。未知类型、不同对象及带附注诊断保守地独立保留；完整原始诊断继续归档，不宣称已实现通用根因整理。
- `agent/context/prompts.py` 在模型窗口内按完整题面、当前源码、常驻规则和当前反馈测量输出预留；可选内容先省略，诊断按完整组裁减并明确记录遗漏。`agent/solver/runtime.py` 传入本轮时间允许的输出额度，组装耗时计入模型截止点。仍采用 UTF-8 字节加消息开销的保守估算，不是真实 tokenizer。
- Prob008 的原失败现场有111条过程赋值报错。离线回放归为3组，反馈段从21792降至1370字符；完整输入估算19788，32768窗口内剩余12980输出额度。真实测试见第6.5节，不能由输入缩短直接推断整体正确率提升。
- 交接检查：106项当前聚焦测试通过；边界检查155个模块无错误，35份指南无断链。归并独立暂存版本72项测试通过。历史全量回归1057项仍有11个失败和4个错误，失败用例均在修改前HEAD复现，不改断言掩盖问题。证据保存在系统临时目录的 `fodex-context-regression-ivc2pbga/validation.json` 和 `comparison.json`。


*工具输出（综合日志动辄上万行）如何压缩后回灌给模型。截断策略、摘要方式、多轮之间
保留什么丢弃什么。*

每次调用重新组装题目、可选接口、当前阶段 Skill、题目定义和选中的经验。修复再加入上一版完整 RTL、诊断摘要和结构化观察记录。不会累积整个聊天历史，也不会一次加入全部 Skill。

- 原题和接口完整保留。上下文上限默认 60000 **字符**；超出时停止本次调用。
- 工具反馈筛选错误、警告等相关行，摘要上限约 2000 字符；完整日志留在归档中。
- 设计经验和错误经验各默认最多取两条。当前是特征、文字和诊断码匹配，没有接入向量检索。
- 一题开始时冻结两份经验目录并计算组合哈希，题内保持一致。经验未命中时仍可继续生成或修复。
- 实测前检查的生成主文件为 7131 字符、对应系统消息为 7733 字符；修复主文件为 6633 字符、系统消息为 7235 字符。这是当时文本长度，不是模型 token 数，后续修改 Skill 后需重新统计。

#### 2026-10-04：精简模型输入并记录实际用量

- main 已只投影生成/修复的 `Model Instructions`、问题差量、相关经验和当前 observation；完整结构化记录留在归档。原题、显式接口、完整父候选和必要诊断不截断，已有因果诊断时不重复附加 feedback；超预算先移除排名靠后的完整可选 guidance。
- `agent/run/context_metrics.py` 记录各段字符数、UTF-8 字节数和哈希，并估计整次输入 token；字符与估计 token 双预算在模型调用前检查。稳定前缀指纹用于观察可复用结构，供应方返回的 cached token 才用于实际缓存统计；批评估保留未知用量为空，未据此宣称命中率或提速。
- Vivado 摘要先保留失败阶段首个 ERROR/FATAL、诊断码、邻近上下文、源码位置及实际报告的 expected/actual，再补至多两条相关 warning；完整日志保留。规则检索、预算与投影均不增加模型调用，细节见[架构](../architecture.md)。

### 4.4 自我验证

*参考测试台不予下发，参赛智能体通过何种方式判断生成结果的正确性？自行编写测试台、时序断言、行为级参考模型对拍，还是只靠详细描述与综合通过与否？这个选择的代价是什么？L1 到 L2 的系数差是 0.5，全表最大的一跳，这一节的答案基本决定了成绩。*


当前工具配置为 Vivado 2026.1、器件 `xczu3eg-sbva484-1-e`。源码和接口检查后，再执行配置中的验证阶段。

- **本次真实路由试跑关闭了模型自生成测试台。** Agent 只做 DUT 预检、编译、展开和综合，成功状态保留“功能未验证”。第 27 题的功能结果来自输出保存后的独立题集测试。
- 本阶段试跑时项目默认自测模式为 `auto`；当前默认已改为 `generate`，显式环境变量仍可覆盖。启用时，先根据题目生成测试台并冻结其哈希，候选及其修复沿用同一份测试台。
- 队友此前观察到模型生成的测试台可能把正确 RTL 判错，因此这次先核对路由和状态。该问题尚未解决，也没有形成同条件对照成绩。
- DUT 检查路径给 `clk`/`clock` 加 5 ns 时钟；底层完整验证支持 XDC，当前 Agent 自测接口尚未接入约束传递。
- 结果选择检查候选哈希、验证阶段及其结果。编译、综合通过只说明相应工具检查通过；功能仍需有效测试来判断。

#### 2026-10-04：区分自测生成时点

main 的 `generate` 仍在 RTL 生成前准备测试台；`auto` 在工具可用且首个候选静态检查通过后才生成，`off` 不生成。测试台只接收原题与接口，不接收候选源码；归档仅允许在静态通过、Vivado 尚未开始时附加一次，后续修复复用同一冻结测试台。本轮未评测其准确性或耗时收益。

---

#### 2026-10-07：当前主分支的配置式自测能力

以下记录团队已有能力及本地优化的兼容边界，不计为本人新增实现。当前主分支
`e8b150c7` 已提供 `AGENT_SELFTEST=config`：模型只根据题面生成一次配置，
`agent/tools/testbench/` 校验配置、计算有限逐拍期望并渲染测试台；同一候选链冻结
配置与测试台。配置请求、生成失败和候选修复分别记录，测试台或环境错误不会
自动成为 RTL 修复依据。实际接线在 `agent/solver/runtime.py`、
`agent/verification/selftest_config.py` 与 `selftest_flow.py`。

本地的验证时间预留与静态门禁已接在该流程上，保留 main 的配置调用上限和
`chat_template_kwargs.enable_thinking=false` 格式。相关软件检查位于
`tests/integration/test_configured_selftest.py` 和
`tests/contract/test_configured_selftest_attribution.py`；这不证明模型生成的预期值
正确，也不证明开启自测能提高独立评测得分。

## 5. 技能包

### 5.1 技能清单

#### 2026-10-19：多位符号流序列检测的肯定关系路由

状态：已接入并通过软件路由检查，真实模型效果待验证。`agent/solver/stages.py` 为明确的接收事件或符号流模式识别补充特征匹配；否定、发送及并行字比较不触发这些新增条件。`skill/rtl-candidate-generation/SKILL.md` 明确 W 位符号、`W*(L-1)` 历史长度、按接受符号计数、模式顺序与输出位映射，单比特公式只适用于 W=1。继续通过既有选包器进入生成与修复，不增加专项名额或调用轮次。第6.5节的反馈测试特意排除了本项改动，不能用该结果证明此路由的能力收益。


| 技能名称 | 解决什么问题 | 适用条件 | 已验证有效的场景 |
| -------- | ------------ | -------- | ---------------- |
| rtl-solving-workflow | 确定阶段顺序、修复和停止条件 | 整个单题过程 | 模拟测试覆盖主流程、失败退出和三轮上限；真实 fadd 走完主流程 |
| rtl-run-initialization | 冻结输入、预算、工具和经验快照 | 每题开始 | 真实试跑已生成运行状态和归档 |
| rtl-problem-decomposition | 整理接口、行为、时序和约束 | 初始化完成 | 已产生结构化结果；当前规则解析的完整性仍待题集评估 |
| rtl-design-memory-retrieval | 选择适用设计经验 | 题目定义可用 | 空经验也能进入生成；当前设计库为空 |
| rtl-candidate-generation | 按题目生成完整首版 RTL | 拆题、设计检索完成 | fadd 首版通过独立参考测试及综合；不是全题集有效性结论 |
| rtl-static-check | 检查源码、顶层和接口 | 候选已归档 | 模拟测试覆盖错误模块修复、无法修复时停止 |
| rtl-vivado-verification | 执行验证计划并保存诊断 | 静态通过且预算足够 | fadd 完成 DUT 检查；dff8r 保留真实编译错误 |
| rtl-error-memory-retrieval | 从当前诊断选择错误经验 | 候选存在可修复错误 | dff8r 真实进入此阶段；未命中仍进入修复 |
| rtl-candidate-repair | 根据原代码和诊断生成完整修订版 | 通过修复门禁 | 模拟测试覆盖两次修复；dff8r 已发出真实修复请求但中断 |
| rtl-candidate-selection | 按证据选择代码或空答案 | 检查完成或流程停止 | fadd 输出候选；142 模型失败后输出空答案 |
| rtl-experience-extraction | 从本次归档形成待审查经验 | 输出已保存 | 空提取、异常和保留已发布答案已有定向测试 |
| rtl-experience-promotion | 审查经验并供后续题目使用 | 单题之外的独立整理 | 已写 Skill 和登记项，独立执行入口尚未完成 |

截至本次记录，比赛目录有 **12 个 `SKILL.md`、19 篇 `references/*.md`、2 份经验目录**；中文 `docs/skill-references/` 有 14 篇说明（12 项同名说明、流程总览、路由交接）。表中的验证描述以接入和运行证据为主，Skill 带来的正确率增益仍需开关对照。

`SKILL.md` 使用英文，保留名称、描述、输入、步骤、输出和交接条件。补充规则放在 `references/`，资料来源和适配说明放在中文 docs，便于队友审查。各 Skill 是流程中不同职责的入口，设计经验和错误经验是检索内容，不再保留“总知识库 Skill”这一层。

#### 2026-10-17：首轮声明提示与序列检测指导补充

状态：已实现，模型效果待验证。全仓覆盖复核包含入口、求解器、上下文、工具、归档、12 项运行时 Skill、服务与适配及现有测试资料；既有能力已有对应素材，本次补记新增内容。

- `agent/context/prompts.py` 在首轮生成任务中明确过程赋值输出的变量声明和 ANSI 端口单次声明；固定 net 接口时使用独立内部变量及连续赋值。基础提示适用于 Skill 开关两组，不改变端口合同。
- `skill/rtl-candidate-generation/SKILL.md` 的序列检测专项区分重叠与命中后丢弃历史，补充计数位宽、饱和、同拍多模式命中及非阻塞赋值旧值规则。沿用现有专项投影，不新增模型调用或工具阶段。
- 本次软件检查：`python -X utf8 -B -m unittest tests.unit.test_context tests.unit.test_runtime_skills tests.unit.test_specialist_pack_integration tests.unit.test_output_format`，134 项测试，10 个失败断言，涉及输出格式预期和上下文长度上限。失败原样保留，未在本次备份任务修复。未执行真实模型或 Vivado，不能据此声称正确率提高。

### 5.2 提炼过程

*每条技能是从哪些失败样本中总结出来的。给出具体的失败现象（错误码、日志片段）比
描述结论更有说服力。*

[填写]

**整理过程与留下的成果：**

1. **先完善候选生成。** 从“读题生成第一版代码”出发，补充模块和端口保持、参数与位宽、组合/时序逻辑、复位和使能优先级、同一时钟沿的状态更新、精确周期与完成信号等要求。输出是完整 RTL，检查、修复和最终选择由后续阶段负责。
2. **再把公共知识移到合适位置。** 通用细节用参考文件承载，跨题经验分别放在设计检索和错误检索目录。移除 `rtl-knowledge` 时保留了原有错误记录，没有直接丢弃已有内容。
3. **按流程逐项补齐。** 对初始化、拆题、检索、静态检查、工具验证、修复、选择和经验提取分别写清职责、输入输出、失败状态；随后统一检查阶段之间的字段和交接条件。
4. **结合题集修正拆题重点。** 前期整理统计本地 156 份 prompt，并选取 17 题检查实际表达形式，记录在[拆题资料](../skill-references/rtl-problem-decomposition.md)。这 17 题用于核对规则，不代表已完成 17 题生成评测。
5. **最后对接已有运行时。** 检查主文件是否真的加载、哪一次模型调用用哪个 Skill、静态失败是否进入修复、错误反馈是否属于当前候选；补充对应的软件测试和交接说明。

**题目对 Skill 内容的具体影响：**

- `Prob004_vector2`：分别保留字节顺序、位顺序和文字给出的端口；不能一概当成位翻转。
- `Prob028_m2014_q4a`：题目明确要求锁存器时保留存储行为，不能用普通风格规则改成触发器。
- `Prob047_dff8ar`：把时钟边沿、异步复位、有效电平和复位值分别记录。
- `Prob105_rotate100`：记录全部使能编码、保持分支以及 load 的优先级。
- `Prob143_fsm_onehot`：只实现题目请求的组合方程，保留多个状态位可同时有效的条件。
- `Prob144_conwaylife`、`Prob156_review2015_fancytimer`：分别注意网格映射与同时更新、多阶段时序与精确周期。题目需求优先于通用模式。

**来源怎样适配：** AMD ROSS 提供主指令与详细处理资料分开的写法；rtl-skills 提供按设计、实现、调试分工的参考；lowRISC 提供赋值、位宽和符号等语言规则；RTLFixer 提供原代码、诊断与检索指导共同修复的思路；VerilogEval 用于理解 prompt 到 RTL 的任务和独立评测方式。这里只保留项目实际需要的内容。当前并未接入 ROSS 的 MCP 工具、hooks 或其他项目的调度框架，Verible/Verilator 也只是诊断资料来源。

**经验目录的实际状态：** 设计目录为空；错误目录保留 8 条旧 `verified` 记录，而新检索规则要求 `trust_state=promoted`。因此本次默认可检索经验为零，不能把已有目录数量当成经验效果。新提取内容先写入本次运行，审查晋升后才能供后续题目使用。

#### 2026-10-04：经验闭环现状与本轮指令提炼

- **同步的既有能力：** 当前设计目录有 `vector-operator-semantics`、`explicit-vector-packing` 两条 `promoted`，错误目录为空，旧八条记录已移除。拆题过滤部分否定语义；设计检索按具体特征排序并合并重复决定，错误检索核对阶段、工具/版本、语言及 RTL 构造，优先匹配诊断码；仍是有界规则检索，并非完整语义理解。
- **已接入的经验流转：** 所选且通过配置验证的候选可产生最多两条有限设计模式；静态或 Vivado 修复链可产生一条错误候选，完整源码差异仍限 20 行。提取只写运行内未晋升候选；`scripts.experience_catalog publish-reviewed` 在解题外校验审查材料和父快照哈希，原子发布并保留快照/失败回滚。原第 8.3 节关于提取、排序和晋升尚未完成的表述属于先前版本；当前仍无跨题收益结论。见[经验策略](../runtime-experience-policy.md)。
- **本轮 ROSS 改进：** 固定参考 `2cdc9eef1b6b5b17fa45f5e4d468e5483a1c92de`，结合既有两批失败证据，细化生成/修复中的声明、赋值、数值范围、状态更新和诊断落实规则；保留原接口、单文件输出与严格 diff 合同，未引入 MCP、额外阶段或模型调用。具体采用与舍弃的建议见[生成说明](../skill-references/rtl-candidate-generation.md)和[修复说明](../skill-references/rtl-candidate-repair.md)。
- 新生成/修复模型段分别为 2962/3285 字符，较 `09db363` 增加 471/199；固定样例上下文分别为 4197/5573 字符，原有 8000 字符回归上限保留。这些是本地结构测量；尚未用真实模型验证 token、耗时或正确率变化。

### 5.3 有效性验证

#### 2026-10-07：实测错误对应的规则与经验

- **已接入：** 生成与修复指导补充事件电平/边沿资格、重试计数、序列前缀、变换后操作数、符号与进位的区别；声明修复要求保持原有行为及赋值优先级。规则放在实际进入模型的 `Model Instructions`，仍走显式门禁。
- **经验 JSON：** 运行时错误目录现有 2 条经验：声明/语法错误、ANSI 端口重复声明。后者覆盖受支持的静态诊断与 Vivado 编译诊断，按阶段、语言、工具版本及源码构造匹配。设计目录保留既有 2 条经验。实现和内容见 `agent/context/experience.py`、`agent/solver/runtime.py`、`skill/rtl-error-memory-retrieval/experiences/lessons.json`。
- **上下文选择：** 明确的纯组合题可省略无关时序检查；确认属于 ANSI 重复声明的修复可省略无关修复规则。条件不明确时回退完整指导。原题、接口、父候选、诊断和经验保留，不增加模型调用。实现位于 `agent/context/runtime_skills.py`，由 `agent/solver/runtime.py` 接入。
- **验证与边界：** `test_skill_selection`、`test_runtime_error_knowledge`、`test_guidance_identity` 和 `test_runtime` 覆盖实际请求内容、经验命中及排除、指导大小写与动作顺序、环境失败处理。尚未完成新版真实模型同配置对照，不能据此宣称得分或限时完成率提高。

#### 2026-10-08：六条候选经验的临时试用

试用阶段曾把六条 dataset 候选临时接入 lessons，形成4条设计、6条错误经验的历史快照。2026-10-08 根据14B修复证据，正式晋升过程赋值目标的变量声明经验 `procedural-assignment-variable-target`，其余5条撤回候选库。当前运行时目录为2条设计、3条错误经验，候选开关尚未实现；Skill关闭时经验库一并关闭。项目内的 `experience-review/reviews/procedural-assignment-variable-target.json` 保存诊断、修复差异与独立验证摘要，完整试用记录归档在dataset的Set2 14B开启组；当前目录编号为010，试用材料位于 `data/experience-raw/trial-provenance/`。原始实验的冻结快照保持其实际测试状态。

#### 2026-10-05：生成规则与经验适用范围

- **已接入：** 生成与修复规则补充了算术范围、符号、位映射、组合驱动、旧值/新值及声明保留。生成规则进一步明确：题目要求饱和加减时，扩宽计算本次结果、比较规定上下界、限幅后写回；题目规定的回绕模式继续保留。仅 `Model Instructions` 进入模型，维护参考不自动加载，器件、时钟和轮数沿用当前配置。
- **软件验证通过：** 设计检索要求每项必要特征有当前肯定需求支持。组合拼接经验追加组合逻辑前提，避免用于时序、混合或未知分类的拼接题；原条目的动作、证据和晋升记录保留。运行时测试确认适用指导进入实际模型上下文，不适用指导被省略，均只使用一次假模型调用。详见[设计检索](../skill-references/rtl-design-memory-retrieval.md)。
- **软件验证通过：** 静态检查共用屏蔽注释、字符串和转义标识符的代码视图；简单显式 ANSI 接口核对范围端点与 signed 属性，已知差异沿现有修复路由处理。复杂声明保留 unknown。详见[静态检查](../skill-references/rtl-static-check.md)。
- **效果待验证：** 当前生成样例上下文为 4656 字符、模型段 3421 字符；修复样例为 5814/3526 字符。新规则未完成同模型、同题集对照，尚无正确率、修复轮数或耗时改善结论。

#### 2026-10-03：独立的 Skill 开关

- 新增 `AGENT_SKILLS=on|off`，默认 `on`，启动时经 `config`、`bootstrap` 传入同一个求解器。
- 关闭时不读取 Skill 正文或两份经验目录，跳过经验检索及提取，不向模型附加 Skill 和结构化拆题指导；保留原题、接口、工具反馈、静态检查、验证、修复预算与发布条件。所有 Skill 文件保留。
- `AGENT_SELFTEST` 独立控制测试台，默认 `generate`，仍支持 `off/auto`；组合测试覆盖两个 Skill 状态、三种自测模式、工具可用性及冻结测试台的修复。
- 状态、模型调用归档与最终结果记录 `skills_enabled`，关闭时没有 Skill 调用，知识状态标为 `disabled`。这提供同一 Agent 的功能消融条件；尚未完成真实模型效果对照。
- 定向软件回归执行 91 项，88 项通过，3 项 Linux 专属测试跳过；使用假模型和假验证器。检查命令为 `python -X utf8 -B -m unittest tests.unit.test_skill_switch tests.unit.test_selftest tests.unit.test_runtime.RuntimeTests tests.unit.test_routing tests.unit.test_runtime_skills tests.integration.test_runtime_safety`。
- 默认开启测试台后，空回复 Mock 模型会在自测生成阶段停止；离线入口契约测试显式设置 `AGENT_SELFTEST=off`，保持该测试只验证入口契约。

*怎么确认这条技能真的有用，而不是碰巧。开关对照、样本量、结果差异。*

[填写]

*说明：技能包不必涉及大模型。确定性的校验脚本与结构化的踩坑清单同样计分，标准在于
他人能否复用。*

**已经核对的内容：**

- 路由及状态处理定向测试共 102 项：99 项通过，3 项 Linux/WSL 专用测试跳过。
- 另对三轮上限、静态错误修复、超时分类和空回复做 6 项模拟测试，全部通过，耗时约 0.94 秒。使用模拟模型和验证器，没有调用 API 或 Vivado。
- fadd 真实运行中已确认生成 Skill 加入模型上下文，主流程完成；独立测试为 0/214 次不匹配。
- dff8r 真实运行已触发错误检索和第二轮修复请求，但中途停止，不能计作修复成功。
- 尚无同一批题、同一配置的 Skill 开关对照，也没有完整真实三轮成功修复的成绩记录。下一步应保留初版和最终版各自成绩，再判断生成指导、修复或经验分别产生的作用。

---


#### 2026-10-16：语法检查和修复反馈改进

- 已接入：用 slang 替换括号和关键字配对检查。工具放在 `agent/tools/`，由启动层传给求解器；报错和日志保存在当前候选目录。
- 已接入：修复输入保留编译器报错、相关代码和补充说明；多条报错一起提供，重复返回旧代码时保留完整题目和当前报错。
- 已接入：错误经验增加负数常量写法和六类结束关键字修复，按当前报错选择，Skill 关闭时不附加。
- 已改进：饱和加法检查限定顶层完整表达式，用具体反例说明溢出，并保留原来的比较上限。
- 实现和检查入口：`agent/tools/slang.py`、`agent/context/observation.py`、`agent/context/prompts.py`、`tests/integration/test_slang_tool.py`、`test_negative_literal_knowledge.py`、`test_closure_knowledge.py`。
- 验证：相关检查 225 项通过、3 项跳过，两项经验 5 项通过；全量回归仍有 10 处断言失败、2 处异常。输出增加示例后，旧格式断言尚未处理。
- 后续：处理回归问题，比较同一批题目的得分、修复成功率和耗时，检查比赛环境的离线依赖。简要说明见[本次改进](../branch-improvements-20261016.md)。

#### 2026-10-17：整合专项知识、静态检查与声明修复经验

- 团队已有能力与本分支适配：BCD 加一、串行发送、握手超时专项包通过 `agent/solver/stages.py` 的特征、`agent/context/runtime_skills.py` 的注册和选包进入生成及修复；仍限制至多两个专项包。阶段职责、工具反馈和候选发布继续沿用原有接口，没有新建求解入口。整合取舍见[前四项记录](../integration-first-four.md)和[修复提示词记录](../integration-step-five.md)，不将团队能力记为本人独立新增。
- 静态检查沿用 slang 语法检查及 `agent/tools/rtl.py` 的需求语义检查；保留合法扩宽、分支覆盖与流水状态，明确缺陷才进入修复。透明锁存器许可随冻结的验证计划传给原生与 Windows 后端，工具层不重新决定策略。修复知识只处理已证实缺陷，保留完整父源码和原有补丁合同。
- 当前工作树补充序列检测的肯定关系识别，排除发送数据、并行字比较、否定和分句拼接；生成包明确历史窗口位宽、首个合法匹配的计数边界与 FSM 接受沿。重试包区分 WAIT/GAP，说明输出与目标状态同沿更新、连续确认和计数边界；常驻规则区分高电平资格与上升沿资格。这些是已接入的模型指导，未证明真实模型得分提升。
- 已有 `procedural-assignment-variable-target` 经验扩展到确切的 slang `AssignToNet` 诊断，保留原 Vivado 路径与修复动作。新集成测试通过真实 pyslang 检查组合/时序赋值、声明修正、合法 net 输出及错误归属、版本、工具、阶段等排除条件，并验证经验进入修复消息；未调用模型或 Vivado。
- 本次命令：设置 `FODEX_TEST_STATIC_PYTHON` 为当前 Python 后，运行 `python -B -m unittest tests.unit.test_runtime_skills tests.unit.test_runtime_error_knowledge tests.unit.test_specialist_pack_integration tests.integration.test_assign_to_net_knowledge`。81 项中 80 通过、1 失败、0 跳过；失败为已有 mod10 修复输入 9624 字符超过 8000 门禁，保留断言，不在本次 Git 交接中修复。日志在系统临时目录 `fodex-handoff-20261017/focused.log`。
- 边界检查 171 个模块无错误，维护指南 30 篇无坏链。前四项和第五项记录的全量回归及故障审计仍未通过，不能用本次聚焦检查覆盖该状态。模型客户端、HTTP 服务、部署文件和官方基线本次未修改，900 秒异步协议与本地模型部署仍待后续适配。

## 6. 实测结果

#### 2026-10-15：22题复测，开启组提高，关闭组未超过中午

已完成。选用中午同一批22道问题题，Qwen/Qwen3-14B、SiliconFlow、流式和thinking开启、温度0.6、top_p 0.95、top_k 20；每题360秒、最多3轮，Agent自测关闭。两组并行，每组内部逐题运行。独立reference/test仅在Agent退出后评分；断网中断舍弃，重跑结果替换，不覆盖正常模型失败。开启组Prob092已单独补跑，最终L1。

按L0/L1/L2/L3权重0/0.2/0.7/1汇总同22题：凌晨关闭7.2/22、开启1.4/22；中午关闭8.2/22、开启6.5/22；本轮关闭8.0/22（36.36%）、开启8.4/22（38.18%）。这是本地按等级汇总，不是官方平台成绩。下午仅共同5题：关闭1.8/5变为1.0/5，开启0.8/5变为1.8/5。题单专门包含历史失败，不能代表全量题集水平，也不能把单次变化归因于某一句提示。

代码已实现：`agent/tools/rtl_structure.py`检查支持范围内的关键字配对；`rtl.py`为字面括号错误给出具体表达式和修改要求；Vivado诊断与暂存源码核对后，由`model_repair_focus`把对应代码交给模型。提示不额外添加文件/行号字段，仍保留完整原题、源码和精确补丁协议。`candidate_duplicate`记录重复版本，首次重复在原有预算内再给一次修复机会，第二次重复或没有轮数时停止；不重复归档、验证相同候选。读取归档时保留原始换行，防止反馈与源码哈希不一致。这些能力沿用现有工具、上下文和求解器接口，没有新增求解入口。

两组共14个运行遇到静态或编译失败，修复后最终均通过独立编译，其中4个L3、10个L1。说明基础错误恢复有实际成功记录，但没有单独隔离提示、检查和重复处理的贡献。完整证据在dataset的`test/031-set5-prompt-22-off`和`test/032-set5-prompt-22-on`，逐题原因在各自`02_Agent错误记录.md`及`data/analysis/failure-evidence.json`；源码由两组`data/source`冻结。

### 6.1 测试环境

- **数据集：** [VerilogEval v2 / 其他题集，题量]
- **采样次数：** [每题生成次数]
- **硬件：** [GPU 型号与显存]
- **判定：** 本仓库 `selftest/`，Vivado 2026.1，`xczu3eg-sbva484-1-e`，5 ns

**2026-10-03 开发试跑配置：**

- 题集目录：`C:\Users\miyou\Desktop\verilog-eval-main\verilog-eval-main\dataset_spec-to-rtl`，156 份 prompt；参考 RTL 和原始测试台由独立评测流程使用。
- 本次产生了 fadd、vector2、dff8r 和 lemmings2 四题的调用记录。前三题来自小批量试跑，142 是后续单独检查；没有跑完整题集。原计划中的 fsm1s、count10 未执行。
- 模型为云端 `Qwen3.8-27B`；客户端 Python 3.13.7，Windows 原生调用 Vivado 2026.1。安装目录为 `E:/AMD/vivado/2026.1/Vivado`，器件为 `xczu3eg-sbva484-1-e`。
- 每题默认最多三轮，360 秒总预算、5 秒结束预留，输出上限 8192 tokens，上下文上限 60000 字符；`selftest=off`，`allow_unverified=false`。
- 硬件与云端模型精度未完整记录；本阶段不填写最终硬件配置或显存数据。

### 6.2 分级结果：方案与基线对比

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

**本阶段逐题事实，正式分级表暂不填：**

- **第 27 题 `Prob027_fadd`：** 一次生成并被选中；Agent 内部 DUT 检查通过。独立评测最初因临时 XDC 的 `foreach` 写法产生综合严重警告；修正评测配置后，用同一份代码重验，编译、展开、仿真和综合通过，0/214 次不匹配，没有再次调用模型。
- **第 4 题 `Prob004_vector2`：** 模型连接失败，没有生成代码；停止原因为 `model_error`。
- **第 41 题 `Prob041_dff8r`：** 首版编译报 `[VRFC 10-9336]`，输出 `q` 在 ANSI 端口声明后再次声明；进入第二轮修复请求后运行中断，无最终输出和成绩。
- **第 142 题 `Prob142_lemmings2`：** 约 157 秒后模型连接失败或超时；没有生成 RTL，没有进入静态检查、Vivado 或修复，最后保存空答案。

这些记录说明若干流程已实际到达。尚未运行完整官方评分流程，也没有对应 baseline 数据。

### 6.3 pass@1 与 pass@5

| 指标   | 方案 | 基线 |
| ------ | ---: | ---: |
| pass@1 | [值] | [值] |
| pass@5 | [值] | [值] |

*两者的差值反映方案的稳定性。差值大说明方案对采样运气的依赖高，值得在 6.5 里分析。*

尚无 pass@1、pass@5 结果。三轮修复预算不等于五次独立采样，少量成功或连接失败也不能换算为全题集 pass@k。

### 6.4 墙钟

| 项           | 数值   |
| ------------ | ------ |
| 单题平均     | [秒]   |
| 单题最长     | [秒]   |
| 全题集总时长 | [时长] |
| 测量所用硬件 | [型号] |

**单次调用耗时记录：**

- fadd：模型 9.005 秒，输入/输出为 2324/156 tokens；Agent 入口子进程 92.334 秒，内部 solve 91.673 秒。原始外层评测耗时 161.29 秒，包含首次独立评测；后续纠正 XDC 的重验另有记录。
- vector2：按 trace 时间戳计算，模型等待约 152.548 秒，Agent 入口 153.094 秒；请求失败，没有返回 token 用量。
- dff8r：首轮模型 15.946 秒，2352/272 tokens；第二轮只留下请求开始记录，没有完整单题耗时。
- lemmings2：Agent 入口 156.901 秒，内部 solve 156.164 秒；请求失败，没有返回 token 用量。

以上是不同完成状态下的单次记录，不求平均，也不作为完整题集耗时。fadd 中模型时间明显小于总时间，后续应分别统计模型、工具启动和验证耗时；142 的主要等待发生在 API 阶段。

### 6.5 结果分析

#### 2026-10-19：Prob008 prompt-too-long 修复正式复测

- 数据集归档：`026-prompt-too-long-off`、`027-prompt-too-long-on`，均位于 dataset 的 `test/`；与前次024/025实验在冻结配置中关联。每组只完整生成并独立评分Prob008，先关闭组、60.02秒后开启组。其他全量实验并行运行，耗时不作为无资源竞争的性能结论。
- 模型为 Qwen API `qwen3.8-27b`，流式及思考开启，temperature=0、top_p=0.95、top_k=20。时间900秒、最多3轮、输出天花板20480及上下文32768由Agent配置控制；dataset不设置独立思考长度。快照只叠加4个反馈/预算生产文件，未混入多位符号路由改动。
- 本地 Rubric 分（非官方）：关闭组100/100，Agent耗时276.8秒、3次模型调用；开启组100/100，312.3秒、2次模型调用。两组独立验证各1309个采样、零失配并通过综合。关闭组实际触发111条诊断归为3组，修复请求成功发出。
- 开启组内部停止原因为 `verification_unknown`，发布记录标为未验证，独立评分后确认通过；内部异常仍需按原始记录定位，不能写成内部验证全部成功。本次证明该重复诊断场景可以继续修复，不证明全题集收益或Skill因果增益。
- 原始证据入口为各实验 `data/config/config.json`、`data/results/summary.json`、`data/results/Prob008.independent.json` 和 `data/runs/Prob008/`。凭据和完整私有题面不写入此报告。


**增益的来源：** *方案相对裸跑多出来的分，具体是哪一环带来的？是自我验证把 L2 提到了
更高一级，还是技能包消除了某一类固定错误？*

[填写]

**稳定性：** *pass@5 与 pass@1 的差值说明了什么？*

[填写]

**本阶段分析：** 现在可以说明 Skill 加载、静态检查、真实工具调用、修复请求和失败退出都已有对应证据；还不能说明正确率相对 baseline 提高了多少。网络失败和中断样本单独记录，保留首次生成结果和最终结果，有助于后续定位收益或退化来自哪里。

---

## 7. 复现说明

### 7.1 构建

```bash
[完整的构建命令]
```

本次工作没有构建最终提交镜像。开发检查基于上述代码版本和本地 Python 环境；最终构建命令待部署方案确定后填写。

### 7.2 启动推理服务

```bash
[serve/ 下脚本的调用方式与所需环境变量]
```

本次使用已经可访问的云端 API，没有启动本地推理服务。运行前由环境配置模型地址、模型名和密钥；凭据不写进脚本、提交或日志。模型切换通过现有启动配置完成。

### 7.3 单题运行与基线运行

```bash
./run.sh <input_dir> <output_dir>            # 产出 solution.v
./run_baseline.sh <input_dir> <output_dir>   # 基线，同一推理服务
```

**本阶段实际复现入口：** 临时 `batch_run.py` 调用仓库的 `scripts.run_bridge_benchmark.evaluate_problem`，把 prompt 交给 Agent，再用题集参考文件独立评估输出；142 用临时 `run_one.py` 单独检查路由。脚本及结果位于第 12.3 节的工作树外目录。上面的标准启动命令是报告模板，不能当作本阶段已完成 Linux/容器复现的证据。

### 7.4 自测复现

#### 2026-10-08：main #33 与本地优化的融合验证

以 `b00b1bdf` 为基础适配既有优化，保留 main 的声明修复工具、自测填表与修复预算。执行 `python -B -m scripts.closeout run --no-runtime-experience-sync`：959项，932通过、27跳过，81.898秒。边界检查137个模块无错误；文档检查30份指南无断链。使用假模型与工具替身，真实模型和Vivado未在本轮执行。

首次完整回归发现 `vivado-candidate-declaration-syntax` 的来源哈希与保留的证据RTL不一致。仅同步该条来源哈希，保留经验动作和一致性断言，完整重跑通过。原失败与复验日志保存在源码树外 `fodex-main-sync-20261008/incidents/`，复验文件为 `verification-20261008T120208-f09886c0.log`。后台题集使用独立冻结源码，未迁移本次改动。

#### 2026-10-07：最新 main 与本地优化的融合验证

当前基础为主分支 `e8b150c7f2483cf380788df21b222755af4cd267`。本地优化来自
更新前 `27eafe2136286e4374e9a0bdc6c0e90a35c84e00` 上的未提交改动，保留了
main 的配置式自测、统一候选经验收集和模型客户端请求格式。

使用 main 的固定依赖、`PYTHONUTF8=1` 和隔离的测试记录目录执行
`python -B -m scripts.closeout run --no-runtime-experience-sync`：922 项，
895 项通过、27 项因平台或真实工具配置条件跳过，耗时 79.291 秒。
随后执行 `scripts.closeout check`：两条本轮故障已关联复验证据，待处理项为零。
依赖边界检查 130 个模块，无边界或循环错误；本地文档链接和编码 Skill 路由检查通过。

最初失败涉及缺少 `jsonschema`、子进程默认编码、已有 Skill 测量夹具过期和
证据 RTL 的 CRLF 换行；原始失败日志继续保留。Skill 测量更新前确认源码与
同步前备份一致，原题和接口投影未改变，8,000 字符断言保留。
未调用真实模型或 Vivado，也未同步发布运行时经验。完整验证日志在源码树外
`fodex-main-sync-20261007-212508/incidents/verification-20261007T133334-1609a63b.log`。

#### 2026-10-07：当前实现的离线回归

基于 `27eafe2136286e4374e9a0bdc6c0e90a35c84e00` 加本地优化，使用
`python -B -X utf8 -m scripts.closeout run --incidents-dir <本轮记录目录> --runs-dir <本轮运行目录> --no-runtime-experience-sync`：
执行 484 项，459 项通过、25 项因平台或真实工具配置条件跳过，耗时 62.061 秒。
`python -B -X utf8 -m scripts.check_boundaries` 检查 109 个模块，无依赖边界或环路错误；
`python -B -X utf8 -m scripts.check_docs_links` 检查 28 份指南，无失效本地链接。
本轮没有调用真实模型或 Vivado。软件回归不替代 RTL 独立功能评分。

- 环境自检通过：[ ] 是 [ ] 否
- 参考实现判到满级（`--reference`）：[ ] 是 [ ] 否
- 报告中的分级结果可复现：[ ] 是 [ ] 否

上述最终自测项仍待统一环境确认。本次已经执行的定向命令：

```powershell
python -X utf8 -B -m unittest tests.unit.test_runtime.RuntimeTests tests.unit.test_runtime_skills tests.unit.test_selftest tests.unit.test_agent_tools tests.integration.test_runtime_safety tests.contract.test_artifacts tests.contract.test_windows_bridge
python -B -m scripts.check_boundaries
python -B -m scripts.check_docs_links
git diff --check
```

记录结果：定向测试 99 通过、3 跳过；边界检查 83 个模块、0 错误；文档检查 28 篇指南、0 失效本地链接；差异检查通过。它们来自接入后的验证，本次整理素材没有重新调用模型或 Vivado。全量回归仍有失败，见第 8.3 节。

#### 2026-10-04：本轮离线检查

使用假模型和验证器，`LLM_BACKEND=mock`，临时目录及运行/故障记录均放源码树外。实际命令：

```powershell
python -X utf8 -B -m unittest tests.unit.test_agent_tools tests.unit.test_context tests.unit.test_routing tests.unit.test_runtime_skills tests.unit.test_runtime.RuntimeTests tests.unit.test_skill_switch tests.unit.test_selftest tests.integration.test_runtime_safety tests.contract.test_artifacts
python -B -m scripts.check_docs_links
python -B -m scripts.check_boundaries
```

共 182 项，用时 15.011 秒：178 通过、1 失败、3 项平台测试跳过。失败为 `test_startup_defaults_on_and_freezes_explicit_mode`：保留的既有 `agent/config.py` 改动把 Skill 默认值设为 `off`，main 测试仍预期 `on`；本轮未改回，也不将该回归报告为全通过。另检查 28 篇指南无坏链、94 个模块无依赖边界或循环问题。日志：`C:\Users\miyou\AppData\Local\Temp\fodex-ross-check-550938c35b3e48f8a1ebc1741f1cc967\unittest.log`。未调用真实 API 或 Vivado，这些检查不证明本轮指令的解题效果。

### 7.5 已知的环境依赖

#### 2026-10-05：优化版本的软件检查记录

`PYTHONUTF8=1` 下执行 `python -X utf8 -B -m unittest tests.unit.test_design_guidance_conditions tests.unit.test_runtime.RuntimeTests tests.unit.test_runtime_skills tests.unit.test_experience_catalog tests.unit.test_routing`，117 项通过（9.089 秒）；28 篇指南无坏链、97 个模块无依赖边界或循环错误。使用假模型和验证器，未请求真实 API 或 Vivado。

完整 `scripts.closeout run` 执行 369 项（48.645 秒），9 个失败、6 个错误、17 项跳过，故障审计保留一条待处理记录。失败涉及此前已有的 Windows 进程/HTTP 连接、脚本路径、换行和本地默认 Skill 开关差异；HTTP 失败的具体请求位置会变化。整套检查未通过，不能用定向检查替代。检查日志保留在源码树外，本节仅记录可追溯的软件验证范围。

*断网沙箱中运行所需的一切都必须打进镜像。列出容易遗漏的项：权重路径、缓存目录、
临时目录（注意工程文件不要落在网络存储上）、需要显式关闭的算子库等。*

[填写]

本次依赖可访问的 AMD API、Windows 原生 Vivado 及其许可证和本地临时目录。实际日志放在工作树外；云端同步只包含文档摘要，队友在其他机器上不能直接访问这些本机绝对路径。正式评测前需要另行保留可交接的日志包，临时目录也应避免被系统清理。

---

## 8. 失败分析

#### 2026-10-15：语法修好后，功能和输出格式仍有问题

最终关闭组5题L3、15题L1、1题L0、1题生成失败；开启组5题L3、17题L1。32个L1实现中23个存在读取旧寄存器值或额外延迟一拍的问题。例如Prob091题目要求更新history时同拍输出新history的1位数量，代码却在`history <= ...`之后读取旧history。其余明确缺陷包括Prob085关闭组的remaining未赋值、Prob116开启组的count未赋值、位反转写错、阈值比较旧计数、拼接位宽被截断和状态表抄错。

精确的禁止注释规则已恢复且实际发送，但关闭组16份、开启组17份最终代码仍有注释，不能称为格式问题已经解决。关闭组Prob112正常HTTP响应后因length截断，输出解释和不完整草稿，属于模型生成失败，不按断网舍弃。工具创建C目录失败等环境记录与候选错误分开；独立评测结果不回灌求解器。

开启组Prob092第三次修复URLError的原记录曾混入普通结果，复核后移出并只补跑此题；正常网络结果为L1。该记录提示外部恢复判断还须考虑“已有候选后修复断网”，不能只看空提交。这里记录问题，未在本次源码提交中修改dataset测试脚本。

#### 2026-10-05：服务错误响应与轨迹脱敏

状态：本地回环 HTTP 软件测试已验证。`serve/api.py` 提前拒绝鉴权、路径、
内容类型或超大请求时，未读请求体曾导致客户端连接被重置，收不到预期错误。
修复保留原拒绝顺序和状态码，先发送响应并半关闭写端，再以 64 KiB、0.1 秒
双上限清理未读数据，避免无限等待请求体。正常解题请求不增加这一等待。

`serve/service.py` 原来的字面替换无法遮掉 JSON 转义后的 Windows 路径。
现在同时处理原文、JSON 转义和 ASCII 转义形式；测试覆盖嵌套凭据中的引号、
反斜杠和中文，并确认返回 JSON 可解析、安全 baseline 轨迹保持原样。
对应证据为 `tests/integration/test_service.py` 与 `test_service_edges.py`。

当前优化工作区的软件回归在 Windows 共 368 项：346 通过、22 跳过；
Linux/WSL 共 368 项：359 通过、9 跳过。WSL 补测最终转义凭据夹具 1 项通过，
另行核对路由、加载及 Skill 开关 64 项通过。测试使用假模型、假工具与本地
回环 HTTP；真实 Vivado/Windows bridge 未配置，WSL 缺少可选 Matplotlib。
这些结果证明软件行为在所测范围内符合断言，不代表真实模型得分提升。
原版和优化版的同模型、同题集效果对照仍待完成。

完整日志保留于工作树外的 `remaining-tests-20261005/` 归档，关键文件为
`verification-20261004T191236-b6bd739e.log`、
`verification-20261004T190935-4fdf28a9.log` 和
`remaining-wsl-redaction-final-20261005.log`；此前失败记录继续保留。

#### 2026-10-05：模型响应异常与跨平台复核

状态：本地 HTTP 回归已验证。[模型客户端](../../agent/models/chat.py) 原先未捕获 HTTP 分块响应截断时的 `IncompleteRead`，异常会越过统一的 `ModelError` 处理；现在沿用已有传输失败分支返回脱敏错误，不增加自动重试。用量字段原先通过 `usage or {}` 处理，误将空列表、false、零和空字符串当成缺失用量；现在仅在缺失或 null 时使用空对象，其他非字典值仍按协议错误拒绝。

[传输测试](../../tests/unit/test_agent_tools.py) 使用本地服务复现真实分块截断，核对不泄露响应内容且只请求一次，并覆盖正常、缺失和异常用量。修复前出现 4 个断言失败、1 个异常；修复后模型传输、运行时与轨迹安全检查共 52 项：46 通过、6 跳过。轨迹、批测汇总和桥接请求读取显式使用 UTF-8，与写入格式一致，避免 Windows 默认 cp936 导致解码失败。

当前完整软件回归共 371 项：Windows 349 通过、22 跳过；WSL 362 通过、9 跳过。Windows 故障审计通过；WSL 仍保留一次启动取消测试在 8 秒内未收到本地模型请求的待调查记录，后续重跑通过但根因未确认，故事件审计仍未通过。软件测试结果与事件审计分别记录。真实模型服务、真实 Vivado 和优化版得分收益尚未验证。

证据保留在源码树外的 `project-audit-20261005/`：`transport-before-fix.log`、`transport-after-fix.log`、`pre-task-windows.log`、`pre-task-wsl.log`。Python 3.10/3.13 静态检查均只保留固定 `baseline.py:94` 的原有可空内容提示；官方 baseline 与两份固定入口脚本保持原样。

**本节是工程质量项的评定重点。**

### 8.1 仍然做不出来的题目类型

| 题目类型 | 卡在哪一级 | 原因判断 |
| -------- | ---------- | -------- |
| [类型]   | [级别]     | [机制]   |
| [类型]   | [级别]     | [机制]   |

*「卡在哪一级」用分级表述。「原因判断」要具体到机制：是模型写不对同步复位的优先级，还是上下文放不下题面里的时序描述，还是重试策略在某类错误上会震荡。*

目前样本不足以归纳“哪类题仍然做不出来”，所以上表不填题型能力结论。现有具体失败是：dff8r 的重复声明属于候选编译错误；vector2、lemmings2 属于模型连接失败；fadd 的首次综合问题属于外部评测约束写法。三者处理方式不同。

### 8.2 尝试过但无效的改进

| 尝试的做法 | 预期效果 | 实际结果 | 为什么无效 |
| ---------- | -------- | -------- | ---------- |
| 在独立评测 XDC 中用 foreach 遍历时钟端口 | 用一段脚本处理不同题目的时钟 | fadd 功能测试通过，但综合出现 Designutils 20-1307 严重警告 | 该 XDC 写法不受支持；组合题不加时钟，时序题改用直接 create_clock 后，同一 fadd 候选重验通过 |
| 用通用关键词判断超时或许可证故障 | 让环境问题尽早退出 | 普通变量名也可能触发停止，阻断代码修复 | 关键词范围太宽；已改为结构化执行状态和明确许可证报错，并补定向测试 |

*这一栏对后来者的价值高于成功案例。已知无效的路径能让别人少走弯路。*

**另外保留的取舍和问题：**

- 原来独立的通用知识手册与阶段规则、经验目录存在内容重叠，团队改为两个经验目录加按阶段规则。目前只有组织调整依据，没有删库前后的耗时或正确率对照。
- 队友报告自生成测试台可能导致正确答案被误判。本轮先关闭自测检查接入情况，尚未验证原先成绩下降的具体原因；不能把这一观察写成已经完成的定量对照。
- fadd 首次失败证据保留，修正结果追加在 `evaluation-retry/`；旧批次 `report.md`、`summary.json` 仍含首次失败状态，汇总时应使用追加重验记录。

### 8.3 方案的边界

*在什么条件下这套方案会失效？换一个题目分布、换一个模型、换一个显存预算，哪一部分
最先崩掉？*

[填写]

**目前的实现边界：**

- 拆题主要依赖正则和关键词，结构化需求只取前 100 个非空行，表格、波形及跨句时序理解尚不完整；生成模型仍收到完整原题。
- 经验检索按特征和目录顺序选择，尚无完整语义排序和合并；当前可用的已晋升经验为零。
- 经验提取只覆盖较窄的错误修复场景：父候选失败、子候选验证通过、有诊断与归档，且改动较小（当前最多 20 行差异）；最多形成一条待审查错误经验。通用设计模式提取、完整去重及晋升执行器尚未完成。
- Skill 正文和代码字段还需继续对照，例如生成规则的 `basis.design_guidance_ids` 与当前归档的 `basis.guidance_ids`；写了规范不代表执行器已覆盖全部条款。
- `references/` 未自动进入模型上下文，不能假设其中规则均已被模型读取；自生成测试台质量、完整路径的时钟约束和本地模型切换仍待评估。

**软件回归遗留：** 一次全量回归执行 222 项，8 个断言失败、8 个错误、17 项跳过，故障审计还有 1 条待处理记录。使用改动前代码建立对照后，涉及的 14 个不同失败测试方法均能复现失败，包含 Windows 换行/路径、基线字节哈希、平台信号及 HTTP 连接等问题。对照只说明这些失败并非本次修正后才出现，不代表已修复；完整回归尚未通过。定向路由测试的通过结果与这些遗留问题分别保留。

---

## 9. 创新点总结

*与「把模型接上工具跑一圈」这个基线做法相比，本方案实质上不同的地方在哪里。
每条都应能对应到第 6 节的某个数字，否则只是主张。*

1. **[创新点]：** [描述，以及它对应哪个实测结果]
2. **[创新点]：** [描述]

可先保留两项工程设计素材，后续有对照数字后再确定是否作为创新点：

- 分阶段显式调用 Skill，按候选身份和工具诊断决定是否修复；用有限轮数与统一时间预算控制求解。
- 将设计经验、错误经验和单题证据分开，经验经过审查后供后续运行使用。目前完成了目录与读取规则，尚未证明跨题积累收益。

---

## 10. 结论与展望

### 10.1 达成度

*对照 1.1 设定的目标，逐条说明达成情况。没达成的也写。*

[填写]

- **已完成初稿：** 在已有架构上完善 12 项 Skill 及配套资料；调整知识目录；补齐生成与修复的交接和门禁，沿用已有候选选择并修正输出保护；保留逐轮代码、诊断、阶段记录和最终输出。
- **已验证接入：** 定向软件测试通过，fadd 真实运行走完主流程并通过独立测试，dff8r 已真实触发修复请求，142 的连接故障按模型失败退出。
- **仍待队友接续：** Skill 内容质量和实际调用细节还需审查，测试台问题、经验晋升、本地部署和全题集成绩尚未完成。当前交付定位是接入初稿。

### 10.2 后续改进方向

#### 2026-10-15：交接给队友的当前范围

下一步只建议完善时序Skill：根据题目明确当前值、本次操作后的值和输出对应的时钟沿；可以组合与时序配合，也允许正确的单过程实现，不强制所有题三段式。已有旧值指导曾实际进入上下文，不能只重复加一句提醒就声称能解决。本段时序Skill尚未修改；新语法工具尚未接入；模型未微调；不新增Agent测试台。保留已精确的输出约束和具体语法反馈，用已出现问题的题检查下一次改动是否有效，避免扩大范围。

*如果再给一个月，先做哪一件？依据是什么？*

[填写]

1. 先由队友审查[接入交接](../skill-draft.md)，核对修复条件、三轮停止、模型上下文和状态处理。
2. 固定模型与工具配置，在小批量题上分别保存裸模型首版、Agent 首版、修复后结果；记录功能、综合、耗时与调用次数，再扩大到完整题集。
3. 重点复查模型测试台造成的误判，明确测试台错误与 RTL 错误如何识别；同时统一时钟约束。
4. 从已完成且证据充分的修复中整理经验，补齐晋升入口后再测检索收益；避免仅增加条目数量。
5. 最后换本地模型验证同一套入口和预算；是否微调由真实失败类型和对照结果决定。

---

## 11. 参考文献

[1] 团队[流程与接口总览](../skill-references/workflow.md)、[路由交接](../skill-draft.md)、[经验策略](../runtime-experience-policy.md)。本次实现与资料入口。

[2] [Agent Skills specification](https://agentskills.io/specification)。主文件元数据、职责说明及参考文件组织。

[3] [AMD ROSS](https://github.com/Xilinx/ross-ai-assistant) 与 [Vivado RTL lint Skill](https://github.com/Xilinx/ross-ai-assistant/blob/main/skills/vivado-rtl-lint/SKILL.md)、[resolution-guide](https://github.com/Xilinx/ross-ai-assistant/blob/main/skills/vivado-rtl-lint/resolution-guide.md)。用于阶段说明和按实际诊断组织处理指导。

[4] [rtl-skills](https://github.com/phamcuong21478/rtl-skills)：vdesign、vfill、varch、vflow、vdebug 和 DesignPatterns。用于需求覆盖、实现职责、调试和设计模式的组织。

[5] [rtl-agent-team SystemVerilog Skill](https://github.com/babyworm/rtl-agent-team/blob/main/skills/systemverilog/SKILL.md)、[lowRISC Verilog Coding Style](https://github.com/lowRISC/style-guides/blob/master/VerilogCodingStyle.md)。用于接口、类型、赋值、位宽和符号规则。

[6] [NVIDIA VerilogEval](https://github.com/NVlabs/verilog-eval)、[sv-generate](https://github.com/NVlabs/verilog-eval/blob/main/scripts/sv-generate)、[count_failures.py](https://github.com/NVlabs/verilog-eval/blob/main/count_failures.py)。用于 spec-to-RTL 输入输出及编译、仿真、超时分类。

[7] [NVIDIA RTLFixer](https://github.com/NVlabs/RTLFixer)。用于原代码、工具反馈和检索指导共同参与修复的思路。

[8] AMD [UG901 SystemVerilog Support](https://docs.amd.com/r/en-US/ug901-vivado-synthesis/SystemVerilog-Support)、[Latches](https://docs.amd.com/r/en-US/ug901-vivado-synthesis/Latches)、[UG900 Simulation Flow](https://docs.amd.com/r/en-US/ug900-vivado-logic-simulation/Simulation-Flow)。语言与工具流程依据。

[9] [Verible lint](https://chipsalliance.github.io/verible/verilog_lint.html)、[Verilator diagnostics](https://verilator.org/guide/latest/warnings.html)。诊断分类资料；本次未把这两个工具加入运行链。

[10] [LangChain memory overview](https://docs.langchain.com/oss/python/concepts/memory)、[Voyager SkillManager](https://github.com/MineDojo/Voyager/blob/main/voyager/agents/skill.py)。用于区分单次状态与跨运行经验、组织经验存储；没有引入其运行框架。

[11] 竞赛[参考仓库](https://gitee.com/Vickyiii/rtlagent2026)、[API_CONTRACT](https://gitee.com/Vickyiii/rtlagent2026/blob/main/docs/API_CONTRACT.md)、[SCORING](https://gitee.com/Vickyiii/rtlagent2026/blob/main/SCORING.md)。前期整理时接口和评分页面未能读取；本次记录依据本地代码和原始运行日志，最终报告需重新核对官方要求。

以上汇总前期已整理的资料和采用范围；各 Skill 的中文说明中保留更具体的链接。当前表述不代表重新核验了远端页面版本。

---

## 12. 附录

### 12.1 关键代码清单

*智能体控制流与技能包中最能体现设计的片段。完整代码在方案包里，此处不必重复。*

- [runtime.py](../../agent/solver/runtime.py)：阶段顺序、修复门禁、轮数与时间预算、最终选择。
- [stages.py](../../agent/solver/stages.py)：拆题、经验检索、失败分类和经验提取。
- [runtime_skills.py](../../agent/context/runtime_skills.py)、[prompts.py](../../agent/context/prompts.py)：固定 Skill 加载和模型上下文。
- [main.py](../../agent/main.py)、[bootstrap.py](../../agent/bootstrap.py)、[config.py](../../agent/config.py)：入口、截止时间和环境组合。
- [candidate.py](../../agent/tools/vivado/candidate.py)：DUT 工具检查、反馈摘要和许可证故障识别。
- [比赛 Skill](../../skill/rtl-solving-workflow/SKILL.md)、[设计经验](../../skill/rtl-design-memory-retrieval/experiences/lessons.json)、[错误经验](../../skill/rtl-error-memory-retrieval/experiences/lessons.json)。
- [runtime 测试](../../tests/unit/test_runtime.py)、[Skill 测试](../../tests/unit/test_runtime_skills.py)、[工具测试](../../tests/unit/test_agent_tools.py)：本次门禁和状态处理的相关覆盖。

**开发节点（用于追溯，按实际 diff 记录）：**

- `b257086`：已有 12 项 Skill 初稿；`409f4c0`（10-02 17:05）已建立分阶段运行时、Skill 加载和交接基础。
- `01869d6`（10-03 01:03）：本轮完善 Skill 内容及参考资料，移除独立 knowledge 并调整两个经验目录。
- `3be312c`（10-03 01:27）：实际修改 13 份中文 docs，整理交接语言。
- `72c7790`（10-03 01:54）：收紧修复门禁、补齐静态失败诊断与修复交接、候选身份核对、观察记录传递和需求编号映射。
- 随后完成四项状态修正及对应测试：`30e2d1b` 统一时间预算，`710ef7d` 修正故障分类，`1be1b2c` 保留验证状态，`cbec25d` 保护已发布答案。当前材料没有把已有框架计为本轮从零开发。

### 12.2 完整分级结果

*逐题的级别表，或指向方案包中结果文件的路径。*

尚未形成全题集分级文件。本次可核对的结果是：fadd 独立参考测试和综合通过；vector2、142 为模型连接失败；dff8r 中途停止。最终汇总时从对应运行归档取结果，不从题号或代码文本相似度判断质量。

### 12.3 关键的运行记录

*最能说明问题的几段 `trace.jsonl` 摘录：一次成功的修复循环、一次失败的震荡。
这些记录同时是工程质量项与作弊复核的依据。*

**A. 状态修正的软件验证，2026-10-03：**

```text
C:\Users\miyou\AppData\Local\Temp\fodex-state-fix-135b2b1c74804e38a7f63aca569d8533\
  incidents\verification-20261002T181137-db8e75f1.log
  incidents\incident-20261002T181137-db8e75f1.json
  baseline-check.json
  baseline-failures.log
  baseline-http-repeats.log
  baseline-comparison.json
```

日志名中的 UTC 日期为 10 月 2 日，对应北京时间 10 月 3 日。这里的 `baseline-*` 是“修改前软件回归对照”，不是裸模型竞赛分数。

**B. 小批量 API 试跑，2026-10-03，02:37 起：**

```text
C:\Users\miyou\AppData\Local\Temp\fodex-api-20261003-s8xtearr\
  batch_run.py
  Prob027_fadd\solve\solution.v
  Prob027_fadd\solve\trace.jsonl
  Prob027_fadd\solve\runs\8ca8af9aad9f4b929c9fe3f9847d6ba7\
  Prob027_fadd\evaluation-retry\record.json
  Prob027_fadd\evaluation-retry\vivado\result.json
  Prob004_vector2\solve\
  continuation\Prob041_dff8r\solve\
  incidents\xdc-loop.json
```

fadd 的记录顺序为：生成 → 静态通过 → DUT 检查通过 → 选择第 1 版 → 输出 → 经验提取。内部结果是 `dut_checks_passed_function_unverified`；独立追加评测记录 `success=true`、`new_model_calls=0`、`mismatches=0`、样本数 214。XDC 故障已通过同一候选的重验核实修正。工具记录另注明 `timing_closure=not_verified`、`bitstream_ready=false`，本次没有完成时序收敛或板级验证。

dff8r 的记录顺序为：首版生成 → 编译失败 → 错误经验检索 → 第 2 轮模型请求开始。随后运行中断，没有修复返回和 `solve-result.json`。这是“真实触发修复”的证据，不能用作“真实修复成功”的证据。

**C. 第 142 题单独检查，2026-10-03 约 02:50–02:53：**

```text
C:\Users\miyou\AppData\Local\Temp\fodex-route142-20261003-m5_bpp58\
  run_one.py
  summary.json
  execution.json
  review.md
  routing-checks.log
  solve\trace.jsonl
  solve\solve-result.json
  solve\runs\5dae1197c4914ab9b8c98c41a82387c9\
```

轨迹已到达工作流、初始化、拆题、设计检索和生成；模型返回 `Model connection failed or timed out` 后进入选择及经验提取。最终 `stop_reason=model_error`、`selected_attempt=null`、`verification=not_run`。`SolveState.complete` 表示本次流程结束，不表示题目解对。

补充 6 项离线路由检查全部通过，用时 0.938 秒；具体测试名如下，原始输出在 `routing-checks.log`：

```text
test_three_rounds_route_generation_then_two_repairs
test_three_failed_rounds_do_not_start_a_fourth
test_wrong_module_repaired_before_tool_call
test_nonactionable_static_failure_stops_before_repair
test_timeout_is_not_misclassified_as_candidate_repair
test_empty_repair_reply_keeps_archived_parent_for_next_round
```

目前没有完成的真实修复成功轨迹或失败震荡案例；后续实测时继续在本节追加。以上目录是本机证据位置，未把临时运行数据加入 Git。

**D. 补充实际路由表，2026-10-03：**

- 队友审查指出，原来的阶段选择散在 `runtime.py` 中，没有集中路由表。新增 [routing.py](../../agent/solver/routing.py)，统一登记阶段、Skill、执行方式、结果字段、结果对应的下一阶段和收尾阶段，由现有运行时实际读取。
- 沿用原接口：静态结果读 `status`，Vivado 结果读 `outcome`；初版与修复读正式 `candidate-attempt.json` 的 `generated/repaired`。首次回归发现运行摘要没有候选状态，改为读取正式交接记录后通过。
- 继续使用现有执行函数、模型接口、三轮预算、候选身份检查和归档格式。生成与修复正文交给模型，其余阶段由 Python 执行。经验晋升仍是题外阶段，尚未增加执行入口。
- `docs/skill-references/` 是丰富 Skill 时的资料来源与适配说明；原 `routing.md` 移到 [skill-draft.md](../skill-draft.md)，作为开发交接文档。比赛运行不依赖 docs。
- 本次新增 5 项路由测试，覆盖交接字段、修复门禁、路由表改变是否影响实际执行、以及没有 docs 时的生成和修复。相关回归共 107 项，104 通过、3 项 Linux/WSL 专用测试跳过，用时 8.344 秒。没有新增真实 API 或 Vivado 调用。
- 日志：`C:\Users\miyou\AppData\Local\Temp\fodex-routing-table-check-_xkb8nub\regression.log`。执行命令如下：

```powershell
python -X utf8 -B -m unittest tests.unit.test_runtime.RuntimeTests tests.unit.test_runtime_skills tests.unit.test_routing tests.unit.test_selftest tests.unit.test_agent_tools tests.integration.test_runtime_safety tests.contract.test_artifacts tests.contract.test_windows_bridge
```


---

## 2026-10-03 开发记录：9B set_01、Skill 初稿及基线对比

记录人：lxm。本记录追加于前期 Skill 初稿与小批量接入记录之后。下列阶段按本次工作先后排列；未留存精确时间的步骤不补造时刻。开发环境为本地 Windows/WSL，模型通过云端服务调用。

## 1. 为什么做这轮实验（REPORT 1、2、4）

前期已建立阶段 Skill、显式路由和候选修复，但真实模型证据较少。队友观察到模型可能生成质量不足的测试台，因此本轮先明确关闭 Agent 自建测试台，考察仅接收题面时的代码生成、内部工具检查、反馈修复与最终输出。

求解与评价分开：每题 TXT 是 Agent 唯一题目输入；Agent 结束并冻结最终代码后，独立评测才读取参考与测试 SV。独立评测结果不回灌本题修复。这样可以观察实际能力，而不会把参考答案或官方测试当作求解提示。

## 2. 批测配置和版本（REPORT 3、6.1、7）

| 项目 | 本轮记录 |
| --- | --- |
| 题集 | 自编 VerilogEval_10_Sets_20261003/set_01，156 题 |
| 模型 | SiliconFlow `Qwen/Qwen3.5-9B`；本轮未测 14B |
| 客户端参数 | temperature=0，top_p=1，max_tokens=8192，context 上限 60000 字符 |
| 调用策略 | 每题一次任务，最多 3 轮候选生成/修复，总预算 360 秒 |
| 自建测试台 | `AGENT_SELFTEST=off` |
| Skill | 批测冻结版本中按阶段启用；当前开关版源码是后续另一份检查快照 |
| 工具 | Vivado 2026.1，xczu3eg-sbva484-1-e，5 ns；并发 2 |
| 版本依据 | 批测源码快照及 source-manifest；记录的提交为 `18efc1afabd2a7a328191d06b98dadfcec526740`，具体内容以冻结文件哈希为准 |
| 未取得 | 远端模型精度、权重版本、GPU/显存、实际思考开关行为；没有本地部署性能结论 |

归档中保留 config、源码压缩包、脚本、官方评测文件及其哈希。API 密钥不进入开发记录。

## 3. 首轮完成与补测停止（REPORT 6、8.2、12）

首轮 156 题全部形成记录：48 L3、26 L1、82 L0。82 个 L0 中，77 个为模型/API 问题，4 个为候选编译或重复候选失败，1 个为工具环境问题。

模型/API 问题包括 68 次连接失败或超时、1 次 HTTP 503、8 次 HTTP 402。曾按用户当时授权对 API 故障题启动补测，37 次已完成请求全部为余额不足的 HTTP 402，没有新的有效模型输出；随后按用户要求停止，另有两题中断。补测没有合并成首轮改善成绩，也不再继续。

首轮报告后来发现中文被写成问号，已修复报告生成内容并输出 UTF-8 BOM 版本。原始 JSON 的统计依据保留，不能通过修改文字改变失败类别或成绩。

## 4. 从交付结果转向解题能力分析（REPORT 6.4、6.5、8.1）

用户要求把 API 故障排除后分析 Agent 能力，不再逐题铺开。因此使用三个明确分母：全套 156 题的 30.77%；排除模型/API 故障后 79 题的 60.76%；再单列工具问题后 78 题的 61.54%。代码没修好的 4 题仍计入能力失败。

| 能力样本 | 有效题 | 通过 | 通过率 |
| --- | ---: | ---: | ---: |
| 组合逻辑与算术 | 58 | 39 | 67.24% |
| 时序数据通路与控制更新 | 19 | 8 | 42.11% |
| 后段状态机任务 | 1 | 1 | 样本不足，不作整体结论 |

26 个功能错误按主要原因分为：位宽、符号和数值语义 13；状态更新及优先级 7；条件、映射与递推方向 6。主要表现为先截断后比较、无符号数判断负数、模 10 写成截低位、非阻塞赋值读取旧状态、无条件赋值覆盖复位及保持。

有效样本中单轮 51 题通过 29，多轮 27 题通过 19。均值耗时分别为 106.71 秒和 149.31 秒，整体平均 121.46 秒、中位数 116.63 秒、最长 303.88 秒。模型累计平均 68.62 秒，工具平均 52.23 秒。不同题组不能直接拿通过率差证明修复的因果效果。

**收获：** 基础 RTL 转写可用，反馈修复已有真实成功记录；主要缺口在能编译之后的精确语义。边界错误很少也会造成整题失败，不能用“大部分向量通过”替代最终正确。

## 5. 显式门禁与实际调用审查（REPORT 4、5.3、7.4）

检查了 Skill 白名单、路由表、模型上下文和交接证据。`routing.py` 决定阶段跳转，`runtime.py` 检查候选身份、轮数、时间与发布证据。生成、修复使用 Skill 正文，其余阶段由宿主代码执行。

| 证据 | 结果及含义 |
| --- | --- |
| 首轮真实轨迹 | 156 题有结束事件、最终哈希一致；1392 条 Skill 调用，30 题进入修复 |
| Windows 本地测试 | 103 项：97 通过、1 失败、1 错误、4 跳过；异常涉及 Bash 路径和目录清理 |
| WSL 原工作区 | 脚本 CRLF 启动失败，基线原始字节哈希失败；执行中断，不给完整通过结论 |
| 独立 Linux 副本 | run.sh、run_baseline.sh、baseline.py 仅转换 LF 后，148 项全通过，31.072 秒 |
| 边界扫描 | 87 个模块，0 个依赖边界/循环问题 |

148 项包括完整服务调用、失败修复、Skill 开关、测试台冻结、无证据发布拒绝、超时及进程清理。使用模拟模型与工具，不是 148 道真实题通过。检查副本和批测快照也不是同一个源码版本。

原工作区的入口问题未在本次修复。当前代码默认测试台 `on`，历史批测明确 `off`。旧记录出现 `auto/generate` 是当时版本状态，本次追加说明新观察，不覆盖历史文字。

当前已晋升经验条目数为 0，经验检索被调用不等于已有经验增益；经验晋升仍在解题循环外。

## 6. 接入队友基线，做同题比较（REPORT 5.3、6.2、6.3、6.5）

队友提供同模型 set_01 抽样报告：50 题，各 3 次独立生成。逐行重算得到 39 L3、64 L1、47 L0，与总表一致。报告的 0.345 是等级加权均分，26.0% 才是 L3 比例。

在这 50 题范围内，我们有 28 题 API 故障、1 题工具问题，剩余 21 道完整题名相同的共同有效题。未取得基线题面原始文件，尚未比对题面哈希。

| 指标 | 基线（63 个采样） | Agent（21 个任务） |
| --- | ---: | ---: |
| L3 | 27 | 15 |
| L1 | 25 | 5 |
| L0 | 11 | 1 |
| L3 率 | 42.86% | 71.43% |
| 等级加权均分 | 0.5079 | 0.7619 |

通过率增加 28.57 个百分点，加权均分约为 1.50 倍；权重沿用报告的 0/0.2/0.7/1，不据此推算正式比赛总分。不能将基线全体 26.0% 与 Agent 有效样本 61.54% 直接当作同题提升。

共同组合逻辑 18 题：38.89%→72.22%；共同时序 3 题：66.67%→66.67%。easy 7 题：57.14%→71.43%；medium 14 题：35.71%→71.43%。没有共同有效 hard 或 FSM 样本。

基线三次均不通过、Agent 最终通过的 5 题为 Prob014、065、049、058、062，全部使用两轮调用。两道退步为 Prob005（基线全对，Agent 功能错）与 Prob008（基线两次对，Agent 三轮仍未编译通过）。相对基线“三次至少一次通过”的 12 题，Agent 通过 15 题，净增 3 题。

Prob112 双方最终均为 L1，但基线失配约 97.76%，Agent 为 7.67%，有局部改善；剩余新旧状态和控制优先级错误仍让整题失败。

**归因边界：** 基线明确关闭思考；Agent 请求未显式设置；生成提示、反馈修复和调用策略也不同。这支持整套方案有效，尚未隔离 Skill 独立贡献。基线没有共同题逐次时间/token，不能计算可靠的速度或费用倍数。共同 Agent 平均 106.52 秒、模型累计平均 57.10 秒、共 29 次调用。

## 7. 无效尝试与仍需解决的问题（REPORT 8、10）

| 观察 | 本次学到什么 | 后续动作，尚未执行 |
| --- | --- | --- |
| Prob063 三轮都出现非法 `2'b2` | 有明确反馈也可能不落实修复 | 检查诊断对应的代码变更，重复错误时调整修复方式 |
| Prob008/041 多轮后仍编译失败，Prob015 重复候选停止 | 门禁能控制失败输出，不能保证模型修好 | 对照失败链细化修复提示 |
| 74 个输出有 26 个功能错 | DUT 工具检查不等于功能证明 | 完善独立功能反馈；先解决测试台预期质量 |
| 原工作区 CRLF、路径及基线字节哈希问题 | 宿主环境正确性独立于 RTL 能力 | 单独修复并在原入口重验，保留失败记录 |
| 补测持续 402 | 此时继续发请求不能产生能力证据 | 本轮已停止，不再补测 |
| 同题比较思考参数和策略不同 | 观察到的增益不能拆给单独组件 | 同模型同参数同预算的 AGENT_SKILLS on/off 对照 |

后续优先顺序：数值范围及 signed → 下一状态与输出时机 → 诊断落实 → 独立功能验证 → Skill 消融与困难题有效样本。上述是待办，本次只整理材料，没有再次运行模型、Vivado 或修改运行时代码。

## 8. 材料交接及历史记录补充（REPORT 7、11、12）

完整附件位置：桌面 `lxm/2026-10-03_9B_set01_skill/`，从 README 阅读。原桌面实验目录整体迁入 `01-batch/`，保留旧路径联接；队友基线原文放在本次目录根部，旧桌面路径为硬链接。更底层 E 盘执行目录保留原位。

本条补充了旧记录中“尚无完整题集”“尚无真实修复成功”“未重跑 HTTP 端到端”的证据空缺；旧段落保留为此前开发阶段状态。尚无同配置 Skill 消融、非空晋升经验收益、本地部署或完整 pass@5 的结论，这些限制仍然成立。

对应材料：`01-batch/summary.json`、`config.json`、`source-manifest.json`、`tasks/`、`diagnostics.zip`、`ability-analysis.md`、`baseline-comparison.md`、`baseline-comparison-data.json`、`flow-check/`。基线原文仅为队友报告，其原始代码、运行参数与 JSON 未取得。

本次仅以追加方式写入仓库个人记录；根目录 REPORT 和其他成员材料不变。追加前字节备份在 `05-reproduction/lxm-before.md`；迁移哈希和追加检查在归档审计文件中，便于核对原记录没有被删除或改写。


## 2026-10-04 开发日记补充：根据实测完善生成与修复 Skill

### 1. 从两批测试确定优先优化初版生成

当天复核了 9B 的 156 条首轮记录、37 条补测记录，以及 27B 关闭组的 552 条运行记录。按题归并 API 补测，并检查最终代码、模型请求、工具诊断和独立判分结果。

| 测试配置 | 有效样本 | 最终满分 | 主要掉分 |
| --- | ---: | ---: | --- |
| set01，Qwen3.5-9B，Skill v1 开启、测试台关闭 | 78 | 48（61.54%） | 26 道功能错误、4 道未交付 |
| set02，Qwen3.8-27B，Skill 关闭、测试台关闭 | 92 | 88（95.65%） | 3 道功能错误、1 道功能通过但外部综合失败 |

两组都是 Fodex Agent，保留内部检查和报错修复；模型和题集不同，不能用这张表推算 Skill 增益。两组共 29 道最终功能错误，其中 25 道只生成了一次就通过内部检查并交付，支持先提高初版 RTL 的语义准确性。

### 2. 将错误归因落实到生成 Skill

9B 的 26 道功能错误按主要原因分为数值类 13 道、状态/控制类 7 道、条件/映射类 6 道。27B 的三道功能错误是漏掉公式中的系数 2，以及两次把补码绝对值写成 `1-data`。

据此确定 [生成 Skill](../../skill/rtl-candidate-generation/SKILL.md) 的补强方向：

- **数值与位宽：** 推导中间值范围，明确符号与运算宽度，在题目规定的阶段取模、舍入、饱和或截断。避免先用窄位宽溢出，再扩位或判断饱和；补码转换核对零、正负一和最小负数。
- **同拍状态与控制：** 区分边沿前状态和本次计算结果。题面引用更新后结果时，从同一计算值判断阈值与输出；检查后续赋值是否覆盖 reset、hold 或脉冲要求。
- **条件与位映射：** 按目标位下标核对拼接和递推方向；有效标志不能由编号是否为零代替；使用非对称输入核对表达式，而不是只检查注释。
- **声明与驱动：** 过程赋值要求合法变量类型，ANSI 端口只声明一次；中间信号显式声明，位宽与符号完整保留。

已有 Skill 包含原则性提醒，9B 保存的初始生成请求也确实含有当时正文。因此改进重点是让规则成为短而具体的核对步骤，并检查实际进入模型的内容，不能只继续增加篇幅。

### 3. 保留有效修复，补强修复造成退化的环节

27B 有 16 道发布第二候选，最终全部满分：11 道修正过程赋值输出类型，5 道消除 ANSI 端口重复声明。9B 的 27 个有效多轮任务中，19 个最终满分。最终成功的内部纠正案例单独保留，不算最终失败。

同时发现两类明确的修复问题：修改赋值方式时删除中间信号声明，产生隐式一位线网；替换计数 helper 时，函数返回值与接收量位宽不足。另有非法常量连续三轮未改掉的案例。

[修复 Skill](../../skill/rtl-candidate-repair/SKILL.md) 因此补强：定位首个因果诊断；保留显式声明、位宽、符号和调用处的数值范围；返回前确认报错构造确实消失，同时检查改动没有重建旧错误。保持现有重试预算、重复候选停止策略，以及严格 diff / 完整 RTL 的输出合同。

### 4. 借鉴 ROSS 的诊断方法，沿现有框架接入

阅读 [ROSS 仓库](https://github.com/Xilinx/ross-ai-assistant)，深入复核固定提交 `2cdc9eef1b6b5b17fa45f5e4d468e5483a1c92de`。重点借鉴真实诊断、源码定位、有条件修复和重新检查的组织方法。

| ROSS 来源 | 借鉴内容 | Fodex 落点 |
| --- | --- | --- |
| `skills/vivado-rtl-lint/` 的 Skill、resolution guide、violation handlers | 错误编号与源码关联；位驱动、组合赋值和符号转换检查 | 生成/修复 Skill；现有工具诊断与上下文模块 |
| `skills/vivado-simulate-rtl/references/guided-interactive-repair.md` | 将实际 expected/actual、周期和控制条件对应到故障 | 修复指导与结构化 observation |

同步最新项目后，确认已有经验匹配、指导去重、上下文预算和审核发布能力，继续复用。工具层提供真实证据，上下文层筛选知识，求解器控制顺序与预算，`skill/` 提供比赛知识。

没有照搬会改变接口或行为的扩宽输出、默认饱和、删除端口、改变边沿或统一添加复位，也没有增加第二套 MCP 工具入口。目标器件、时钟、延迟与复位语义继续服从题目和显式配置。

### 5. 核查路由与模型实际收到的指导

复核 [路由表](../../agent/solver/routing.py) 和 [Skill 加载器](../../agent/context/runtime_skills.py)：生成/修复的 `Model Instructions` 进入模型，维护说明与 references 不自动进入提示词；静态和 Vivado 门禁由宿主执行。新增规则应放入实际模型段，详细来源保留在维护材料。

当天形成维护说明修正清单：区分生成完整 RTL 与修复 diff；区分自测 generate / auto 的时机；纠正“完整 Skill 都传给模型”的旧描述。现有路由和加载器已覆盖本轮需求，无须为补充规则另改一套流程。

### 6. 审查潜在负优化，并隔离后台评测

审查发现“所有组合输出使用阻塞赋值”过宽，会误伤合法连续 `assign`，应限定为组合过程内部；非阻塞赋值规则也限定于时钟状态。算术扩位必须服从题目，不改变有意回绕；next-value 检查只用于题目要求本次更新结果的情形。

原目录临时修改已撤销，随后在 `E:\Fodex-skill-ross` 独立开发。核查后台实际使用 `E:\Fodex-evaluations\set02-qwen38-27b-skill-20261003\source` 的源码快照，已检查样本的生成 Skill 哈希一致。优化与正在进行的 Skill-on 测试分别使用独立目录。

### 7. 验证证据与下一步

两批功能错误都存在内部编译、展开、综合通过而外部功能验证失败的情况，说明内部 DUT 检查不能代替独立行为验证。27B 那道外部综合失败缺少明确 RTL 根因，暂不据此添加 Skill 规则；API 和环境失败单独分类。

关闭组归档中，平均每题模型请求合计 102.3 秒、内部验证 52.4 秒，其中综合 44.6 秒。先减少基础声明错误引发的无谓修复，再按阶段测量审查工具成本；当天未因耗时直接删掉验证环节。

用于队友分析的 set01 材料按“最终错误、内部纠正成功、API/环境故障”分开，保留具体错误代码和必要结果，并标明精确 Skill v1。报告只留 MD。

本次优化接近午夜开始落盘和复核，完整回归及交付跨到 10 月 5 日。当天完成了错误归因、修改方向、局部规则适配与风险审查；新版真实模型得分提升仍待同模型、同题集、同参数与预算的对照验证。后续同时看首次生成准确性、最终得分、修复次数、提示长度和耗时，并加入原本成功题检查退化。

**来源：** 当天三条主会话 `01a10202-1214-7b31-9357-17430b8ddee9`、`01a1064a-20cc-7023-ad6d-483feedcfdea`、`01a106d5-1b1c-7600-9602-05e3ee9c29ec`，以及 23:45—23:57 的评测隔离、set01/set02 失败和规则复核记录；按北京时间筛选，跨日结果另记。

## 2026-10-05 开发日记：落实优化、配置整理与交接

### 1. 延续实测与 ROSS 分析，完成局部优化

本对话延续前一天的实测分析，在独立开发目录中完善生成、修复和确定性检查。此前已建立求解框架，本次沿现有接口修改，不另建求解流程。主要开发内容如下；更详细的实现和测试证据见前文对应章节。

| 开发内容 | 具体文件或模块 | 解决的问题与保留的边界 |
| --- | --- | --- |
| 生成指导更具体 | `skill/rtl-candidate-generation/SKILL.md` | 增强公式、数值范围、位宽/符号、位映射和同拍状态核对；保持原题接口、复位、保持与时钟要求 |
| 修复时保持原行为 | `skill/rtl-candidate-repair/SKILL.md` | 修改报错位置时保留声明、宽度与符号，复查同一根因；保留严格 diff 或完整 RTL 的既有输出合同 |
| 静态检查读取实际代码 | `agent/tools/rtl.py` 的 `code_tokens()` 及复用该代码视图的检查器 | 屏蔽注释、字符串与转义标识符，避免说明文字里的模块名或系统操作误触门禁；完整源码仍用于归档和工具验证 |
| 显式接口核对更准确 | `agent/tools/rtl.py` | 核对简单 ANSI 端口的方向、数字范围端点和 signed 属性；已知差异进入现有修复路径，复杂声明保持 unknown |
| 经验匹配服从当前题目 | `agent/solver/stages.py` 与设计经验目录 | 经验所需条件必须有当前肯定需求支持，避免否定表述或单一分类标签误触发；不根据题号检索答案 |
| 收紧已发布经验的适用条件 | `scripts/experience_catalog.py` | 在解题外审核并追加必要前提，沿用原子更新、父哈希校验与历史保存；运行时不写共享目录 |
| 维护说明与实际路径对齐 | `docs/skill-references/` 和运行时总流程说明 | 对齐模型段投影、修复输出、自测时机与 ROSS 来源；维护资料不挤入模型提示 |

词法屏蔽只是文本检查辅助，不负责完整 HDL 解析或功能证明；接口检查也不把 wire/reg/logic 的实现形式当成公开接口差异。经验约束用于减少错误指导，不增加模型调用阶段。

### 2. 将个人测试设置与团队默认配置分开

用户明确提出，AMD 长请求的网络处理属于本机测试需求，队友可能使用其他服务，公共代码应保持原有模型传输行为。由此完成两项调整：

- **Skill 默认恢复为 on。** [config.py](../../agent/config.py) 的 `skills_from_env()` 默认开启运行时 Skill；消融测试显式设置 `AGENT_SKILLS=off`。Skill 与 `AGENT_SELFTEST` 独立，配置在 Agent 启动时解析，改变后需要启动新的运行进程。
- **个人 AMD 网络设置移出公共实现。** 从 [chat.py](../../agent/models/chat.py) 删除此前专用的代理选择逻辑，移除 README 的相应公共说明和专用测试。个人测试通过本地忽略的启动配置处理指定 API 域名的代理绕过，不改变全机代理，也不成为团队模型客户端的默认策略。

这个处理保留本机测试需要，同时避免队友更换模型服务时继承个人网络假设。报告前文的“默认 off”“代理开关”等表述保留为当时的开发状态；本节记录后续已恢复默认 on、个人配置已移出公共代码的结果。

### 3. 软件验证结果与实际能力结论分别记录

前面的定向检查共 117 项通过，覆盖需求条件匹配、运行时、Skill 加载、经验维护和路由；完整检查曾执行 369 项，仍有 9 个失败、6 个错误、17 个跳过。失败涉及已有的 Windows 进程/HTTP、路径、换行及默认开关差异，该历史全量结果继续保留。

恢复默认 on 并移除公共代理逻辑后的前序定向检查记录为 16 项通过，涉及模型传输与 Skill 开关；文档链接与依赖边界检查通过。这说明相关局部行为已经核对，不把它解释为原先所有全量失败均已解决。

截至本次补充，没有取得新版与旧版的同模型、同题集真实效果对照。因此已完成的是实现与软件检查，待验证的是得分、首次生成准确性、修复次数和耗时收益。后台旧版本的测试成绩继续按它自己的源码与 Skill 快照解释。

### 4. 报告积累的范围与整理方法

用户指出 10 月 4 日开发日记过少，要求从本地 Codex 记录补充，随后明确只需重点开发内容。此次按北京时间回查相关会话，将两批错误归因、生成/修复改进、ROSS 取舍、路由核查、评测隔离和验证边界补入前一节。

本对话再补齐优化落实与配置纠正，使队友能看到“实测暴露什么问题、改在什么模块、为什么这样取舍、检查到了什么范围”。报告保持 MD；不逐条堆进度询问、连接重试和聊天原文，也不复制 API 凭据。

本次内容追加到个人素材文件，原有记录保留，不替换根目录比赛报告或其他成员材料。此前本地优化已按功能单元保存，汇总节点为 `a9c07d2`；之后的默认配置纠正与本次新增日记属于后续工作区改动，不能用该节点代表其全部内容。此次报告补充没有执行提交或推送。


### 5. 当天的排查与交接过程

今天继续处理前一天根据实测和ROSS确定的优化。先看Agent实际怎样加载Skill、怎样检查代码和进入修复，再把规则落到对应模块。重点是初始生成容易忽略的位宽、符号、数值边界和同拍状态，以及修复时丢声明、改错位宽的问题。

排查静态检查时，发现字符串里的 `$fopen` 和 `module TopModule(...)` 会被当作真正代码。处理方法是在检查时屏蔽注释、字符串和转义标识符，同时保留字符位置和换行；实际归档和编译继续用原源码。这样既能定位源码，也能避免说明文字触发错误修复。

经验检索也检查了适用条件。题面中出现某个词并不一定表示需要该设计，例如否定句或没有满足前提的要求。相应修改使经验匹配依赖当前题目的肯定需求，并把已发布设计经验的必要前提写清。

随后处理公共配置。我们讨论到后面队友可能接不同API或本地模型，所以个人AMD代理设置留在本地启动配置，公共客户端恢复通用行为。Skill默认开启，关闭组通过环境变量显式关闭，内置自测开关单独设置。

为了方便队友接手，还补了14个Python文件的中文注释，解释相关检查和异常处理在解决什么问题。AST与非注释token对比确认这批交接改动只改变注释。另一次交接阶段记录为119项相关测试通过、97个模块边界无错误、28份文档无断链、12个运行时Skill可加载；与前面117项及16项定向检查分别记录。WSL启动取消曾失败，重跑通过但原因未确认。

当天还整理了本地提交和PR说明，汇总到 `72b3d0c`，交接文档保存在 `E:/Fodex-history-notes/publish-ross-20261005/完整PR总结.md`。当时没有执行推送；10月6日PR #27合并是后续版本记录。

### 6. 当天结束时的状态

生成、修复、静态检查、经验匹配和配置分离已有实现与软件检查记录。真实模型的得分、首次生成准确性和耗时变化仍需后续测试。接下来继续使用固定源码快照测试，保存代码和修复过程，再判断这些改动的实际效果。

当天形成的优化以后续27B实测继续检验，不把软件检查通过当成比赛成绩。交接时保留三类依据：原题和独立判分用于判断功能，内部各轮代码与工具日志用于判断修复，实际模型请求用于确认Skill是否注入。遇到只有汇总、没有请求或候选代码的记录，先作为待核对材料，不直接转成正式经验。这些要求成为后续set2复盘和候选审查的依据。


## 2026-10-06 开发日记：Set02 难题测试与实验版本归档

今天把工作重点转到实际测试与数据整理。继续沿用Skill v2开启、内置测试台关闭的难题组，先检查有没有生成完整代码，再看独立判分。我们反复确认：接口没返回代码的题不能混进有效成绩，已有有效结果也不重复采样。

API连接、限流和输出截断影响了进度，所以调整接口时保留旧尝试，分别记录实际提供方和输出配置。随着补测次数增加，报告需要能看出每道题的当前结果来自哪次运行，同时保留此前失败。

数据方面，把桌面实验迁到dataset，统一成三份报告和原始数据目录。除了得分分布，我们更关注Agent第一次错在哪里、内部怎样修、修完是否仍然失败。当天启动的测试有一部分跨到7日完成，最终成绩和最后两道超时题的诊断记在7日。

### 测试范围与版本

继续测试 Set02 的27道难题，Skill v2开启、内置测试台关闭。Agent只接收题面文本，生成结束后用参考RTL和独立测试台判分。AMD、Groq及后续阿里云补测按实际来源分别归档；已有有效成绩保留，补测只处理未取得有效代码或判分的题目。

本轮将输出上限从8192提高到32768，保留原上限的失败记录。API未响应、限流、工具失败和空发布单列；有非空代码且独立判分完整的题目进入有效成绩统计。

Skill v2是初版结合ROSS优化的版本。10月7日核对云端PR #27的合并提交 `bda5e8cd28976eab00d32b227f0debad3d6d162e`，其34个Skill文件与v2实验快照一致（忽略换行差异）。随后给实验目录追加 `_PR27`，配置记录完整commit。

### 实验数据与协作

测试数据仓库迁移到 `E:/Fodex-dataset`。实验根目录采用三份MD：得分情况、Agent错误记录、工程改进建议；配置、各轮代码、调用、日志、补测和源码快照保存在 `data/`。完整实验使用DagsHub Storage，报告链接采用相对路径。

10月6日配置了团队数据仓库及Storage上传、下载说明。生成数据与项目开发分开，测试使用冻结版本，后续源码修改不覆盖已完成实验的版本证据。

### 当天反复确认的失败记录与补测要求

测试过程中先区分请求没有产生可用响应、返回被截断、代码已经生成但检查不通过，分别保存原始错误、响应结束原因、最后一版代码和验证结果。换API账号、服务或输出上限时保留此前尝试，记录新配置，已有有效结果不再重复测试。后续报告既要能看到每题最后采用哪次结果，也要能回到第一次出错的位置。

数据整理不再只保留最终代码。每道错题保留题面、模型请求、每轮生成和修复代码、父子候选关系、差异、工具调用和独立失配证据；错误报告说明知识点、错误代码和失效步骤。后续分析据这些原始材料决定修改生成指导、修复指导还是调用和预算流程。10月6日启动而跨日完成的题，仍按实际尝试时间和源码快照归档，完整成绩与超时诊断在7日续记。

当天结束时，重点仍是补齐v2有效测试和原始记录。尚未把最后两道题取消时限后的成绩当成360秒达标，也没有据不同API补测直接宣布Skill增益。

## 2026-10-07 开发日记：v2复盘、工具链修复与数据交付规范

今天先整理v2补测结果和最后两道长时间运行的题。相比只问有没有接上API，我们进一步拆分了正式代码出现的时间、模型调用完成的时间和工具验证时间，把超时原因落实到阶段记录。

随后V3测试出现Vivado综合异常，暂停批量测试并做路径对照，修复工具崩溃被误送进RTL修复的问题。完成检查后，原本准备恢复测试，又转为先核对关闭、v1和v2三组的数据，补入v2错题分析。

后半段主要处理团队数据协作。下载队友新增实验后，发现部分文件只有汇总，另一个压缩包包含代码和轨迹但缺完整闭环。于是把讨论落实成dataset的交付Skill：既保存错误过程，也保存可复用设计，分别生成两类候选经验，并精简成直接陈述数据和证据的写法。

### 1. 整理v2成绩与错误过程

完成Set02 v2开启组27道难题的有效结果整理：22题L3、5题L1，平均得分85.19%。其中25题的保留结果为20题L3、5题L1，平均84%；Prob145和Prob150取消时间限制后取得L3，作为超时诊断补测单独注明，不计为360秒内完成。

| 案例 | 从原始记录定位的问题 | 后续改进方向 |
| --- | --- | --- |
| Prob121/122/123 | 高电平有效条件被写成上升沿条件，连续高电平时漏处理后续周期 | 明确电平与边沿条件，核对连续高、保持和复位场景 |
| Prob147 | 已用与剩余重试次数含义混用，第一次超时提前失败；修声明时删除IDLE取消分支 | 统一重试计数语义，修复前后对照控制优先级 |
| Prob156 | 缺少已收到前两个输入的可达状态，完整序列无法触发解锁 | 核对前缀状态和完整、缺失、重复输入的转移 |
| Prob150 | ANSI端口重复声明，额外消耗一次修复调用 | 端口一次声明，或通过内部变量驱动规定的net端口 |

错误报告保留相关题面、错误代码、内部各轮候选、调用、差异和独立失配记录。set01既有测试也按相同的三份报告结构整理，原始证据保留。

[完整v2成绩](../../../Fodex-dataset/Fodex_set02_Qwen3.8-27B_AMD-Groq-API_hard_skill-v2-on_tb-off_tokens32768_20261006_PR27/01_得分情况.md) · [错误及修复记录](../../../Fodex-dataset/Fodex_set02_Qwen3.8-27B_AMD-Groq-API_hard_skill-v2-on_tb-off_tokens32768_20261006_PR27/02_Fodex错误记录.md) · [工程建议](../../../Fodex-dataset/Fodex_set02_Qwen3.8-27B_AMD-Groq-API_hard_skill-v2-on_tb-off_tokens32768_20261006_PR27/03_工程改进建议.md)

### 2. 拆分Prob145、Prob150的超时原因

两题在360秒和400秒尝试中未收到完整答案。取消本地截止后，记录到以下阶段时间：

| 题目 | 首个正式内容 | 初始模型调用完成 | 额外修复调用 | Agent全过程 |
| --- | ---: | ---: | ---: | ---: |
| Prob145 | 574.499秒 | 592.926秒 | 无 | 685.145秒 |
| Prob150 | 813.023秒 | 829.470秒 | 134.406秒 | 1034.038秒 |

主要等待发生在正式代码出现前；Prob150还经历一次声明修复。本地上下文未达到上限。记录可定位模型调用等待与工具执行时间，后端排队和纯推理时间没有独立计时。Skill是否延长思考需要同题、同模型和配置的对照；V3测试恢复360秒预算。

### 3. 停止V3测试并修复Vivado异常处理

V3 Groq测试出现编译、展开通过而综合进程崩溃。按用户要求停止批量测试，保留未完成题和各轮证据。

用归档Prob101 RTL进行对照：相同工具、命令、器件和代码，英文工作目录综合通过；中文工作目录返回 `0xC0000374`。该Windows Vivado 2026.1环境下，路径条件复现了异常。本轮中文临时目录配置造成无效工具调用。

同时定位Agent错误处理：工具进程崩溃被归为可修复RTL失败，正常许可证INFO被选作错误依据，模型返回重复代码后停止。修复 [candidate.py](../../agent/tools/vivado/candidate.py)：识别Windows进程异常和信号，归为工具不可用并停止RTL修复；真实源码诊断仍走修复路径，INFO不作为首个因果错误。

测试调度改用英文临时工作目录，结果归档到原实验目录。原V3源码快照保留，修复版单独存档。真实Vivado复验英文路径通过；30项定向检查通过，完整软件回归439项中415通过、24跳过，依赖边界检查无错误。

批量测试保持暂停。恢复检查时又发现独立评分仍使用中文工作目录，该评分路径调整列为后续恢复前事项；此后转向数据规范整理，未重新启动本轮测试。

[修复证据](../../../Fodex-dataset/Fodex_新题集set02_Qwen3.8-27B_Aliyun-MaaS-API_hard27_skill-v3-on_tb-off_20261007/data/run-records/toolchain-fix-20261007/record.json) · [V3错误记录](../../../Fodex-dataset/Fodex_新题集set02_Qwen3.8-27B_Aliyun-MaaS-API_hard27_skill-v3-on_tb-off_20261007/02_Agent错误记录.md)

### 4. 补入v2分析范围，检查队友新增测试

确认后续优化同时参考Set02 Skill关闭、v1开启和v2开启三组，重点补入此前没有结合的v2错误。先核对现有规则，再决定修改；电平、重试、序列和控制优先级分别对应具体案例。不同API、预算和源码配置记录为实验差异。

从DagsHub Storage下载本地缺少的4个测试文件夹，并核对全部8个云端实验的99,693个文件，本地无缺失，已有文件未覆盖。长路径核对采用Windows扩展路径。新增内容包括boba-14B、iCoder-27B、Qwen3.8-27B的set01离线测试，以及set02～10抽样自测对照。

前三组主要提供报告和汇总。Qwen开启Skill后总体从79/100降到69/100，但难题从18/27升到21/27；iCoder两组均76/100，难题却从19/27降到13/27。整体成绩需要结合分组及逐题变化分析，当前材料不足以确认报告中的模型机制归因。

set02～10的 `partial.tar.gz` 包含64题关闭自测组的代码、轨迹和求解结果。检查到4个 `repeated_candidate` 案例：两道灯序列对net输出作过程赋值、一道重试控制使用未声明变量、一道ALU先重复声明ANSI端口再修成非法过程赋值。这些可作为候选错误经验来源。压缩包缺少完整各轮代码、模型响应和独立评分日志，报告中的自测误杀和兜底效果仍需相应原始证据。

### 5. 完善数据与候选经验交付Skill

同步dataset已有的AGENTS.md和 `test-report-conventions`，根据本次归档不足更新规范。采用直接陈述配置、数据、代码和验证状态的写法，合并重复内容。

错误经验与设计经验同等重要，分别保存在每次实验的：

- `data/experience-candidates/error_candidates.json`
- `data/experience-candidates/design_candidates.json`

错误经验记录条件、错误写法、原因、改法和验证方法；设计经验记录可复用结构、状态/时序/边界处理及验证范围。两类都关联来源题号、尝试、代码、日志和验证状态，候选审核后再进入正式经验库。

三份报告继续分别呈现成绩、错误过程、工程建议；第三份报告提供两类候选摘要和证据入口。空结果注明检查范围和原因，原始记录缺失时列出待补项。各轮失败和内部修复成功的记录均保留。

Skill校验、文档链接及格式检查通过。按用户要求将dataset的Skill、AGENTS.md和README推送到main，提交 `feb7004`；根目录现有 `error_candidates.json` 和 `design_candidates.json` 未提交或推送。此阶段完成的是交付规范修改，未据新增报告自动生成新候选或晋升经验。

[dataset归档Skill](../../../Fodex-dataset/.agents/skills/test-report-conventions/SKILL.md) · [数据仓库说明](../../../Fodex-dataset/README.md)

### 6. 将v2错题落实到源码与运行时指导

结合关闭、v1开启和v2开启组，继续核对模型实际收到的生成与修复提示，而不只检查Skill文件是否存在。v2的具体错误补入 [生成Skill](../../skill/rtl-candidate-generation/SKILL.md) 和 [修复Skill](../../skill/rtl-candidate-repair/SKILL.md)：电平资格与上升沿资格分别处理；重试计数只采用已用或剩余的一种含义；序列状态对应真正可达的已接受前缀；声明修复保留取消、完成和超时分支的优先级。算术规则保留中间位宽、变换后操作数和signed运算的局部含义。

这次复盘也落实到程序检查。重复模块、简单ANSI重复声明在静态门禁定位；工具诊断沿日志、源码位置和候选身份传递；无法应用的补丁提供父源码与补丁坐标，不把半截修改送给工具。需求定位保留原文，在修复归档里记录受到诊断支持的需求范围。相关实现分别位于 [RTL检查](../../agent/tools/rtl.py)、[工具诊断](../../agent/tools/vivado/candidate.py)、[需求索引](../../agent/solver/requirements.py) 和 [候选重建](../../agent/solver/candidates.py)。这些改动用于改善通用求解与修复流程，不读取题号对应的答案。

同时缩小无关指导的影响。[上下文选择](../../agent/context/runtime_skills.py) 仅在题目明确为纯组合逻辑、或诊断明确为候选ANSI重复声明时采用对应的指导子集；条件不足就保留完整指导。投影结果由求解器记录，原题、接口、候选和诊断继续传给模型。指导去重也保留信号大小写、操作顺序和不变量，避免把不同RTL含义当成相同经验。

### 7. 准备14B中途版测试和经验试用

随后准备Qwen3-14B的Skill v3中途版评测，沿用已有Agent求解流程。Set2对照包含Agent的Skill开启、关闭两组，以及不接Agent的baseline思考开启、关闭两组。Agent为每题360秒，baseline为300秒；两类入口的预算分别记录。接入使用OpenAI兼容服务，测试配置开启流式，Agent两组均开启思考，内置测试台关闭；关闭Skill也关闭运行时经验指导。

候选开关当时没有实现。为了先检验候选经验，试用版本暂时把六条候选接到正式目录，形成4条设计、6条错误经验的实验快照。这是特定实验的状态，后续需要审查和退出处置，不能直接留作团队默认经验。评测保留冻结源码和实际配置；实验源码基于 `e8b150c7f2483cf380788df21b222755af4cd267`，不是随后融合main后的项目版本。启动、续跑和补测跨日保存，后续成绩也按该快照解释。

### 8. 后续事项

- 按交付规范补齐队友错题和设计案例的原始数据，再生成可审核的候选经验。
- 结合v2案例完成针对性改进与定向验证，保留既有成功案例作对照。
- 恢复V3前检查Agent内部及独立评分的英文临时路径、源码变体和360秒配置；批量测试当前保持暂停。


## 2026-10-08 开发日记：版本复核、14B评测交接与经验清理

今天检查个人开发记录，确认已有10月5日的优化与配置内容。继续按对话和保存的阶段材料补充当天排查、交接和结束状态，并为6、7日增加工作过程说明。日记按天组织，保留具体问题、处理方法、结果、证据和未完成事项；跨日测试分别注明启动和完成日期。

当天早些时候的日记整理只更新个人记录。随后继续复核项目版本、测试配置和候选经验，把当天已经完成的开发工作补入以下记录。

### 1. 以新main为基础保留既有优化

队友更新main后，先保存已有修改和未跟踪文件，再以 `b00b1bdf24d1c7fa9ada2f312d1f50e98164d1b4` 为基础适配。保留main的配置式测试台、纯声明工具修复、小源码完整输出及修复时间约束，同时迁入本地需求定位、诊断归属、静态检查、预算和多轮记录。没有用旧文件整体覆盖新main，仍按现有模块接口接入。

第一次融合后的完整检查为959项，932项通过、27项跳过，前文保留了这次结果。随后再次逐项比对备份，发现两处局部细节需要补回：模型真正发出请求前应再限制剩余时间；上下文预算拒绝需要记录父候选ID。对应回归先复现问题，再补回实现并验证。复核记录中原有99个文件无遗漏，89个文本保持一致，其余为适配main或补充回归的文件；其中部分经验项之后按审查决定退出试用，不能把退出处置理解成代码优化丢失。

再次检查预算、需求和修复入口时，分别看了 [runtime.py](../../agent/solver/runtime.py)、[prompts.py](../../agent/context/prompts.py)、[config.py](../../agent/config.py) 和 [测试](../../tests/unit/test_generation_budget.py)。后台评测继续使用自己的冻结源码，修改当前项目没有把正在运行的测试换成新版本。

### 2. 核对14B测试范围与失败统计

本轮14B用于评估已做的优化。Set2的Agent开启、关闭组与baseline思考开启、关闭组分别保存，baseline只调用模型，保持与Agent工具及Skill隔离。Agent关闭组仍运行检查、工具验证和修复循环，只关闭Skill及经验指导；因此关闭组的表现不是裸模型能力。Agent两组思考模式保持开启，内置测试台关闭。

持续测试期间反复检查空提交、超时、调用异常和外部故障的归属。用户明确要求：Agent自己的上下文错误、修复失败、预算耗尽或空提交记为0分，不靠反复补测替换；API、断网和验证环境故障作为外部故障保留，按补测上限处理。之前脚本和配置导致的错误尝试不能直接归因于模型。内部错误要保存失败阶段、最后候选、各轮请求和验证日志，便于后续定位。

查看14B对照时，Skill关闭组的成绩高于开启组，后续需要逐题检查实际指导、修复次数和耗时，判断哪些规则或经验有帮助，哪些造成干扰。目前尚未据这些14B错题开展系统性源码优化。当前项目主体改进仍来自Set2的27B实测；14B阶段已完成的经验改动只有下一节的一条正式晋升。

### 3. 逐条审查六条试用经验

用户要求保留有证据的经验，作用不明显的退回候选库。审查从原始修复链、模型请求、候选差异和独立判分开始，而不是只看汇总MD或“编译通过”。

变量声明经验在Prob013、Prob014、Prob015、Prob032、Prob063的14B修复记录中有完整证据：父候选出现过程赋值到net的诊断，子候选只改变声明类型，其余逻辑不变，内部检查和独立功能评分通过。Prob013至015是同类题变体，不作为三个独立题族。Prob052虽然声明错误被修复，仍有32/64个功能失配，只得0.2分，保留为该经验不能解决其他功能错误的反例。

据此把原候选 `exp_722977c5aac42102` 正式晋升为 `procedural-assignment-variable-target`，适用范围限定在候选源码和诊断共同确认的过程赋值目标类型问题。其他五条继续保持pending，不进入解题提示。这个决定依据完成的修复链，没有把一次完整Skill组对照解释成这条经验的单独增益。

当前正式目录为2条设计经验、3条错误经验，没有 `trial-` 条目。项目内保留 [晋升审查记录](../../experience-review/reviews/procedural-assignment-variable-target.json)，其中列出诊断、代码差异、验证摘要和证据哈希，队友没有本地dataset也能先审查这条经验的机制与范围；完整调用、代码和工具日志仍在实验数据中。

### 4. 清理临时试用材料，核实自动收集位置

清理前核对临时备份和dataset中的对应归档，33份试用材料逐一比对哈希。已有相同内容的不重复保存，仅补齐缺少的记录，保留迁移索引后移出项目的 `experience-review/trials/`。同步说明和正式经验引用，继续保留候选索引、历史、收集记录及项目内可读的晋升审查文件。清理没有修改Agent求解源码，也没有删除其余五条候选；它们只是退出运行时加载。

用户随后发现项目候选库没有出现14B新经验。核对单题 `solve-result.json` 和运行内候选文件后确认，收集器实际写入了这轮实验指定的目录，而非当前项目默认目录。当次核对发现37条候选，其中33条设计、4条错误经验。dataset后来整理目录，这些材料现在保留在Set2 14B开启组的 `data/experience-raw/collected-review/`。自动汇总只说明提取与存储完成，不表示候选已经审查或接入下一题。

后续交接确定把批测自动提取结果留在dataset，与实验原始证据一起交给队友；项目候选库用于筛选后准备试用的内容。现有代码默认仍会收集到项目目录，批测需要显式指定收集位置，默认行为的完善尚待实现。不会为试用再次把未审查候选直接混入正式库。

### 5. 补齐本机测试台依赖，检查提交后的检出一致性

提交前的120项定向复测最初有一项因缺少 `jsonschema` 未执行。检查确认main的 `requirements.txt` 已声明依赖，当前Python环境却未安装；补齐声明的依赖后，继续测试配置式测试台。部分测试样例因Windows默认GBK读取UTF-8文件失败，改用 `python -X utf8` 运行，测试台相关97项全部通过，依赖检查通过。这是环境准备，不修改队友的测试台实现，也没有开启真实模型或Vivado实验。

随后在独立临时源码副本中验证分组提交，发现修复Skill的工作区CRLF与仓库要求的LF不一致。转为规定的LF，重新计算原有固定样例的文件哈希、模型段和上下文字符数，再运行检查；规则文本含义、上下文上限和一致性断言保留。最终固定样例的生成、修复总上下文分别为5440、7158字符，均小于8000字符。

相关验证分别记录，不把有重叠的测试项相加为覆盖数量：

| 检查 | 结果与范围 |
| --- | --- |
| 修复依赖后的120项定向检查 | 117通过、3项条件跳过；预算、需求、诊断、Skill和修复集成 |
| 测试台相关检查 | 97项全部通过；使用假模型和工具替身 |
| 全量离线回归 | `python -X utf8 -B -m unittest discover -s tests -t .`，961项，934通过、27项条件跳过，83.836秒 |
| 分组提交候选检查 | 12组独立源码副本的聚焦检查通过；LF规范化后第10至12组重跑通过 |
| 模块与文档检查 | 137个模块，无边界或循环错误；30份指南，无本地断链 |
| 差异检查 | `git diff --check` 通过，官方baseline两个入口未修改 |

全量日志与分组验证记录保存在源码树外的 `fodex-local-commits-20261008/` 本机记录目录。当天已有的完整回归、局部复测和换行后的分组复验各自保留，不覆盖原失败。上述软件检查没有执行真实模型、Vivado或新的比赛评分。

### 6. 当天结束时的版本与后续工作

优化源码已按功能保存在 `feat/ross-skill-improvement`，复核节点为 `9c1ff0298461c80d76824ee88c875e1009c8e5f7`；当时远端main仍为 `b00b1bdf24d1c7fa9ada2f312d1f50e98164d1b4`。这一节点包含主体27B驱动的代码与Skill优化、候选清理和一条14B证据支持的经验晋升。后续不能用正在运行的旧快照成绩代替当前节点的实测结论。

候选管理的需求已写入 [experience-review说明](../../experience-review/README.md)：候选加载开关默认关闭；支持按ID选择单条或一组；显示名称、摘要、状态和来源；记录实际加载、检索命中和试用配置。正式库、候选库和每轮实验自动提取结果各有职责，候选不开启时只用正式经验，Skill关闭时不加载两类经验。

接下来先依据14B完整结果逐题分析Skill开关差异、0分原因、超时阶段和多轮修复，再选择一个明确问题实施改进并对照验证。候选开关尚未实现，14B系统优化尚未开展；本次补全开发日记只修改本地个人文档，不改变Agent或已有实验数据。

### 7. 确定四组对照，调整后续测试范围

凌晨继续 7 日启动的 Qwen3-14B 中途版测试。先处理 Set2 难题的待补项，再扩展到全套 156 题；随后确定四组：Agent Skill 开、Agent Skill 关、baseline 思考开、baseline 思考关。Agent 两组都开思考和流式、关闭自测台，每题 360 秒；baseline 每题 300 秒，通过原有 `run_baseline.sh`、`baseline.py` 直接请求模型。流式和思考接入放在外部测试脚本中，官方基线原文件保留。

这轮 Agent 的实际采样参数为 `temperature=0.6`、`top_p=0.95`、输出上限 8192；baseline 保留 `temperature=0`、`top_p=1`、输出上限 8192。评测使用以 `e8b150c7f2483cf380788df21b222755af4cd267` 为基础的冻结源码及本地改动，含六条临时试用经验。项目工作区当天迁入新 main、撤回试用经验，没有改动测试快照。关闭组的实际记录为 `skills_enabled=false`、知识快照 `disabled`、`invoked_skills=[]`，生成、检查、工具验证和修复仍然执行。

测试范围当天有几次调整：最初计划 Set2 和 Set3 各四组，后来 Set3 缩为关闭组、开启组及思考开启 baseline 三组；晚上最终确定只完成 Set3 的 Skill 关闭组。接续队列曾提前运行 Set3 baseline 思考开启组七题，随后暂停。最后实际完成的范围是 Set2 四组和 Set3 关闭组，Set3 的完成时间在 9 日凌晨。

批测过程中多次在题目边界暂停、恢复，以配合休眠和切换网络。下午 Set2 关闭组与 Set3 关闭组同时运行，各自使用独立进程、输出目录和启动时冻结的开关。并行没有串用 Skill 配置，但两组共用本机 Vivado 和计算资源，耗时对照需要保留这一条件。后台任务可以脱离聊天持续执行，数据分析和三份报告仍在测试后继续整理。

### 8. 修复外部日志脚本，并纠正补测和计分方法

上午发现关闭组已有大量“无效”记录，检查实际请求后确认，部分 API 已返回 HTTP 200 并持续输出，真正中断点是外部脚本保存流式日志。脚本频繁用临时文件替换 JSON，触发 `[WinError 5] 拒绝访问`，又把日志写入异常包装成 `API_ERROR`，提前打断求解。当天修复外部日志保存和接续脚本，在题目边界退出旧进程，再由修正后的脚本接续；旧失败、有效结果和实际请求保留。文件当时被谁占用没有定位。

早期控制器把空提交也放进补测名单，还采用“最后取得的有效非空结果”统计，导致 Agent 自己的失败可能被后续成功覆盖。15 时左右重新确定主成绩口径：排除纯外部故障后，采用首次正常运行；生成或修复失败、重复候选、接口错误后停止、空提交、题内 360 秒预算耗尽均记零分。只有日志脚本故障、网络、服务或明确外部工具故障才补测，最多补三回；后续内部失败补测的结果保留为辅助记录。

几道题推动了这次纠正：

| 记录 | 原始过程 | 当天形成的处理结论 |
| --- | --- | --- |
| Set2 开启组 Prob058 | 早期遇到日志写入故障，正常调用后将要求 3 位的 `z1` 写成 1 位；接口检查返回 `static_unknown` 并停止 | 外部失败另记；首次正常求解失败记零分，接口停止路径进入 Agent 改进清单 |
| Set2 开启组 Prob084 | 请求正常，生成的公开接口多出 `previous` 等端口，检查后空提交 | 归为 Agent 求解失败，不继续补到成功 |
| Set2 开启组 Prob148 | 早期脚本中断，之后综合失败，修复返回相同代码 | 保存综合异常和重复候选过程，主成绩保留首次正常失败 |
| Set2 关闭组 Prob155 | 初版出现 `2'b2` 等非法二进制字面量，修复仍未消除错误 | API 正常返回，失分来自代码生成与修复 |
| Set2 关闭组 Prob156 | 初版有多驱动，修复又把过程赋值放到过程块之外 | 保存父子代码及新增语法错误，不能归为 API 故障 |
| Set2 关闭组 Prob092、094 | 编译、展开通过，综合分别运行约 145、111 秒后用完剩余预算 | 记共享求解预算耗尽，不能仅按旧标签写成“工具不可用” |

此后按主成绩重新整理四组结果。白天进度消息中的有效样本平均分、开启组 59 道满分等临时数字不再作为最终汇总。修改位置和选用的原始尝试保存在各组 `data/audit/classification-audit.json` 与 `data/results/summary.json`。

### 9. Set2 最终结果和模型选择讨论

Set2 四组当天全部结束。下表采用当天确定的主成绩口径，并与保留的逐题 JSON 复核一致：

| 实验 | 满分 | 0.7 分 | 0.2 分 | 0 分 | 总分 / 156 | 平均得分率 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 010：Agent，Skill 开 | 55 | 1 | 86 | 14 | 72.9 | 46.73% |
| 014：Agent，Skill 关 | 91 | 0 | 51 | 14 | 101.2 | 64.87% |
| 012：baseline，思考关 | 30 | 1 | 83 | 42 | 47.3 | 30.32% |
| 013：baseline，思考开 | 31 | 0 | 84 | 41 | 47.8 | 30.64% |

两组 Agent 各有 142 题完成独立判分，另 14 题因内部失败按约定计零。012 的 156 题全部完成独立判分；013 有 155 题独立判分及 1 题生成失败零分。内部失败零分与独立判定器的 L0 分开保存。

相同 156 题配对中，Skill 开启更好 23 题，关闭更好 52 题，相同 81 题。关闭组仍使用优化后的 Agent 核心，因而这组对照反映的是阶段指导和经验附加后的表现。开启组同时含试用经验，基础提示、实际请求、预算及修复链需要一起核对，不能只从总分推出某一条经验的作用。同期查阅了无关上下文干扰、额外指令约束和 Qwen3 使用说明，把“指导不适用、召回过宽、上下文增加”列为待查原因，没有把“14B 不适合 Skill”定为结论。

用户开始考虑以 14B 作为后续模型，理由是既要看 Agent 得分，也要看相对裸模型的提升。当天保留它作为值得继续评估的候选，尚未确定最终本地模型；本地权重、量化、显存及离线推理性能没有测试。Agent 与 baseline 的采样参数和预算不同，当前比值只用于本次配置的观察，最终报告的严格增益对照仍需统一实验条件。

耗时也拆开记录：归档中主尝试平均求解时间，010 为 73.27 秒、014 为 177.47 秒，两组 baseline 分别为 6.88 秒和 12.38 秒；独立评分另计。这些是不同组各自的运行数据，尚未据此定位 Skill 与工具开销的因果关系。早期脚本失败、恢复、补测的时间也不能混入正常求解耗时解释。

当天还讨论了题集质量。检查题集的既有参考验证和生成材料时，发现先前数据制作中使用过 Icarus；这与本轮独立评分使用 Vivado 是不同阶段。没有据此宣布全部题面和参考答案均无问题，也没有重新完成全题集参考实现验收。后续逐题分析继续同时核对题面、参考验证和候选代码。

证据入口：[010 得分记录](../../../Fodex-dataset/test/010_set2_Qwen3-14B_Qianwen-MaaS-API_all156_skill-v3-interim-on_trial6_tb-off/01_得分情况.md)、[014 得分记录](../../../Fodex-dataset/test/014_set2_Qwen3-14B_Qianwen-MaaS-API_all156_skill-v3-interim-off_trial6_tb-off/01_得分情况.md)、[四组配对结果](../../../Fodex-dataset/test/010_set2_Qwen3-14B_Qianwen-MaaS-API_all156_skill-v3-interim-on_trial6_tb-off/data/analysis/comparison/set2-paired-comparison.json)。

### 10. Set3 续测、额度故障和第一个工具误归因案例

Set3 关闭组下午开始运行。用户明确要求 Agent 只接收题目，参考答案和参考测试台留在外部评分侧。关闭自测台后，内部仍执行静态检查及 Vivado 编译、展开、综合；外部评分再用独立功能测试判断最终提交，因此“内部通过”和“功能满分”是两种记录。

22 时左右出现明确的 HTTP 403、`insufficient_quota`，这次可以确认是额度耗尽。首轮 156 题均已尝试时，141 题有主成绩、15 题只有外部故障记录。随后在题目边界换用可用账号，保留同模型、思考和流式配置，只补没有成绩的题。控制器曾重新尝试已有内部零分的 Prob003，核对后保留首次零分，不用后续结果覆盖。旧目录同期完成编号迁移，续测接入实际的 `011_set3_…` 路径。

Prob003 暴露了需要深入调查的问题：Vivado 报 `Failed to create directory 'C'`，随后综合退出码为 0，成功标记、DCP 和报告均存在；Agent 却将目录诊断归为候选 RTL 错误，调用模型修复，最终因重复候选空提交。最初把它直接改称纯外部故障并不准确，晚间重新分成两层：目录错误的触发原因待查；Agent 错误归属和无效修复已经发生，按本轮口径保留零分。命令、日志矛盾、代码位置和各轮候选进入错误报告。

23:38，Prob150 完成并保存 0.2 分，后台按要求暂停，已有 150/156 条主成绩。23:57 恢复，继续最后六题。8 日结束时测试仍在执行，最终成绩和归档结果记在 9 日。

### 11. 整理实验数据、原始经验和提炼候选

晚上整理 Set2 四组交接材料，要求错题逐题保留题意、代码行、反例、模型请求与响应、各轮差异、工具诊断、停止原因。仅写“功能失配”还不能支持队友修改。关闭组先补齐 65 道非满分题的具体原因，开启组和 baseline 的剩余分析继续保留待办，9 日接着完成。

整理中明确两种 JSON 的关系：运行自动提取的是本题经验候选，汇总器负责收集和去重；实验交付的两份 JSON 还需要核对证据、归并同类内容、净化描述并区分设计与错误。Skill 关闭组和 baseline 没有运行时自动提取，后续条目来源应记为归档分析。此前直接把“有 JSON”理解为“已有可用经验”过于简单。

各实验按用途整理 `data/`：配置放 `config/`，主成绩放 `results/`，逐题分析放 `analysis/`，整理核对放 `audit/`，执行和续跑记录放 `execution/`，原始经验放 `experience-raw/`，提炼后的两类候选放 `experience-candidates/`，逐轮代码、模型和工具证据仍保留在运行归档。实验根目录保留得分、错误、改进建议三份报告。队友只提供报告和汇总的旧实验按已有材料保存，本轮没有替其补造原始过程。

22:35 的一次整理版本中，010、014、013、012 的错误/设计候选分别为 25/6、28/4、8/1、9/1。这是当时的中间版本，9 日结合全量错因又做筛选，最终数量在次日日记记录。当天报告与导航核对 11,705 个本地链接，并修正迁移中误替换的历史批次路径。

实验文件夹加三位编号，去掉命名中的首次启动日期和 PR 后缀，版本与日期回到配置中；009 与 010 的序号互换，使 14B 测试集中排列。建立“使用报告集合”和“测试问题分析记录”，文件名用实验编号、用途、日期，例如 `1、2、32-改进代码修复逻辑-10.9.md`。使用报告的用途在讨论中纠正为“哪些数据促成了哪些项目改动及验证”，不能把整理数据写成改造 Agent。当时尝试代写的草稿随后被用户要求删除，日记保留这一过程，不把草稿当正式交付。

### 12. 保存版本、推送分支和启动数据交付

本地优化按 12 个功能单元提交，随后推送到 `feat/ross-skill-improvement`，最后一个提交为 `9c1ff02`。十二项分别是：

| 提交 | 保存的工作 |
| --- | --- |
| `d58d259` | 思考配置和推理用量记录 |
| `da8c754` | 重复模块、ANSI 端口重复声明检查 |
| `7180d11` | 候选错误与工具环境故障分类 |
| `d6e99cc` | 原文需求与候选诊断关联 |
| `7a89c27` | 补丁拒绝定位与完整源码恢复提示 |
| `d3cb8c8` | 验证时间预留与阶段耗时 |
| `7b193ff` | 中断、上下文失败及多轮证据 |
| `f15d9a2` | 审查后的 ANSI 重复声明错误经验 |
| `471898a` | 经验去重保留标识符和动作差异 |
| `c6a1652` | 基于实测完善并限定运行时 Skill 指导 |
| `a65d87f` | 候选整理和变量声明错误经验晋升 |
| `9c1ff02` | 优化说明、候选管理待办及交接文档 |

PR 总标题准备为“基于 Set2 27B 实测完善 Agent 求解、修复与经验管理”，保留小提交，由用户在网页创建和合并。22:48 的对话确认分支推送成功，当时没有代为合并 main。之后发现个人开发日记未补齐，23:03 完成 5—8 日的本地补记，这部分当时未提交、未推送。

dataset 的规范和问题记录分开提交，23:18 核实远端到 `435ada8`。实验文件走 DagsHub Storage。因为云端仍是旧命名，用户要求清空旧桶后按本地新目录重传；待清理清单有 99,693 个对象，计划上传除运行中 011 外的 15 个实验。23:34 暂停，23:57 恢复。8 日结束时仍在云端清理与接续处理中，尚不能记录为“全部上传完成”。

## 2026-10-09 开发日记：五组14B错因分析、工具异常复现与改进清单

### 1. 完成 Set3，并确定五组最终范围

00:29，Set3 关闭组最后一题完成，测试进程退出；随后归档三份报告、181 次原始尝试和逐题数据。最终 156 题中，81 题满分、1 题 0.7 分、62 题 0.2 分、12 题内部失败零分，总分 94.1/156，平均 60.32%，满分率 51.92%。其中 144 题完成独立判分，12 题按内部失败计零，外部未取得成绩为零。

与 Set2 关闭组的 64.87% 相比，Set3 低 4.55 个百分点。当天没有把差异直接解释为泛化能力差：题型、难度分布、预算和工具处理都要逐题看。Set3 中组合、时序、FSM 的平均得分率分别为 74.03%、51.00%、42.50%；难题 27 道，5 道满分。主尝试平均求解 175.07 秒，其中模型调用平均 124.14 秒，工具预检 3.34 秒、编译 0.76 秒、展开 1.82 秒、综合 44.22 秒；未执行阶段按零计，多轮工具时间累加，独立评分另计。

当天删除已经停止、只测七题的旧 015 Set3 baseline 思考开启目录；稍后又删除未启动、没有成绩的旧 016 Set3 Skill 开启预建目录。最终保留用于这轮分析的五组是 010、011、012、013、014，共 780 条主成绩。这里的 015、016 指当天旧目录，后续新实验可能重新使用编号。

证据：[011 得分情况](../../../Fodex-dataset/test/011_set3_Qwen3-14B_Qianwen-MaaS-API_all156_skill-v3-interim-off_trial6_tb-off/01_得分情况.md)、[011 主成绩与全部尝试](../../../Fodex-dataset/test/011_set3_Qwen3-14B_Qianwen-MaaS-API_all156_skill-v3-interim-off_trial6_tb-off/data/results/summary.json)。

### 2. 从“保留了错误”继续做到“说明失分原因”

Set3 测完后的初稿保留了非满分题的结果，但 59 题主要只写“功能失配”。用户要求把它们继续分析到具体机制，方便队友直接修改。上午逐题补入题面要求、最终代码行、首个反例、修改建议及内部修复过程；75 道非满分题都有对应记录，报告链接检查 2,096 项通过。

之后把同样的要求扩展到全部五组。最终覆盖 492 条非满分主记录：40 条 Agent 零分、369 条非零失分、83 条 baseline 零分。中途曾汇报 498 条，后来剔除七题未完成 Set3 baseline 组后，五个完整组固定为 492 条。内部修复后成功的记录继续保留，不因最终满分而删除早期错误。

本次补充的具体错误包括：把优先级顺序当掩码；用 3 位变量保存 8 位规则表；取模常量被位宽截成零；输入数据转换后仍使用原操作数；饱和运算在比较前丢掉进位或负值；算术右移写成逻辑右移；FIFO 输出读取旧状态；窗口计算漏掉本拍输入；串行接收漏掉最后一位；ACK 计数晚一拍；完成脉冲没有及时清除；序列匹配和状态转换处理错误。这些条目按实验、题号、候选版本分别记录。

还纠正了几类旧结论。零分题实际停在接口检查或综合超时时，不能用代码中潜在的功能错误解释其直接失分；有些题原先只归因“异步复位”，首个反例实际由旧值阈值比较、额外前拍事件条件或 ACK 判断晚一拍引起。基线原先只写“没有可发布候选”的 19 道零分题，补出了非法表达式切片、多驱动、不存在的 `count_ones()`、代码不完整等具体诊断。

这一阶段的改动是数据和分析记录，尚未据这些发现修改 Agent 源码。建议改法与已验证修复分别标注，不能把写出了建议当成问题已解决。

### 3. 深入检查 Set3 的 003、009、013

这三题从错误报告继续追到原始工作目录、工具日志、综合 Tcl 和冻结 Agent 执行器。补存了 24 份证据文件，分别检查测试脚本、Agent 处理和 Vivado/本机环境。

| 题目 | 已还原的过程 | 当天结论 |
| --- | --- | --- |
| 011/003 | Vivado 启动目录错误，之后退出码 0、综合成功且有产物；Agent 归为 RTL 失败并修复，最终重复候选、空提交 | 已确认工具错误归属缺陷；目录错误的最初触发原因待查 |
| 011/009 | 最初综合通用失败；模型给出围栏和上下文行都不合法的补丁，且未形成有效修改；格式恢复后重复候选 | 修复未解决问题；严格补丁拒收和重复保护本身有依据；最初综合异常原因未知 |
| 011/013 | 首版声明错误和后续补丁问题已在原测试中修正，独立功能测试通过，最终独立综合失败 | 原 0.7 分来自最后的综合失败，不能归到已修好的声明错误 |

先用原 RTL、原 Tcl 做六次隔离综合：三题直接调用 Vivado，各一次；再经当时冻结的 Agent 执行器各一次，均通过。并行对照复现出 `Failed to create directory 'C'`，但随后综合仍成功，证明目录异常确实会发生，并未证明并行是唯一原因。

文件系统追踪最初被权限阻断，返回 `0x80070005`。管理员录制时捕获到 Vivado 访问 `.Xil/.../realtime/TopModule.tcl` 的共享冲突，重试后综合成功；后来发现该轮同时提升了 Vivado 权限，又增加“仅录制器提权、Vivado 保持普通用户”的对照。到 13:22，三题累计十四次综合复现均完成，009、013 的原综合失败仍未重现。文件冲突是观察到的现象，尚不足以解释那两次历史失败。

已确认的软件处理链定位到冻结版本的 `candidate.py`、`stages.py`、`runtime.py`：工具层没有将目录诊断识别为环境问题，阶段归因把它交给候选，求解器据此进入 RTL 修复。003 的原日志回放支持这一判断。原来的 003、009 零分和 013 的 0.7 分均保留，诊断重跑没有替换主成绩，也没有重新调用模型。

证据：[011 错误记录](../../../Fodex-dataset/test/011_set3_Qwen3-14B_Qianwen-MaaS-API_all156_skill-v3-interim-off_trial6_tb-off/02_Agent错误记录.md)、该组 `data/analysis/incidents/tool-reproduction-20261009/`。

### 4. 扩展异常核查，确认哪些问题仍在当前代码中

继续检查五组归档后，发现历史综合异常不止最初列出的五条，Set2/148 也有同类通用失败，最后补齐为六条。Set2/022、083、148 用原代码重验综合通过，原成绩没有变化。原 Temp 目录、隐藏综合文件、崩溃事件和 Tcl 用户缓存对照没有提供足以确定历史根因的新证据；缓存对照仅作用于诊断子进程，没有改成项目全局设置。

用户随后确定：先聚焦 Agent 已暴露的问题，外部异常保留证据和未确认状态。003 的环境误归因、009 的无效修复，以及接口门禁直接停止可以进入改进清单，不必等所有偶发工具异常查清才开始工程修复。

40 条 Agent 零分补齐各轮代码、修复差异、工具反馈和停止原因，其中 11 条直接停在静态接口门禁。用当时项目检查器重放这 11 份原始候选，仍全部得到 `unknown`，求解器也仍有直接收尾的路径。这使接口问题从“旧测试现象”变成了当前源码可以重现的问题。

超时也按阶段重新核对：011/031、033 首次生成分别约 319、343 秒，完整代码返回后综合只剩约 30、7 秒；011/115 持续收到推理流，到截止前才开始输出少量代码；011/154 是首次生成完成、综合多驱动报错后，在修复调用中超时。把这些写成“API 没接上”会改错方向。

本次调查同时暴露出记录方案的缺口：虽然保存了调用、代码、trace 和工具日志，偶发综合失败仍缺 Tcl 错误栈、完整启动环境以及当时并行进程和资源状态。后续应在工具诊断处补采集，历史缺失无法靠推测补齐。

### 5. 整理候选经验和跨组改进清单

Set3 关闭组没有自动经验提取，最初从八道修复后满分的记录中整理出 4 条错误、9 条设计候选，注明归档分析来源。随后把五组候选与最新错因重新核对，合并同类描述，保留原始版本、证据与暂不采用原因。

17:19 的整理结果为五组共 51 条错误候选、20 条设计候选，十份 JSON 的格式、哈希和证据路径检查通过。它们分别放在每组 `data/experience-candidates/error_candidates.json` 和 `design_candidates.json`；跨组来源及去重关系放 `data/analysis/`。这些仍是待审查的候选，有些改法尚未重验，当天没有晋升到 Fodex 正式经验库。

跨组改进清单最初放在 011 内，容易被误读为只覆盖 Set3，随后移到公共“测试问题分析记录”，命名为 `010、011、012、013、014-Qwen3-14B全部测试改进清单-10.9.md`。它列出 26 项改进，并链接全部 492 条非满分记录。主题包括门禁、错误归属、预算、修复和格式恢复、模型响应、工具诊断、RTL 合法性、算术、组合、时序、FIFO/存储、FSM/协议、复位、经验及离线部署。

证据：[五组14B改进清单](../../../Fodex-dataset/测试问题分析记录/010、011、012、013、014-Qwen3-14B全部测试改进清单-10.9.md)。

### 6. 讲清多轮闭环与 Skill、经验库的关系

下午专门对照源码回答“是顺序调用还是按结果选择 Skill”。确认现有实现是在预先定义的阶段图上，根据检查结果、错误归属、可修复性、轮数和剩余时间选择分支。`next_stage()` 决定下一阶段，`use_stage()` 加载对应的固定 Skill 并记录事件；模型没有自行扫描全部 Skill 或重排工作流。

第一轮把题目、生成 Skill 的模型指令、匹配到的设计经验交给模型。检查失败后，程序保存当前候选与诊断，通过修复门禁，再匹配错误经验，给修复模型发送原题、接口、上一版完整代码、实际反馈、修复指导和命中经验。第二、三轮在各自父候选基础上修改，再重新检查；没有经验命中也能继续修复。

设计与错误经验分别在两个检索 Skill 的 `experiences/lessons.json` 中。`SKILL.md` 规定如何做，经验条目提供适用的具体知识。只有生成、修复阶段投影模型指令，其余阶段主要由 Python 与工具执行。这个解释补清了先前“调用 Skill”与“模型执行步骤”容易混淆的地方，可用于后续 REPORT 第 2、4、5 节。

### 7. 建立先改 Agent、后改 Skill 的实施顺序

晚间用户要求结合五组结果、当前项目和比赛目标，先列完整优化点，一项一项实施，`skill/` 放最后。当天形成十项建议：接口与修复资格；工具错误归属；生成/修复/验证预算；修复针对性；格式恢复及重复候选；候选保留和发布；功能验证；模型响应和超时分类；底层诊断；本地离线运行验收。

审查当前代码时确认，完整源码回退、小源码优先完整输出、修复调用限时、逐轮历史、阶段耗时已有实现，应先重放旧样本检查效果。首次验证预留默认为零，通用综合错误可能进入候选修复，则需继续核对实际失败链。三组 Agent 总计 40 条零分、199 条 0.2 分、2 条 0.7 分，前者主要用于查流程损失，后两类还涉及内部检查无法发现的功能问题。

当时参考了可访问的赛事首页和 ROSS 说明；Gitee 接口、评分详情页读取失败，未取得的条款没有用于补造结论。最终模型、镜像和原生 Linux 离线工具链验收继续作为后续工作。当天只做分析与清单，没有实施这轮 Agent 优化。

### 8. 数据仓库路径、云端同步和交付的实际状态

凌晨原 DagsHub Fodex 桶清空后开始重传，早上完成 15 个实验、148,324 个文件的上传，上传失败为零。最初把 ETag 当 MD5 校验造成全组误报，抽查内容一致后改为读回内容计算 SHA256；内容核验又因下载断连和异常处理分支报错中断，修复后恢复。因此该轮“上传完成”与“全部内容核验完成”分开记录。

随后接入第二个分发仓库 Fodex2。最初计划 004、010、012、013、014 五组，004 已上传 18 个文件后，用户要求排除，云端撤下、本地保留。12:35 确认 Fodex2 的 010、012、013、014 共 46,267 个文件通过内容 SHA256、清单和大小核验，缺失和失败均为零。之后新补充的错因和候选仍需要增量同步，不能用中午的核验结果代表傍晚新版已同步。

目录改名后旧的 Git 忽略规则不再匹配，十六个实验目录显示为大量未跟踪文件。先用本地 exclude 隐藏，用户要求队友也能使用，转为公共 `.gitignore`。随后把本地实验统一放进 `test/`，规则和分析说明留在外面；README 补上 VS Code 同时打开 Fodex 与 dataset 的工作区步骤。主仓库确定为 Fodex，由用户和测试队友共同收集数据；Fodex2 用于向另一位队友分发。

下午尝试把两桶原有数据在服务端移到 `test/`，涉及十九个目录、194,591 个对象。验证了服务端复制后开始迁移；用户改为保留旧目录，停止迁移并恢复原路径。15:54 的结束状态是原路径已恢复，临时复制副本仍在，后续整理停止。两边 Git 规则同时忽略 `/test/` 和根目录三位编号实验，后续新增实验采用 `test/`。

17:30，dataset 本地整理规范与远端冲突按用户选择保留本地版本，正常合并并推送到 `1e889b2`。这是 Git 文档同步。随后更新四个 Set2 目录并上传 011 时，脚本要求云端返回自定义摘要字段，但 Storage 未返回，造成上传核验失败；改为读回核验后，用户决定改用微信打包，17:50 停止上传。部分文件已经上传，整批增量同步未完成。

清理了九个临时或重复缓存目录，约 160 MB，保留正式实验和两份原始系统追踪。桌面打包按用户纠正改为“一个总文件夹保留 `test/` 与公共分析目录，再压成一个 ZIP”，检查 9,284 个链接均有目标、无本机绝对路径依赖。复制遇到 Windows 长路径问题后继续处理，但 18:10 用户要求停止，压缩包未完成；未完成的桌面副本随后清除，dataset 原件保留。当天最后检查没有残留的 Python、Vivado 或压缩进程。

### 9. 当天结束时仍需继续的事项

- 先按已确认的失败链修改 Agent，特别是接口 `unknown` 停止和工具环境误归因；每项与当前源码对照，避免重复实现已有能力。
- 六条历史综合异常仍有底层触发原因未确认，已有反例、原日志和复现结果继续保留。
- 五组候选仍需效果验证和正式审查；自动提取、归档分析、候选试用、正式晋升分别记录。
- 当天下午新增分析和 011 的完整云端交付未全部完成，桌面总包也未完成。
- 本地模型与比赛原生 Linux 离线环境尚未验收；三组 Agent 的功能自测均关闭。

## 2026-10-10 开发日记：本地历史中未检索到项目开发对话

本次检查了本地 `sessions`、`archived_sessions` 中该时间段及跨日会话，按消息时间换算北京时间，未找到 10 月 10 日可独立归属的 Fodex 开发对话。这里保留日期，不补写当天修改、实验、提交或完成状态。9 日已确认的成果和待办延续到 11 日；这项检索结果不表示当天一定没有线下工作。

## 2026-10-11 开发日记：基于三组14B记录修复接口门禁与工具错误归属

### 1. 更新 main，分清团队新能力和本轮工作

上午先同步 Fodex，保留 lxm 原有未提交日记，dataset 不参与这次同步。前三次 GitHub 连接失败，分支未变；随后重试成功，从 `9c1ff02` 快进十三个提交到 `e033a05b0ac07ac7dc318ba86f127b4384a0536f`。main 没有改 lxm 文件，报告哈希与同步前一致，无需处理内容冲突。

对比这十三个提交，团队新增或完善了：生成 Skill 常驻规则和八类专项规则，每题至多选择两类并在修复复用；统一 Skill 开关两侧的基础系统策略；饱和加法丢进位、倒计数完成脉冲提前触发两类窄模式静态检查；端口解析不完整时不再输出部分确定接口；更准确的需求关联和 Skill 投影事件；DashScope 配置、thinking 参数格式以及消融、候选哈希绑定评分和成本记录工具。

团队材料中的四题 Qwen3-14B 专项实验，Skill on 源码审计 400/400，off 为 372.5/400；该次没有可用 Vivado，属于四题单次源码审计。它不是 dataset 五组 156 题的复测，也不是本次同步前后的版本对照。提交时历史软件回归为 1013 通过、27 跳过，本轮同步时未重跑。

之前依据 dataset 14B 晋升的变量声明经验仍在，main 没有修改其审查记录。接下来需要直接用 010、014、011 的原始结果分析当前 Agent，而非把团队四题实验视为这批数据已处理完。

### 2. 从抽查扩展到三组全量清点，再确定优化顺序

最初先复算 Set2 开关两组 312 条主成绩，检查部分题面、候选、请求与日志，提出同拍新旧值、算术、接口和修复问题。用户再次明确目标是先修 Agent，不先改 `skill/`，并要求全部覆盖。随后不再将抽查称作全量审计，改为横向检查三组共性，再逐组深入。

分工曾讨论按文件夹分两批、按 Agent/Skill 职责分两人，最终用户决定先自己统一推进。两组 baseline 保留作背景，这轮工程审计以 010、014、011 三组 Agent 为范围，顺序是先跨组共性，再按组分析。

11:24 完成全量运行清点：468 条主运行、639 次归档尝试、27,735 份文本证据；29 条最终满分的主运行也经过多候选修复，纳入检查。核对内容包括调用、候选、诊断、工具和判分记录；每项机制和建议是否验证另行注明。

形成十二项实施清单：

| 顺序 | 事项 | 对应证据或安排 |
| --- | --- | --- |
| 1 | 接口检查与修复资格 | 十一条历史 `static_unknown`，十条明确接口差异，一条声明解析未知 |
| 2 | 工具错误归属和底层诊断 | 011/003 的目录错误，以及通用综合失败的成功修复对照 |
| 3 | 生成、修复与验证预算 | 011/031、033 长生成；014/092、094 工具阶段超时 |
| 4 | 修复定位和进展判断 | 多轮改动后原语法问题仍存在，要区分未推进与出现新错 |
| 5 | 格式恢复与重复候选 | 011/009；先验证已有严格补丁和完整源码回退 |
| 6 | 确定性声明修复 | 核对已有 `10-1280/10-9336` 支持，不泛化为自动改写算法 |
| 7 | 模型响应和超时分类 | 011/115 有 HTTP 200 与推理流，仍未按时返回完整代码 |
| 8 | 功能自测覆盖与误拒绝 | 当时列为评估项；晚间用户明确后续保持自测台关闭 |
| 9 | 静态功能检查的覆盖 | 两个窄模式检查是否命中历史错误，不能当通用功能验证 |
| 10 | 候选保留与发布策略 | 核验是否真的丢失符合策略的候选，不能只见空提交就放宽 |
| 11 | 参数、成绩及归档一致性 | 保留流式、思考、采样参数、主尝试和辅助补测差别 |
| 12 | 进程、隔离和本地部署 | 超时清理、连续请求、真实离线环境仍需验收 |

Skill 后续主题单列算术、组合映射、时序更新、FIFO/存储、FSM/协议和经验干扰。三组数据都用于分析后，Set3 也不能再称作未见过的留出集，之后检验泛化需要另留题族或新题。

证据：[三组全量优化清单](../../../Fodex-dataset/test/010_set2_Qwen3-14B_Qianwen-MaaS-API_all156_skill-v3-interim-on_trial6_tb-off/data/analysis/agent-audit-20261011/optimization-checklist.txt)、[468条主运行清单](../../../Fodex-dataset/test/010_set2_Qwen3-14B_Qianwen-MaaS-API_all156_skill-v3-interim-on_trial6_tb-off/data/analysis/agent-audit-20261011/primary-runs.csv)。

### 3. 第一项：让明确的接口错误可以修复

原逻辑能看出部分接口差异，却按不确定结果停止。十一条主要记录逐条对应为：

| 原始记录 | 问题 |
| --- | --- |
| 010/058、011/060 | `z1` 应为 3 位，候选写成 1 位 |
| 010/082、084、127；011/084 | 内部 `previous` 被加入公开接口 |
| 014/088、090 | 内部 `limit/W` 被写入端口列表 |
| 014/112、113 | 内部 `duty` 被写入端口列表 |
| 011/029 | 声明无法由当时文本解析器确认 |

改动放在 `agent/tools/rtl.py` 和既有求解流程中。题面明确给出完整接口规范时，检查返回缺失、多余端口以及方向、位宽等具体差异，进入有界修复。普通说明列表、接口冲突或不完整仍保留不确定，不能根据猜测改代码。

初版审查发现，虽然检查了题面开头，仍从全篇收集端口行，可能把后文示例混进要求。随后把范围收紧到明确引出的连续接口块，保留规范行号；坏行、重复、零宽、冲突声明继续返回未知。缺省一位宽也需要题面引入语支持，不能随意补齐。

第一次静态重放已经看到原先通过的候选没有被拒绝，但用户随后要求先停测试、继续审查。当天明确停止正在运行的软件回归，解释所遇权限、编码问题属于软件测试环境；这时没有启动真实 Vivado。继续实现和补用例后，直到 12:49 用户确认软件回归才重新执行。

### 4. 第一项：解析未知时取得受控诊断，并保持顶层身份

对题面接口已经明确、只有候选声明解析不了、其他静态检查通过的情况，新增受限诊断资格。运行时在修复轮次和预算允许、后端已注入该能力时，复用 Vivado 的预检、编译、展开取得诊断，不生成延迟自测、不执行综合。计划记录 `purpose=interface_diagnostics`、`verification_scope=compile_elaborate`。

只有带明确 VRFC/XSim 编号、源码位置且归属于当前候选的编译诊断才能推动修复。编译展开成功后，接口未确认的候选仍是 `unknown`，不成为已验证答案；环境、超时和进程问题也不触发 RTL 修改。诊断复用总截止时间、编译修复限时、再验证预留及已有轮数。native 后端接入，Windows bridge 当天尚不提供这项诊断能力。

进一步审查发现，指定顶层解析不了时，拆题可能改选容易解析的辅助模块。修正为保持题目明确指定的顶层，通过 `agent.verification.rtl` 复用工具层端口读取，减少重复解析。增加受限非 ANSI 接口支持，比较模块体开头连续声明中的方向、数字范围、位序和 signed；遗漏、重复、冲突、未知类型、后置或嵌套声明继续未知。原有 `module_ports` 保持 ANSI 范围，避免连带扩大声明自动修复的适用范围。

还补回两条遗漏的诊断资格传递，并修正一个新增退化风险：前面已经结束的转义名称辅助模块不应让后面的顶层变成未知。参数化位宽、宏、类型别名和完整展开后接口反射仍未实现，当天决定不把第一项无限扩展为完整 Verilog 解析器。

### 5. 第一项的软件验收、失败处理与数据精简

12:49 开始离线软件回归。首批 240 项暴露两个问题：新增诊断参数误传普通验证包装调用；新用例拼接模块漏换行。修正实现和样例后 240 项通过，保留原断言及失败记录。

完整回归首次收集 1062 项，有八处失败：六处与 WSL 的 `jsonschema 3.2.0` 不符合项目锁定 `4.26.0` 有关；一处旧非 ANSI 用例仍要求未知，而新增受限支持应通过；一处 SIGTERM 检查在八秒内未收到模型请求。补齐临时锁定依赖、更新合法声明预期，再把哈希一致的源码放到 Linux 本地临时目录复查。SIGTERM 原断言通过，未放宽等待时间；Windows 挂载目录的精确耗时原因仍未证实。

13:11 完整回归结果为 1049 通过、13 跳过、0 失败。环境是本机 WSL2 Ubuntu 22.04 的断网网络空间，仅开放本机回环，使用假模型和工具替身；真实 EDA 与可选绘图按条件跳过。项目使用标准 Python/Tcl，没增加 WSL 运行依赖，WSL 软件验证也没有代替比赛原生 Linux 沙箱验收。

602 份历史候选静态重放结果：580 份原先通过的全部保持通过，5 份原先失败的保持失败，16 份明确接口错误从未知变为可修复失败，1 份继续未知。16 份包括重复尝试，对应十条主要记录，不写成救回十六道题；候选哈希和顶层身份均核对。

下午用户指出新增 `tests/fixtures/rtl_interface_14b/` 把数据维护带进项目。该目录有 36 个文件：十一份题目、十一份候选、十一份旧静态结果，加清单、说明和属性文件；另有四个历史数据测试方法。核对 dataset 副本一致后删除项目副本和该测试模块，把必要的最小端口、声明和路由断言并入现有测试，架构文档也删除历史数据目录说明。

精简后收集数由 1062 降为 1058，1045 通过、13 跳过、0 失败，减少的恰好是四个历史数据检查方法。项目保留生产代码、按行为组织的软件用例和维护文档，原题、候选、日志、哈希及历史对照留在 dataset。此轮没有改变生产逻辑或经验库。

第一项完成时，相对 `e033a05…` 本轮涉及八个 Agent Python 文件、八个测试 Python 文件和一份架构文档；另有原先未提交的 lxm 日记。19:03 再审查诊断资格、候选绑定、发布限制和预算，没有新增阻断项。复杂接口反射与真实模型收益继续作为未完成部分。

证据：[第一项回归与重放记录](../../../Fodex-dataset/test/010_set2_Qwen3-14B_Qianwen-MaaS-API_all156_skill-v3-interim-on_trial6_tb-off/data/analysis/agent-audit-20261011/software-regression-20261011-a61c/summary.txt)。当时完整验证通过归档 `full.py` 调用 `scripts.closeout run --no-runtime-experience-sync`；准确启动命令、锁定依赖、首次失败及重跑输出一并保留在该目录。

### 6. 第二项：纠正明确环境错误，补齐 Tcl 诊断

第二项先审查再实施。011/003 是明确的目录错误误归因；另发现 014/036、014/130 只有通用综合错误后，经修复取得满分。因此没有把所有 `Common 17-69` 一律改成停止修复，而是先处理有明确文件系统证据的错误。

19:18 开始在既有 Vivado 工具层统一识别目录创建失败、文件权限和磁盘空间问题，DUT 检查与自测共用分类，求解器沿原有“环境不可用、不修 RTL”分支结束。控制台错误、进程退出、成功标记和必要产物继续共同约束结果，退出码零和 DCP 存在不能抹掉错误。

预检与综合 Tcl 的 `catch` 增加阶段、错误码和调用栈；原日志截断可能丢掉中间诊断，因此在截断前提取和保留文件系统归因证据。没有新建归档系统或项目数据目录，也没有增加模型重试。

122 项聚焦检查通过，完整软件回归为 1052 通过、13 跳过、0 失败；Windows 自带 Tcl 的九个探针覆盖生成脚本的正常、异常分支。重放 580 次历史工具验证，453 次原先通过的仍通过；只有 011/003 主运行和 010/035 非主运行从“候选失败、可修复”变为“环境不可用、不可修复”。其余结果和修复资格不变，014/036、014/130 的成功修复路径保留。

用户确认比赛最终不是 WSL2，随后再次明确本机 WSL2 只用于软件回归。真实模型、真实 Vivado 和比赛原生 Linux 沙箱均未在这一轮启动。第二项首批修改三个现有生产文件、四个现有测试文件和架构文档。

证据：[工具错误归属首批记录](../../../Fodex-dataset/test/010_set2_Qwen3-14B_Qianwen-MaaS-API_all156_skill-v3-interim-on_trial6_tb-off/data/analysis/agent-audit-20261011/vivado-attribution-20261011/summary.txt)。

### 7. 第二项继续收窄：用确切 Tcl 错误码参与归因

晚间补充让新增 Tcl 上下文实际参与分类。只有预检或综合的 catch 头与当前阶段一致，且 POSIX 错误码为 `EACCES`、`EPERM`、`EROFS`、`ENOSPC`、`EDQUOT` 时，才认定明确的权限、只读或空间问题。`ENOENT`、`EIO`、未知码、缺少头部、错误阶段、源码或注释中的类似文字不据此关闭修复。

这一轮聚焦 126 项通过，完整 1069 项中 1056 通过、13 跳过、0 失败。580 次历史工具重放的结果及修复资格与上一轮相同：453 通过、116 失败、11 不可用。历史日志没有新增 catch 头部，因此重放证明旧行为保持，新增分支由错误码用例和七个 Tcl 探针验证。修改七个现有文件，没有新增项目数据目录。

后续源码审查还提出自测进程崩溃归属和成功证据一致性等潜在问题。23:36 用户收紧范围：本轮只针对 14B 实际暴露的 Agent 错误，不无限增加潜在问题，也不每轮额外保存成套快照和汇总。第二项在明确环境误归因和必要诊断处收尾；这些三组 tb-off 数据未实际触发的自测问题留待以后。

证据：[Tcl上下文归因验证](../../../Fodex-dataset/test/010_set2_Qwen3-14B_Qianwen-MaaS-API_all156_skill-v3-interim-on_trial6_tb-off/data/analysis/agent-audit-20261011/tcl-context-attribution-20261011/summary.txt)。

### 8. 第三项：排除直接压缩生成时间，继续查验证开销

23:42 开始检查预算问题。当前已有 `AGENT_VERIFICATION_RESERVE_S`，但它只是缩短模型请求允许的时间，不能让模型提前交出完整代码。011/031、033 在约 319、343 秒才返回完整回答，直接预留六十秒会在代码返回前取消请求。因此当天没有修改默认预留，也没有把“少给模型时间”算作修复。

三组主运行中 428 次完整成功工具验证，中位耗时约 54 秒、95% 分位约 61 秒；014/092、094 的验证总时间约 170、131 秒仍然超时。用户要求继续找真实耗时原因，不能仅凭不想造成退化就停止定位。

随后覆盖 468 条主运行及关联重试，核对 639 份结果、796 份模型传输记录、657 份调用记录、580 次工具验证的阶段日志和综合脚本。共有六次工具超时，其中四次属于主运行。发现：

| 样本 | 时间与阶段证据 | 当时可以判断的内容 |
| --- | --- | --- |
| 014/092 | 综合阶段约 145 秒，`synth_design` 已完成，后续报告与检查点未完成 | 超时落在综合后的处理过程 |
| 014/094 | 综合阶段约 111 秒，停在后续时序处理 | 不能都归因首次模型生成 |
| 014/093 满分对照 | 综合阶段约 136 秒，`report_timing_summary` 单独约 46 秒 | 时序报告有显著额外开销 |
| 011/031 | 生成约 319 秒，之后综合成功，后续处理未完成 | 减少报告开销可能有帮助，尚未实测 |
| 011/033 | 生成约 343 秒，综合只剩约 7 秒 | 仅去掉报告不能保证解决 |

三组已记录完成时间的时序报告中位数均约十七秒；014/092—095 的预检和编译也变慢，机器负载等影响没有排除，不能把全部耗时归给时序报告。

检查反馈链后确认：当前 Agent 不解析时序裕量、路径延迟等数值来指导修改；它会检查报告文件存在且非空，生成报告时的控制台错误也会参与工具判定。于是形成拟议方案：DUT-only 解题验证保留预检、编译、展开、综合、资源报告和检查点，把当前未用于数值修复的时序报告移到解题后的最终 RTL 分析。

用户明确后续 Agent 自测台保持关闭，并追问多轮闭环是否还在。对话最终说明，接口、编译、展开、综合诊断仍然反馈给模型；关闭自测不等于没有工具反馈，时序报告也不等于测试台。方案还需核对历史中是否存在报告阶段提供有效修复诊断的案例。

**截至 11 日 23:59，时序报告调整仍在讨论和证据核对阶段，尚未实施。** 后续实现属于下一天，不能倒记为 11 日已完成提速。

### 9. 当天的失败、有效处理与收尾状态

| 做法或发现 | 实际结果 | 保留的经验与后续 |
| --- | --- | --- |
| 仅因工具退出零、有 DCP 就忽略目录错误 | 与原日志错误证据矛盾 | 工具状态、诊断、标记和产物一起检查；明确环境错误不修 RTL |
| 初版接口扫描覆盖整个题面 | 可能把示例并入规范，产生误修 | 限定连续规范块，保留未知输入和正常对照 |
| 给普通验证也传新增诊断参数 | 破坏既有包装调用，聚焦回归失败 | 诊断与普通路径分别使用所需参数，修正后重跑 |
| 在项目复制完整14B历史样本 | 增加实验数据、来源和旧状态的重复维护 | 删除副本，保留最小行为测试，完整证据回 dataset |
| 直接统一停止通用综合失败修复 | 会影响已经成功的 014/036、130 修复链 | 保留原策略，只处理有明确归因证据的分支 |
| 直接预留六十秒、缩短首轮生成 | 会在历史慢例返回代码前取消 | 默认未改，继续找工具额外开销及目标推理环境证据 |

当天完成的是接口处理和明确工具环境归因的工程修复及软件回归，没有运行新的14B整组模型实验，没有调整 `skill/` 或晋升经验。代码仍在 `e033a05…` 之上的未提交工作区，原有 lxm 日记保留。

后续顺序为继续核实时序报告方案，再查诊断是否对准父候选、修复是否推进、格式恢复与重复候选、候选保留。复杂接口的完整反射、六条工具异常的历史底层触发原因、本地模型和原生 Linux 沙箱验收仍未完成。

## 10月8—11日素材与最终REPORT的对应关系

这部分是整理入口，后续写正式报告时从逐日日记和原始证据取材。

| REPORT 要求 | 本次积累的位置与内容 |
| --- | --- |
| 1、2：目标、总体架构与依据 | 8日四组测试取舍；9日多轮阶段与Skill关系；11日保留既有模块、先修Agent的顺序 |
| 3：模型及推理栈、候选选择 | Qwen3-14B云端实测、thinking/stream/采样参数、14B与27B讨论；本地权重、量化、显存仍待测 |
| 4.1—4.3：控制流、修复和上下文 | 明确接口错误进入修复；未知声明受控诊断；顶层身份；工具归因；预算与修复反馈 |
| 4.4：自我验证 | 三组tb-off的内部DUT检查与外部功能判分；11日晚确定后续自测台继续关闭 |
| 5.1—5.3：Skill、提炼、有效性 | 8日一条变量声明经验的修复证据与反例；五条退出试用；开关配对结果；9日候选重审；候选试用开关仍待实现 |
| 6.1—6.2：环境和方案/基线结果 | 五组各156题、分数分布、独立评分与内部零分拆分、冻结版本及参数差别 |
| 6.3：pass@1/pass@5 | 本轮有外部故障补测和有界内部修复，保留主成绩规则，未据此填写独立采样pass@k |
| 6.4—6.5：耗时与结果分析 | 模型/工具/评分分开；52题关闭更好；Set3差异；长生成与综合后报告开销 |
| 7：复现与环境依赖 | 完整实验目录、配置和脚本；Windows日志写入、编码、依赖；WSL软件回归与真实工具复现的各自范围 |
| 8.1：仍然失败的类型 | 492条非满分索引；接口、算术、同拍更新、FSM、FIFO及语法修复，按直接失分环节记录 |
| 8.2：无效尝试 | 试用经验证据不足、错误补丁、重复候选；全局停止通用综合修复和直接压缩生成时间未被采用的依据 |
| 8.3：方案边界 | tb-off功能盲区；复杂接口；模型迁移、同题回测、并行工具负载和目标平台差别 |
| 9：创新点与数字对应 | 可用工程证据为602份候选静态重放、580次工具结果重放；对应新模型得分增益仍待测 |
| 10：达成度与后续 | 11日接口/环境归因完成软件验收；预算方案、修复效率、候选试用和部署未完成 |
| 12：代码、完整分级、关键轨迹 | 下方实验索引、每日案例、主成绩JSON、各轮RTL/请求/trace、回归目录及对话来源 |

### 实验和证据索引

统一数据根目录为 `E:\Fodex-dataset\test`。以下编号指本次五组固定目录，完整名称保留模型、开关与快照信息：

| 编号 | 数据入口 | 主要用途 |
| --- | --- | --- |
| 010 | [Set2 Skill开启组](../../../Fodex-dataset/test/010_set2_Qwen3-14B_Qianwen-MaaS-API_all156_skill-v3-interim-on_trial6_tb-off) | 试用经验、开启组失败、配对结果及11日跨组审计 |
| 011 | [Set3 Skill关闭组](../../../Fodex-dataset/test/011_set3_Qwen3-14B_Qianwen-MaaS-API_all156_skill-v3-interim-off_trial6_tb-off) | 新题集表现、003/009/013工具调查、超时链 |
| 012 | [Set2 baseline思考关闭](../../../Fodex-dataset/test/012_set2_Qwen3-14B_Qianwen-MaaS-API_all156_baseline_thinking-off_stream) | 裸模型生成和独立评分 |
| 013 | [Set2 baseline思考开启](../../../Fodex-dataset/test/013_set2_Qwen3-14B_Qianwen-MaaS-API_all156_baseline_thinking-on_stream) | 思考对照、生成失败与评分 |
| 014 | [Set2 Skill关闭组](../../../Fodex-dataset/test/014_set2_Qwen3-14B_Qianwen-MaaS-API_all156_skill-v3-interim-off_trial6_tb-off) | 开关配对、接口错误、无效修复、工具耗时及成功对照 |

各组 `data/results/summary.json` 保存主尝试和选用依据，`data/results/task-scores.csv` 保存逐题分数；`data/runs/` 或 baseline 的 `data/tasks/`、`data/retries/` 保存原始过程；`data/analysis/` 和 `data/audit/` 保存错因、对照与整理核对；`data/experience-candidates/` 保留两类候选。实际原始文件通过每条记录的 `primary_result_ref` 等字段定位。

代码入口沿用项目既有职责：[接口工具](../../agent/tools/rtl.py)、[拆题与经验阶段](../../agent/solver/stages.py)、[路由](../../agent/solver/routing.py)、[运行时](../../agent/solver/runtime.py)、[Vivado候选验证](../../agent/tools/vivado/candidate.py)、[核心工具流程](../../agent/tools/vivado/flow.py)、[归档](../../agent/run/artifacts.py)。这些链接指向当前工作区；还原当日实现时使用相应 commit、实验冻结源码和回归目录中的差异记录。

### 本地对话来源与日期核对

本次从本地 `C:\Users\miyou\.codex\sessions` 和 `archived_sessions` 检索，按消息实际时间换算北京时间 2026-10-08 00:00 至 2026-10-12 00:00。同一会话的迁移副本、重复历史注入和反复询问进度合并核对；重复注入的旧消息不按重新写入的时间另算开发工作。主要来源如下：

| 会话ID | 本次采用的内容 |
| --- | --- |
| `01a11674-04c0-7010-b78b-1f09d899f381` | 8日四组矩阵与基线隔离，8—9日归档分类、主桶重传和Fodex2交付 |
| `01a11704-df8b-7621-b859-66819987c2b7` | 8日凌晨按天补全日记的要求和原记录整理 |
| `01a11745-a8bb-7023-aeaa-943981a5c07d` | 8—9日评测、计分修正、Set3收尾、五组错因、工具复现、候选整理与交付中止 |
| `01a11b53-0ce6-7690-8979-499f2e829f41` | 8日main融合、遗漏补回、经验晋升撤回、环境处理、十二次提交、推送和日记补记 |
| `01a11b68-dca4-7e80-9379-d3f64515fbeb` | 8—9日命名、数据使用记录、test目录、双仓库职责、云端迁移及恢复 |
| `01a11f8a-07d9-7b32-9139-3d1f471af259` | 9日阶段、轮次、Skill与经验检索的源码解释 |
| `01a12051-09c6-7301-840f-ca456ebd187f` | 9日晚先优化Agent、后处理Skill的十项建议 |
| `01a128cc-f398-7902-b6ad-fd92f41dac31` | 11日更新main、全量审计、接口和工具归因修复、软件回归、预算与时序报告讨论 |

本次补记复算了五组 `summary.json` 的全部 780 条主成绩，核对配对结果和11日回归摘要。没有重新运行模型、Vivado、上传或 Git 发布。原有日记保留；新增记录中的尚未完成事项以当天最后一次明确状态为准。
