# 个人素材记录说明

记录人：lxm。本文件用于积累本人开发过程中的报告素材，请在完成阶段工作、实验或问题排查后及时记录，避免最后遗漏过程和依据。

- 按下面的 REPORT 章节填写自己实际参与的内容，暂时没有材料的部分留空；不必现在完成整份报告。
- 可以先用要点记录，不必写成正式报告语言。优先留下设计取舍、技能提炼、验证过程和无效尝试等事后不容易补全的材料。
- 区分已验证的结果、初步判断和待验证的想法；没有依据的内容不要填写。
- 涉及实验、技能验证或失败案例时，尽量附上日期、代码版本、实验配置和原始证据位置。原始日志、波形等运行产物保存在工作树外，本文件只保留必要摘要和证据位置。
- 本素材文件纳入 Git 管理，不要加入 `.gitignore`；请随阶段工作一起提交并推送，方便备份和后续汇总。
- 每个人主要维护自己的文件，项目后期共同核对，再统一汇总到根目录的 [REPORT.md](../../REPORT.md)。最终方案和结论在汇总时确认。

下方完整保留 REPORT 模板的章节、编号和表格。模板中的提交要求用于最终报告，本文件作为个人过程素材保存。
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

**2026-10-04 补充（继承实现）：** 保留的 `agent/models/chat.py`、README 和对应测试支持 `LLM_PROXY=system|direct`；`direct` 仅让本客户端绕过系统代理，继续禁止重定向。该未提交实现经 `bootstrap` 接入，未在本轮重新请求 API，不能据此声称断连或长请求问题已经解决。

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

### 4.3 上下文管理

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

## 5. 技能包

### 5.1 技能清单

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

## 6. 实测结果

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
