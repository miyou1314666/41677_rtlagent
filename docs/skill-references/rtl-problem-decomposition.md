# rtl-problem-decomposition 参考来源与适配说明

本文件记录拆题 skill 的来源、适配依据和代码核对情况，供队友审查。
整理日期：2026-10-02。其他 skill 的资料分别放在本目录下的同名 Markdown 文件中。

## 这个 skill 做什么

新增[完整输出示例](../../skill/rtl-problem-decomposition/references/example.md)：用自编的
三位数据选择题展示端口、需求、条件和检查项怎样对应。示例只有题目和拆题结果，没有
RTL 答案。另明确 `ports.signed` 表示端口声明的类型，运算中的数值含义写在数据要求里。

读完整道题，整理出模块接口、功能、时序、约束和边界条件，按 `ProblemDefinition`
格式交给代码生成。文字、表格和波形中的要求都要保留；真正没说清楚的地方单独列出。

本轮只完善[拆题 skill](../../skill/rtl-problem-decomposition/SKILL.md)及两个英文参考文件：
[接口规范化](../../skill/rtl-problem-decomposition/references/interface.md)、
[行为拆解案例](../../skill/rtl-problem-decomposition/references/behavior.md)。
不改 agent、路由、经验目录、其他 skill 和 `ProblemDefinition` 字段结构。

### 参考了什么，怎样用到本项目

| 已读取资料 | 可采用的内容 | 未采用的内容及原因 |
| --- | --- | --- |
| [Agent Skills specification](https://agentskills.io/specification) | 名称、描述元数据，主文件与按需参考文件分工 | 不添加本项目加载器不支持的工具声明或 UI 路由。 |
| [AMD ROSS RTL lint skill](https://github.com/Xilinx/ross-ai-assistant/blob/main/skills/vivado-rtl-lint/SKILL.md) | 明确前提、职责和证据来源，区分真实工具结果与推断 | 它负责 lint，不是拆题；不导入 MCP 命令、工具检查、修复和默认器件。 |
| [rtl-skills / vdesign](https://github.com/phamcuong21478/rtl-skills/blob/main/skills/vdesign/SKILL.md) | 保留接口名称、参数和时序意图，区分结构接口与功能描述 | 不选择微架构、流水线、状态编码，不生成 RTL 骨架；参数范围必须来自题目，不能由拆题阶段自定。 |
| [rtl-skills / vfill](https://github.com/phamcuong21478/rtl-skills/blob/main/skills/vfill/SKILL.md) | 下游实现必须遵守上游明确接口和行为 | 本项目以原始题目为权威，不用设计提案替代；不采用它的 Verilog-2005、复位和工具流程默认值。 |
| [rtl-agent-team / systemverilog](https://github.com/babyworm/rtl-agent-team/blob/main/skills/systemverilog/SKILL.md) | 按主题组织条件性指导 | 不将编码风格、模块模板或验证流程塞进需求分析。 |

上表列出了参考内容及调整方式。链接指向上游分支，内容可能更新。

官方比赛 [API 契约](https://gitee.com/Vickyiii/rtlagent2026/blob/main/docs/API_CONTRACT.md)
和[评分文件](https://gitee.com/Vickyiii/rtlagent2026/blob/main/SCORING.md)本轮无法通过
浏览工具读取，因此没有据此新增比赛规则或评分结论。Vivado 2026.1 来自用户提供的
组委会要求；目标器件、时钟周期沿用初始化配置，拆题阶段不自行设定。

### 用哪些题目检查过读题规则

题目目录：`C:\Users\miyou\Desktop\verilog-eval-main\verilog-eval-main\dataset_spec-to-rtl`。
整理时读取了下列 `*_prompt.txt`，用于检查读题规则是否遗漏要求。这些编号方便队友
回看原题；skill 本身根据题目内容工作。本次没有读取参考实现或测试器。

| 已读提示 | 读题时要注意什么 |
| --- | --- |
| Prob004_vector2 | 字节顺序与位顺序不同；端口由文字列表给出。 |
| Prob009_popcount3 | 输出是置位数量，保留输入输出宽度，不能换成奇偶校验。 |
| Prob028_m2014_q4a | 明确要求 D latch 和 always block，不能以通用风格规则删除该要求。 |
| Prob047_dff8ar | 正沿、异步高有效复位、零复位值分别提取。 |
| Prob068_countbcd | 十进制编码、位序和外部使能输出分别保留。 |
| Prob143_fsm_onehot | 只要组合方程，且明确允许多个输入状态位同时有效。 |
| Prob146_fsm_serialdata | 数据位序、恢复行为、完成条件，以及仅在 done 有效时约束数据。 |

### 代码已经做到什么，还需要补什么

依据 [stages.py](../../agent/solver/stages.py)、[runtime.py](../../agent/solver/runtime.py)、
[加载器](../../agent/context/runtime_skills.py)、[提示词](../../agent/context/prompts.py)
及[架构](../architecture.md)核对：

| 内容 | 当前实现 | 本轮处理 |
| --- | --- | --- |
| 阶段加载与归档 | runtime 调用 `use_skill` 后执行 `decompose_problem` 并归档 | 已有阶段入口，具体读题能力仍取决于 Python 实现。 |
| 拆题执行者 | Python 规则处理；未将拆题正文交给模型作独立分析 | 不增加模型调用，后续单独决定执行方式。 |
| 文字端口列表 | 能识别 module named，但端口主要从 HDL 签名提取 | skill 明确要求支持文字接口，待实现。 |
| 需求拆分 | 取前 100 个非空行，主要分接口/行为 | skill 要求保留完整语义和跨行条件，不改当前代码。 |
| 行为证据 | 当前输出空 `behavioral_evidence` | skill 保留波形、表格、观察与推断规则，待实现。 |
| 状态判断 | 无顶层阻塞，无独立接口通常标为带假设 | skill 依据实际信息完整度判断，不把缺文件自动等同缺接口。 |
| 检索特征 | 当前有少量关键词和 latch 判断；检索对前提做精确匹配 | 后续要让拆题输出的特征词与经验目录使用的条件对应起来。 |
| 参数与不确定符号 | 交接没有独立参数对象，signed 是布尔值 | 用已有 requirements/ambiguities 表达，不增加字段或枚举。 |
| references | 当前加载器不会递归读取 | 主文件保留必需规则，参考文件待按需接入，不声称已自动生效。 |

后续接入时按上表补代码和测试。本次完成的是规则文档及格式检查，实际解题效果还需评测。

### 更多题目中的容易读错之处

本地目录清点得到 156 个 `*_prompt.txt`。本轮对这些文件做关键词检索，再完整读取
下列 10 个提示；没有逐题完成语义审查，也没有读取答案或测试器。规则依据题意，
不依据题号、熟悉的 HDLBits 解法或答案相似度。

| 新读提示 | 补充的通用规则 |
| --- | --- |
| Prob033_ece241_2014_q1c | 二补码与 signed overflow 属于数值语义，不等于无符号进位。 |
| Prob074_ece241_2014_q4 | 无 reset 端口也可能规定初始状态；说明中的 Z 不改变声明的 z。 |
| Prob093_ece241_2014_q3 | 区分整个电路与所请求的 mux 输入子电路，保留选择映射和结构限制。 |
| Prob105_rotate100 | 保留全部 ena 编码、两个保持组合及 load 优先关系；不从别题猜时钟边沿。 |
| Prob112_always_case2 | 说明中的八位例子不改变实际四位接口，同时保留例子解释的优先方向。 |
| Prob125_kmap3 | 按打印的轴标签解读 K-map，区分输入 d 和单元格 don't-care 标记。 |
| Prob131_mt2015_q4 | 子模块波形与顶层连接分开；不能把辅助模块名当成未明确的顶层名。 |
| Prob141_count_clock | 外部使能提供秒节拍，不新增分频；区分小时回绕、AM/PM 与复位优先。 |
| Prob144_conwaylife | 向量到二维网格映射、环绕边界、同时更新、加载与演化分开。 |
| Prob156_review2015_fancytimer | 多阶段输入消费、精确周期、无效窗口、完成保持和确认后重启。 |

另读 [rtl-skills / varch](https://github.com/phamcuong21478/rtl-skills/blob/main/skills/varch/SKILL.md)：
采用接口与需求双向覆盖检查、明确连接边界的原则；不采用新建微架构、搜索库、
生成骨架或改名顶层的流程。Fodex 拆题的工作仍是提取已有要求，而非设计 IP 架构。

核对 [NVIDIA VerilogEval README](https://github.com/NVlabs/verilog-eval/blob/main/README.md)
用于区分 specification-to-RTL 与代码补全任务，以及工具驱动的功能评测背景。
这不能证明最终比赛题集、题数或判分规则与本地完全相同。官方比赛契约仍需单独核实。

本轮强化“只有 prompt 也能完整审题”，但不假定每个 prompt 都无歧义。不增加模型
调用、路由、schema 字段或整库上下文；主文件保留必需阅读规则，参考文件承载条件性细节。

### 工具链与评测说明

主文件改为直接指导读题，减少实现状态说明和重复禁止项；增加逐输出的值、有效条件、
更新事件检查，以及输入假设与输出义务、条件词、公式与例子的交叉核对。
原有特定波形例子收短为通用观察规则，避免将熟悉题目的结构当作当前题目的依据。

开发阶段可以使用题集附带的参考实现和评测器检查生成结果、定位差异；这些评测材料
留在评测侧。测试与比赛中的解题过程都从给定 prompt 提取要求。本轮没有读取参考答案。

工具链静态核对：`agent/tools/vivado/candidate.py` 默认器件为
`xczu3eg-sbva484-1-e`，验证默认版本为 `2026.1`；编译与综合分别使用 `xvlog -sv`
和 `read_verilog -sv`。这些是当前代码配置，不能由此断言语言只支持某个“旧版本”。
[AMD UG901 SystemVerilog 支持](https://docs.amd.com/r/en-US/ug901-vivado-synthesis/SystemVerilog-Support)
用于核对综合支持语境。拆题规则保留配置与题目约束，不硬编码器件、周期或臆测的语言年份。

本轮再次核对 `vdesign` 的接口和时序提取原则，仅采用对明确需求有帮助的部分。
没有导入其微架构决策、固定复位、RTL 骨架或仿真步骤。现有 Python 语义提取与参考
文件加载的缺口仍以本文件前面的对照表为准，本次没有实现这些缺口。
