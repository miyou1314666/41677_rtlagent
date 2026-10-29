# FPGA 创新设计大赛 AMD RTL 本地智能体设计赛道 - 设计报告（draft）

## 1 方案概述

Fodex 围绕能力与增益确定技术路线，并结合运行时限和工程要求推进优化。各阶段的模型选择与优化重点随测试结果逐步调整。

### 1.1 任务定位

Fodex 面向根据自然语言规格生成 Verilog/SystemVerilog 代码的任务，由智能体调用本地开源模型生成 RTL，并根据工具检查结果修复代码。方案以生成满足模块接口、功能和综合要求的代码为目标，按照赛道要求，在 W7900 单卡、32 GB 显存的离线环境中运行，单题时间预算为 900 s[1]。

### 1.2 设计目标

Fodex 以**能力与增益**为主要目标，同时控制单题耗时并完善工程实现。开发初期采用较小模型，重点提高相对裸模型基线的增益；转用 27B 模型后，侧重提高题集得分，并继续改进同模型条件下的增益。后续围绕动态思考预算、上下文组织和 Skill 拆分开展优化，通过持续测试记录问题并修正实现，同时尝试 27B 模型微调与经验晋升。各阶段的工作侧重见表 [1](#ref-tab-development_goals)。

<a id="ref-tab-development_goals"></a>

表 1：项目迭代阶段与设计侧重

| **迭代阶段** | **主要侧重目标** | **代表工作** |
| --- | --- | --- |
| 初期探索 | 增益 | 小模型测试、工具反馈与修复 |
| 模型调整 | 能力与增益 | 转用 27B、优化同模型增益 |
| 预算与知识优化 | 能力、增益与代价 | 动态思考预算、上下文与 Skill 优化 |
| 综合完善 | 四项协同 | 持续测试、27B 微调尝试、经验晋升、skill细化 |

## 2 总体架构

Fodex 将题面输入、模型生成、工具检查与候选提交串联为完整流程，检查反馈回流至后续修复。各模块的职责与数据流向如下。

### 2.1 系统架构与运行流程

如图 [1](#ref-fig-fodex_architecture)所示，Fodex 接收题面后，根据任务特征和求解阶段加载 Skill 与已审查经验，构建模型上下文。求解核心结合剩余时间、上下文占用和代码输出预留确定思考预算，调用 Qwen3.8-27B 生成 RTL。提取出的候选代码依次接受 Slang 静态检查和 Vivado 检查。需要修复时，将工具诊断、对应源码及相关错误经验纳入下一轮上下文，再次调用同一模型；提取失败且满足重试条件时，也返回上下文构建环节。检查完成或满足停止条件后，系统根据各候选的检查证据选择结果，输出 `solution.v`。各轮模型交互、候选源码和工具诊断均归档保存，供失败分析和复现使用。

![](figure/architecture/fodex_architecture.png)

图 1：Fodex 总体架构与运行流程

<a id="ref-fig-fodex_architecture"></a>

### 2.2 设计依据

**（1）赛道任务与评价要求**：赛道要求根据自然语言规格生成 RTL，在单卡离线环境和单题时限内完成求解，并综合评价能力、增益、代价与工程质量[1]。因此，架构需要同时支持本地模型推理、工具检查、限时收尾及结果追溯。

**（2）已有研究与工具能力**：AutoChip、RTLFixer 为工具反馈驱动的生成与修复提供参考[6,7]。Slang、Vivado 能提供语法、接口、展开与综合诊断，但无法覆盖全部功能错误。因此，方案将诊断与源码关联用于修复，并补充针对明确任务要求的专项检查。

**（3）团队持续测试与迭代记录**：困难任务暴露出小模型的能力瓶颈，推动主力模型由 14B 转向 27B；长思考、不完整输出和修复耗时促成动态预算与候选保留；冗长日志、多轮信息累积及无关 Skill 指导推动诊断整理、上下文裁减和知识拆分；反复出现的设计与代码错误则成为经验提炼、审查和复用的来源。

## 3 模型与推理栈

模型选型与推理配置共同影响 RTL 生成质量和求解耗时。团队通过逐步扩大题型范围、提高任务难度，比较模型表现并调整推理方案。

### 3.1 最终选用的模型

最终选用的模型及部署配置见表 [2](#ref-tab-model_configuration)。

<a id="ref-tab-model_configuration"></a>

表 2：最终选用的模型

| **项目** | **内容** |
| --- | --- |
| 模型 | Qwen3.8-27B[2] |
| 部署权重 | [`bartowski/Qwen3.8-27B-GGUF`](https://modelscope.cn/models/bartowski/Qwen3.8-27B-GGUF)[3]，`Q4_K_M` |
| 版本 | revision：`7120fc91645e` |
| 实测显存峰值 | 22.13 GB |
| 上下文容量 | 32768 token |
| 输出额度 | Agent 动态分配；baseline 总输出上限 16384 token |
| 思考上限 | 16384 token |
| RoPE 外推 | 未配置 |

显存峰值来自命题的 set02、set03 Skill 开关对照测试，采用单请求、MTP draft=2 和 f16 KV，采样间隔为 50 ms。完整权重版本与校验信息见附录 [D.3](#ref-app-model_checksums)。

### 3.2 模型选型与测试迭代

早期选型以完成部署、验证基本RTL生成能力为主。开发中期主办方培训建议挑战更难的题目后，我们将选型重点转向复杂文字规格理解、时序与逻辑推理，以及后续自主微调的空间。各候选的主要取舍如下。

<a id="ref-tab-model_selection"></a>

表 3：候选模型与放弃原因

| **候选模型** | **部署方式** | **放弃原因** |
| --- | --- | --- |
| `areal-boba-2-14b-q8_0` | GGUF Q8_0 | 复杂逻辑与时序任务表现不足 |
| [`iCoder-27B`](https://huggingface.co/i-Coder/iCoder-27B/blob/main/README.md) | Q4_K_M | 难题表现偏弱，优先采用更新基座 |
| `Qwen3.5-9B` | API | 复杂任务需求提高，转向更大模型 |
| `Qwen3-14B` | FP8 | 复杂规格理解与时序推理不足 |
| `DeepCoder-14B-Preview` | GGUF Q8_0 | 复杂规格与高难度推理不足 |
| `SiliconMind-V1` | BF16、vLLM | 复杂任务表现未满足后续目标 |
| [`Qwen3-Coder-30B-A3B-Instruct`](https://huggingface.co/Qwen/Qwen3-Coder-30B-A3B-Instruct) | MoE，Q4_K_M | 复杂约束与多步逻辑推理不足 |
| `ERNIE-4.5-21B-A3B-Thinking` | MoE，Q4_K_M | 当时配置下未达到任务要求 |
| `ERNIE-4.5-21B-A3B-PT` | MoE，Q4_K_M | 功能通过率较低，Agent 未带来提升 |

完成候选筛选后，团队主要围绕 14B 和 27B 推进优化：先以 14B 验证 Skill 与反馈修复的增益，再根据困难任务中的表现转用 27B，并随题型范围和难度扩大，调整知识指导与时间预算。以下结合各阶段的测试记录说明这一变化。

**（1）小模型阶段：从增益优化到困难任务分析**

前期测试题集与 `dataset_spec-to-rtl` 的难度基本相当，14B 测试后期逐步加入更难的任务。图 [2](#ref-fig-model_iterations_small) 展示了小模型阶段的累计测试结果，Skill 开启组在前期有明显增益，但随着题集难度提高，增益逐渐减弱。

![](figure/model_iterations_9b14b.png)

图 2：小模型阶段的累计测试结果

<a id="ref-fig-model_iterations_small"></a>

由图 [2](#ref-fig-model_iterations_small) 可见，随着测试题集难度提高，14B 的累计得分率和 L3 通过率在后期逐渐趋稳，Skill 开启组的累计得分率以及L3通过率均低于关闭组。此前围绕知识指导和反馈修复开展的优化未能持续提高通过率，团队因此开始检查 Skill 是否引入无关指导，并进一步比较不同难度任务的表现，定位主要失分环节。

![](figure/model_levels_9b14b.png)

图 3：小模型阶段在不同难度与题集上的等级构成

<a id="ref-fig-model_levels_small"></a>

图 [3](#ref-fig-model_levels_small) 进一步显示，小模型在简单任务上已有较好的表现，困难任务却大量停留在 L1。14B Skill 开启组有 77.5% 的困难题记录集中在 L1，两组的困难题 L3 比例分别为 12.7% 和 15.8%。随着测试难度提高，复杂逻辑的功能正确性成为主要瓶颈。团队因此在调整 Skill 内容的同时改变模型选型，将重点从小模型增益转向基础生成能力，随后采用 27B。图中 $n$ 为有效测试记录数。因 API 断连、机器内存不足或目录创建失败等外部异常而未完成的测试，补测后取有效记录参与统计，以减少外部环境对结果的影响。

**（2）27B 阶段：扩展任务范围与优化求解耗时**

转用 27B 后，测试从 14B 后期题集扩展到难度更高、题型更丰富的自建题集 RTL Range。

![](figure/model_iterations_27b.png)

图 4：转用 Qwen3.8-27B 后的累计测试结果

<a id="ref-fig-model_iterations_27b"></a>

图 [4](#ref-fig-model_iterations_27b)中，换用更难的题目使累计指标下降，复杂功能实现成为这一阶段的主要挑战。后期 Skill 开启组取得更高得分，平均求解耗时也更长，知识指导的收益伴随着时间成本增加。团队因此将功能正确性与求解耗时共同作为后续优化依据。

![](figure/model_quality_latency_27b_heatmap.png)

图 5：部分 27B 测试记录在不同耗时阈值下的正确完成率

<a id="ref-fig-model_quality_latency_heatmap"></a>

图 [5](#ref-fig-model_quality_latency_heatmap)按题集来源和难度统计了 3370 条 27B 测试记录，其中 Skill 关闭组 1586 条、开启组 1784 条。每个色块表示在指定时间内完成且达到 L3 的记录占本组全部记录的比例， 末列为最终 L3 通过率。困难题在较长时间内仍持续产生正确结果，说明固定的较短调用时限会限制这类任务的求解。开发期间，官方在培训中将单题时限由 360 s 调整为 900 s，为复杂任务的推理、代码输出和反馈修复提供了更多时间。综合前期模型比较与上述测试结果，团队最终确定以 Qwen3.8-27B 为主力模型，将后续优化重点放在动态预算、Skill 拆分和反馈修复上，进一步提高困难任务的正确率与求解效率。

### 3.3 微调

团队开展了基于`Qwen/Qwen3.8-27B`的监督微调实验，于2026年10月27日从原始权重新建 LoRA，完成一轮1000条高难度 Spec-to-RTL 样本的 QLoRA 训练。主要配置见表 [4](#ref-tab-finetuning_configuration)，完整训练参数与追溯信息见附录 [D.1](#ref-app-finetuning_details)。

<a id="ref-tab-finetuning_configuration"></a>

表 4：QLoRA 微调主要配置

| **项目** | **内容** |
| --- | --- |
| 基座模型 | `Qwen/Qwen3.8-27B`原始权重，取自 ModelScope |
| 微调方式 | QLoRA 监督微调；4bit NF4 双重量化、BF16 计算， 仅更新 LoRA 参数 |
| LoRA 配置 | `r=16`、`alpha=16`、`dropout=0`、`bias=none` |
| 训练数据 | 团队自建高难度 Spec-to-RTL 变体题，1000 条、13 个题型 |
| 监督内容 | 设计推导、逐拍轨迹、算术核对及完整 RTL； 屏蔽题面和 padding，保留结束标记监督 |
| 训练规模 | 1 epoch，有效 batch 16，共 63 个优化器步 |
| 微调权重公开地址 | 待补充 |

**数据来源与划分：**训练数据为团队自建的高难度 Spec-to-RTL 变体题，题型与约束设计参考 VerilogEval、RTLLM 等公开资料。训练样本取自`train`分区，`valid`用于验证，set02 用于外部评测。完整题源、构造方法及追溯说明见附录 [D.1](#ref-app-finetuning_details)，文件校验信息见附录 [D.4](#ref-app-finetuning_artifacts)。

**当前采用情况：**团队已完成微调实验，但验证中未观察到明显提升，因此最终部署仍采用原始模型的 Q4_K_M 量化权重。微调版在 Transformers/NF4 环境单独验证，其结果与部署成绩分别记录。

### 3.4 推理栈

推理栈结构见图 [6](#ref-fig-inference_stack)，实际运行配置见表 [5](#ref-tab-inference_configuration)。

![](figure/model_selection/inference_stack.png)

图 6：比赛环境下的模型推理栈

<a id="ref-fig-inference_stack"></a>

<a id="ref-tab-inference_configuration"></a>

表 5：推理栈主要配置

| **项目** | **内容** |
| --- | --- |
| 推理后端 | llama.cpp ROCm，GGUF Q4_K_M |
| 版本 | `0.4.0-dev f114f91` |
| 关键启动参数 | 上下文 32768；f16 KV；Flash Attention；思考上限 16384；MTP=2 |
| 并发策略 | 模型请求串行、单推理槽；Vivado 判题可与下一题生成重叠 |

团队选择 llama.cpp ROCm，主要考虑现有 GGUF Q4_K_M 权重的部署可行性，以及与动态预算机制的衔接。该组合已在 AMD GPU 上完成实际运行，可在所设显存预算内提供32768 token 上下文，并支持请求级思考额度、流式输出和 MTP，满足 Fodex 多轮生成与反馈修复的需求。完整运行配置见附录 [D.2](#ref-app-inference_runtime)。

## 4 智能体设计

智能体负责组织模型调用、工具检查与多轮修复，在时间和上下文预算内保留候选并完成提交。其设计重点包括控制流、重试与回退、上下文管理及自我验证。

### 4.1 求解控制流

AutoChip 与 RTLFixer 等研究采用工具反馈辅助 RTL 生成与修复[6,7]。Fodex 的检查工具采用 Slang[8] 和 Vivado[9,10]。

Fodex 按照图 [1](#ref-fig-fodex_architecture)所示流程组织一次求解，由求解核心统一调度模型与检查工具。系统先整理题面和接口要求，结合相关 Skill 与经验构建上下文，再根据剩余预算调用模型生成 RTL。提取出的完整候选经去重、归档后进入检查流程；需要修复时，将对应源码与工具诊断送入下一轮处理。各阶段的操作与流向见表 [6](#ref-tab-solve_control_flow)。

<a id="ref-tab-solve_control_flow"></a>

表 6：求解阶段与控制流向

| **阶段** | **主要操作** | **后续流向** |
| --- | --- | --- |
| 输入准备 | 整理题面、接口与相关知识 | 构建生成上下文 |
| 模型生成 | 分配预算，调用模型生成代码 | 提取候选 RTL |
| 输出处理 | 检查完整性、去重并归档 | 工具检查或重试 |
| 工具检查 | Slang 静态检查与 Vivado 检查 | 修复或候选选择 |
| 反馈修复 | 根据源码与诊断修复代码 | 返回候选检查 |
| 结果提交 | 结合检查记录选择候选 | 写出 `solution.v` |

静态检查发现可修复错误时，直接进入修复；满足检查条件的候选继续调用 Vivado。修复通常由模型完成，部分声明错误先由确定性规则处理，修改后的候选重新接受检查。候选通过检查且无需进一步复核时结束循环；若命中特定告警，并且轮次和时间允许，则追加一次复核。达到轮次上限、剩余预算不足或不再满足重试与修复条件时，同样转入候选选择。系统根据已保存的源码及检查记录确定提交结果，没有可发布候选时输出空方案。

### 4.2 重试、预算与回退策略

**（1）重试与修复**：Fodex 将首次生成与后续修复限制在最多三轮内，各轮共用单题 900 s 的时间预算，并为结果发布预留 5 s。失败后的处理依据输出状态和工具诊断确定，见表 [7](#ref-tab-retry_policy)。代码修复沿用当前候选及其诊断，返回完整 RTL 后重新检查；模型调用异常则结束本次迭代，转入候选选择。

<a id="ref-tab-retry_policy"></a>

表 7：重试与修复策略

| **触发情况** | **处理方式** |
| --- | --- |
| 提取失败或输出不完整 | 满足重试条件时请求完整代码 |
| 可修复的代码错误 | 规则修复或模型修复后重新检查 |
| 修复候选重复 | 满足条件时追加一次重试 |
| 环境或许可证异常 | 满足条件时对原源码重试一次工具 |
| 检查通过但命中特定告警 | 预算允许时追加一次复核 |

提取重试、重复候选重试和告警复核均占用原有轮次；环境重试只重新调用工具，沿用原检查截止时间。输出因长度限制截断且未提取出代码草稿时停止生成；环境重试要求故障不包含候选代码错误或进程清理异常。

输出处理区分完整 RTL、残缺 RTL 草稿和未提取到 RTL 三种情况。回复中存在明确的思考结束标记时，从其后的最终答案中提取代码；恢复出的完整代码进入原有检查流程。残缺代码仅作为未经检查的草稿，在轮次和预算允许时，连同原题、接口及补全要求送入下一轮，要求返回整份实现，不直接提交草稿或将不同回复中的冲突代码拼接。未提取到 RTL 时，沿用前述格式重试与停止条件。

**（2）动态思考预算**：系统在每次模型调用前，根据剩余时间和实际输入长度重新计算思考额度。设 $T_r$ 为扣除发布预留后的剩余时间，$V_r$ 为检查预留时间，$v_r$ 为生成速率估计，$C$ 为上下文容量，$I_r$ 为按聊天模板计算并计入 128 token 安全余量的输入占用，则用于预算分配的生成量估计为

<a id="ref-eq-generation_estimate"></a>

$$
E_r=\max\!\left\{0,\min\!\left[\left\lfloor v_r\max(T_r-V_r,0)\right\rfloor,\ C-I_r\right]\right\}.
$$

当前配置 $C=32768$，检查预留取 71 s 与本次求解已观测到的最大检查耗时中的较大值。$v_r$ 初始取配置值 50 token/s，获得有效用量记录后，按累计输出 token 数与对应模型调用总耗时之比更新，输出计数包含思考内容。

为完整代码预留的输出额度 $O_r$ 为

<a id="ref-eq-code_output_reserve"></a>

$$
O_r=\begin{cases}
    8192, & \text{尚无待修复候选},\\
    \left\lceil1.25L_r+512\right\rceil, & \text{已有待修复候选},
  \end{cases}
$$

式 [2](#ref-eq-code_output_reserve)中的修复代码预留采用经验估算：在当前代码长度基础上增加 25% 的增长余量，再补充 512 token 的固定余量。开发阶段对完整求解流程中的模型修复前后候选进行配对统计，在源码哈希核验通过且能够计算长度变化的 491 次修复中，490 次修复后代码的 token 数未超过该预留，占 99.80%。这一统计用于确定代码输出预留，不代表修复正确率；预留值也不是实际代码输出的硬上限。

其中，$L_r$ 为待修复代码的 token 数。开启思考时，扣除代码预留后，计算候选思考额度：

<a id="ref-eq-thinking_allocation"></a>

$$
B_r=\min\!\left\{16384,\max(E_r-O_r,0)\right\}.
$$

1024 token 是开启思考时的调用门槛。当 $B_r<1024$ 时跳过本次模型调用，转入已有候选选择，不将额度强行提高到下限。后续调用还要求剩余时间足以覆盖代码输出、最低思考额度和工具检查。请求的总输出上限取 $C-I_r$，模型调用截止时间取工作截止时间，检查预留通过思考额度分配和调用前判断实现。这样可随剩余资源调整思考长度，并为完整代码输出保留空间。

图 [7](#ref-fig-dynamic_budget_rounds)展示实际测试中同一题目的三次模型调用。输入占用、代码预留和生成速率逐轮更新，思考额度依次调整为 16384、12552 和 4977 token。第一次修复受上下文剩余额度限制；第二次修复的输入占用虽减少，但剩余时间进一步缩短，思考额度随之降低。柱状部分表示调用前的预算构成，折线表示剩余工作时间，横轴下方标注各轮采用的生成速率估计。

![](figure/budget/fodex_dynamic_budget.png)

图 7：实际测试中同一题目的逐轮动态预算分配

<a id="ref-fig-dynamic_budget_rounds"></a>

**（3）候选回退**：系统保留各轮完整源码及其检查记录。已有通过完整检查的候选时优先保留该结果；否则，当前配置允许从归档候选中选择结果，依次比较是否通过静态检查且没有已知代码错误、连续通过的工具检查阶段数和候选生成顺序，条件相同时选择较新的候选。发布前核对源码与检查记录的一致性，并保存实际检查状态；没有可发布候选时输出空方案。

### 4.3 上下文管理

上下文管理需要在有限容量内组织与当前任务相关的信息[11]。Fodex 的上下文窗口由输入 Prompt、推理内容和代码输出共同占用。输入组装、工具日志处理与修复反馈的关系如图 [8](#ref-fig-fodex_context)所示。

![](figure/context/fodex_context.png)

图 8：Fodex 上下文管理与工具日志反馈流程

<a id="ref-fig-fodex_context"></a>

**（1）上下文组织与多轮保留**：Fodex 在每轮调用前重新构建上下文。首次生成以原始题面和明确接口为基础，加入按任务特征选择的 Skill 与设计经验；修复时加入当前完整源码、对应工具诊断及相关修复指导。源码在提示词中按物理行编号，诊断引用同一份代码的位置，便于模型定位。多轮修复仅补充最近一次修复的诊断、修改摘要和检查进展，较早的交互保存在运行归档中。历史诊断最多保留 600 个字符，修改摘要最多保留 1200 个字符，并在裁减时标记省略情况。

**（2）工具输出压缩与诊断回灌**：Vivado 原生消息包含严重程度、子系统和消息编号[12]。 系统通过程序解析 Slang 与 Vivado 输出，提取检查阶段、错误码、问题描述及源码位置，按问题分组后送入模型。重复说明合并展示，不同位置分别保留；关联附注随问题保留，重叠源码片段合并。修复输入已包含完整代码时，可直接引用行号，减少重复片段。预算不足时按组减少附加诊断，并提示省略情况。模型接收整理后的诊断，完整工具日志与各轮调用记录另行归档，供问题追溯和复现使用。

以历史候选 S1P084 为例，Vivado 对 7 个端口分别报告 ANSI 端口重复声明错误（`VRFC 10-9336`）。整理后的反馈分别保留各端口名称和源码行号，将相同的声明修改建议集中展示一次，并注明适用的问题，避免同一建议反复出现。

**（3）长度控制与信息裁减**：上下文构建同时检查字符数和 token 数，并结合第 4.2 节的代码输出预留确定输入容量。超出预算时，先减少重复源码片段、普通告警和被拒绝的回复，再移除可选历史摘要与知识指导，随后按需减少附加诊断和专项指导；告警复核时保留必要告警。主要信息的保留方式见表 [8](#ref-tab-context_retention)。原始题面、明确接口和当前完整源码保持不变，必要输入仍无法容纳时停止本次模型调用，转入候选选择。

<a id="ref-tab-context_retention"></a>

表 8：上下文信息保留方式

| **信息类型** | **保留方式** |
| --- | --- |
| 原始题面、接口与当前源码 | 完整保留 |
| 当前工具诊断 | 分组保留，按预算减少附加项 |
| 最近一次修复历史 | 限长摘要，超预算时省略 |
| 可选知识与普通告警 | 按相关性选择，按预算裁减 |
| 完整交互与工具日志 | 单独归档，不逐轮全部回灌 |

### 4.4 自我验证

**（1）静态检查与 Vivado 检查**：候选 RTL 先接受 Slang 静态检查，核对语法、模块结构与顶层接口，再调用 Vivado 执行编译、展开和综合检查。发现可修复错误时，将当前完整源码、工具诊断及相关修复指导纳入下一轮上下文，修复后的候选重新接受检查。

在 Slang 检查通过后，系统还结合题目中的明确要求执行范围受限的专项源码检查，补充语法、接口和综合检查难以发现的部分问题。例如，检查饱和加法在比较前是否丢失进位、完成脉冲是否对应规定的计数跳变，以及特定 FIFO 结构中的消费顺序是否与题意冲突。检查依据任务特征、源码作用域和赋值条件产生诊断，并将明确的代码问题送入已有修复流程；超出规则识别范围的写法，不仅凭未匹配到预设形式就判错。

**（2）自测台尝试与取舍**：开发过程中曾尝试由模型生成自测台，但实际测试中整体效果下降，因此最终方案移除该环节，将求解时间用于 RTL 生成、工具检查与反馈修复。

﻿

## 5 技能包与经验管理

<a id="ref-sec-skills_experience"></a>

技能包与经验为模型提供任务相关的设计指导和修复依据。其组织重点是细分知识、按需加载，并将测试中积累的经验经审查后用于后续求解。

### 5.1 技能清单与适用条件

<a id="ref-subsec-skill_inventory"></a>

### 5.2 技能与经验的提炼过程

<a id="ref-subsec-knowledge_extraction"></a>

### 5.3 有效性验证

<a id="ref-subsec-skill_validation"></a>

﻿

## 6 实测结果与分析

<a id="ref-sec-experimental_results"></a>

实验从题集得分、相对基线的增益、生成稳定性和求解耗时评价方案，并结合对照测试分析关键设计的作用。测试配置与统计范围随各项结果一并说明。

### 6.1 测试环境与实验设置

<a id="ref-subsec-experiment_setup"></a>

### 6.2 分级结果与基线对比

<a id="ref-subsec-full_baseline_comparison"></a>

### 6.3 生成稳定性

<a id="ref-subsec-generation_stability"></a>

### 6.4 求解耗时

<a id="ref-subsec-solving_time"></a>

### 6.5 结果分析

<a id="ref-subsec-design_effects"></a>

﻿

## 7 部署与复现

复现流程涵盖环境准备、模型部署、服务启动和任务运行，并通过自测核对输出与运行状态。相关版本、路径和依赖应与测试配置保持一致。

### 7.1 环境准备与构建

### 7.2 服务启动

### 7.3 单题与基线运行

### 7.4 自测与结果复现

### 7.5 已知环境依赖与限制

## 8 失败分析

<a id="ref-sec-failure_analysis"></a>

失败分析结合候选源码、工具诊断和重复测试记录，定位功能失配与求解波动的原因，并据此总结无效改进及方案边界。

### 8.1 求解不稳定与仍未通过的任务

<a id="ref-subsec-unsolved_task_types"></a>

<a id="ref-tab-failure_types"></a>

表 9：代表性失分任务与原因

| **题目类型** | **记录** | **卡在哪一级** | **题集来源** | **测试配置** | **原因判断** |
| --- | --- | --- | --- | --- | --- |
| 有符号预处理与排序 | S02/Prob099 | L0/L1/L3 | 自命题 | 云端/API，多版本，全量/单题 | 复合约束下的求解波动 |
| 标签事务管理 | S03/Prob117 | L1 | 自命题 | 云端，`11f599a`，全量 | 组合输出替代时钟脉冲 |
| 带暂停的帧发送 | S03/Prob119 | L1 | 自命题 | 云端，`11f599a`，全量 | 暂停阻断空闲请求 |
| 多通道加权仲裁 | S03/Prob075 | L1 | 自命题 | 云端，`11f599a`，全量 | 通道与权重映射错误 |
| 迭代平方根 | S03/Prob113 | L1 | 自命题 | 云端，`11f599a`，全量 | 迭代更新关系错误 |

**（1）Prob099复合约束下的求解不稳定**：题设需处理 6 路 11 位有符号数：逐路加上指定偏置，每路结果饱和到 $[-1024,1023]$；随后按有符号值升序排序，相等值保持原始通道索引顺序，同时输出排序结果和原始索引。结果进入四级流水线，在接收后的第 3 个使能时钟沿输出；无效输入插入空泡，关闭使能时冻结流水线，复位或清空操作不受使能限制。完整题面见[C.3](#ref-app-prob099_prompt) Prob099 完整题面。

该题的约束相互关联：偏置和饱和决定待排序数值，排序时还要同步保留原始索引，流水线则决定结果在哪个时钟沿输出。一次 API 测试将有符号输入零扩展后参与偏置运算，把负数解释成正数，后续饱和与排序也随之偏离题意。语法修复后，这一数值错误仍被保留，779 个采样中有 697 处失配，最终为 L1。另一次离线测试的两次调用均未形成完整候选，格式重试持续消耗预算，最终因剩余时间不足停止调用，空提交为 L0。多次测试中也曾出现 L3，但后续重测再次出现长思考和上述失败。该题的波动同时体现在能否输出完整代码，以及完整代码能否同时满足多项功能约束。

**（2）Prob117将接收条件误作接收脉冲**：题目要求在时钟沿接收请求，并输出单周期 `accepted` 脉冲。候选代码直接用使能、请求有效和空闲槽位等组合条件驱动 `accepted`，将“当前可以接收”当成“本拍已经接收”。因此，请求输入在时钟沿前变化时，该输出就会提前拉高；检查记录在第 2 个采样的时钟沿前发现预期为 0、实际为 1。错误来自事件发生时刻的实现偏差，修复时需要将接收判定留在组合逻辑中，再由时钟沿更新脉冲输出。

**（3）Prob119将暂停条件扩大到空闲状态**：题目规定 `pause` 只冻结正在发送的帧；空闲时收到 `start`，即使暂停也应接收请求。候选代码先判断 `pause`，再进入空闲或忙碌分支，使暂停时整个模块都跳过业务处理。当空闲、暂停和启动同时出现时，代码不会锁存输入，也不会拉高 `busy` 与 `accepted`。检查在第 948 个采样发现 `busy` 预期为 1、实际为 0。暂停逻辑本身存在，但被放在了过大的控制范围内，应将其限制在忙碌发送分支。

**（4）Prob075混淆物理通道与扫描槽位**：题目的扫描顺序为通道 2、3、1、0，而权重按物理通道给出，依次为 3、2、2、3。因此，按扫描槽位排列的权重应为 2、3、2、3。候选代码完成了槽位到通道的转换，却将原始权重数组直接用于槽位，复位时也把首槽额度设为 3。连续非空时，通道 2 会多获得一次服务，通道 3 的额度则少一次，后续游标和出队顺序随之偏离。检查在第 129 个采样发现 `dout` 预期为 `01`、实际为 `05`。根本问题是编号体系未统一，权重选择与初始额度都需要跟随槽位到通道的映射。

**（5）Prob113混用候选平方与剩余量**：题目要求输出被开方数的向上取整平方根，同时按向下取整平方根计算余数。候选代码逐位尝试根，每次却把完整候选根的平方与已经扣减的余量比较，并再次扣除该平方，造成重复扣减。例如，被开方数为 12 时，接受候选根 2 后余量变为 8，随后候选根 3 的平方为 9，被错误拒绝，最终输出 3；正确的根输出应为 4，余数应为 3。若采用逐位试探法，应始终与原始被开方数比较，最后根据向下取整根计算余数。该错误在 1616 个采样中造成 1387 处失配。相关运行过程见[C.2](#ref-app-failed_runs) 失败案例。

### 8.2 尝试过但无效的改进

<a id="ref-subsec-ineffective_improvements"></a>

开发过程中尝试了补充检查、扩大知识内容和增强模型等方法，详细情况见表 [10](#ref-tab-ineffective_improvements)。

<a id="ref-tab-ineffective_improvements"></a>

表 10：未达预期的尝试与取舍依据

| **尝试的做法** | **预期效果** | **实际结果** | **原因判断** |
| --- | --- | --- | --- |
| 额外接入 linter | 补充错误诊断 | 增加耗时后移除 | 检查重叠与启动开销 |
| 模型生成自测台 | 提供功能反馈 | 整体效果下降 | 自测台错误、漏测或误判 |
| 扩大专项 Skill 包 | 覆盖更多问题 | 部分测试表现下降 | 无关指导随包加载 |
| 放宽思考额度 | 增强复杂推理 | 首轮调用过长 | 挤压后续输出与修复时间 |
| 大量提炼候选经验 | 积累有效知识 | 验证耗时，有效条目少 | 需逐条对照并核验作用 |
| 27B 模型微调 | 提高复杂题能力 | 尚无明显提升 | 算力缺乏、训练与验证投入受限 |

**（1）检查与知识扩展的取舍**：Vivado 内置 linter 最初被接成独立阶段，牵动路由、反馈和 Skill 拼接，且同样需要启动 Vivado。改为与原有检查并行后，实测收益仍未抵消额外耗时，最终移除。模型自测台存在错误、漏测或误判，未提供有效功能反馈，也被舍弃。专项 Skill 则由大包转向细分和按需加载，减少命中包中无关内容的干扰。

**（2）思考额度的取舍**：动态预算早期试跑中，072 批次 Prob002 前两次思考额度分别为 20488 和 16544 token，对应模型调用约 435.52 秒和 354.55 秒，第三次调用已无法分配思考额度。后续将思考上限收敛到 16384 token，并结合正文与检查预留动态调整。

**（3）经验提炼的验证成本**：每条候选需冻结独立快照，准备原题、变式与反例，核验题集后再进行模型对照。部分候选未带来提升，部分分数变化对应的代码修正与经验内容不一致，还需人工回溯。日常测试使用 API，断连、余额不足和网络波动又增加了恢复与补测成本。大量候选经过筛选和测试后，仅少量形成可晋升的有效经验。

### 8.3 方案的边界

<a id="ref-subsec-solution_boundaries"></a>

Fodex 的运行依赖知识匹配、有效反馈、上下文容量和推理资源。表 [11](#ref-tab-solution_boundaries)列出条件变化时首先受影响的环节及可能后果。

<a id="ref-tab-solution_boundaries"></a>

表 11：条件变化与方案受影响的环节

| **触发条件** | **首先受影响的环节** | **可能后果** |
| --- | --- | --- |
| 题型超出已有知识覆盖 | 知识匹配与模型生成 | 指导缺失或遗漏行为要求 |
| 语义错误未触发修复条件 | 诊断复核与修复路由 | 带错候选通过检查后提交 |
| 题面及候选源码显著变长 | 上下文组织 | 可选指导被裁减或调用停止 |
| 模型生成变慢或思考增长 | 模型调用与预算分配 | 后续检查和修复时间减少 |
| 更换模型但沿用原配置 | 输入计数与请求构建 | 计数失准或接口参数不匹配 |
| 显存不足以容纳权重和缓存 | 推理服务加载与运行 | 加载失败或需缩减上下文 |

修复主要由 error 驱动，warning 复核限定为六类 Slang 诊断，并受剩余轮次、时间和每题一次复核的限制。未进入修复的语义问题可能随候选保留。Skill 与经验的适用条件及加载粒度，则决定新题能否取得相关指导。

Prob099 体现了时间边界：一次 API 测试首轮调用约 439 秒，整题求解约 828 秒；云端也曾因输出提取失败而重复调用，最终停止于预算不足。首轮生成与格式重试持续占用时间后，留给工具检查和有效修复的空间随之减少。

## 9 创新点总结

<a id="ref-sec-innovation"></a>

Fodex 以有限时间内生成完整、正确的 RTL 为目标。针对测试中出现的长思考、功能失配、无关指导和空提交等问题，团队从预算分配、专项检查、反馈修复、Skill 加载和候选管理五个方面改进求解流程，形成以下设计。

187END **（1）面向完整 RTL 输出的动态预算**：Fodex 将思考、代码输出和工具检查纳入同一时间预算。每轮根据剩余时间、实际输入长度和当前代码长度计算思考额度，并利用已完成调用的用量和耗时更新生成速率估计。代码输出预留与检查预留共同约束思考额度，模型实际执行时限与预算估计分别处理，使后续修复随剩余资源调整。

（第六章补入：同配置下动态预算与固定预算的完整输出率、题集得分和单题耗时。

188END **（2）结合题目要求与源码结构的专项检查**：在 Slang 静态检查与 Vivado 检查之间，根据题目中的明确要求执行专项语义检查，覆盖饱和运算上界、同拍更新、完成脉冲、FIFO 消费顺序和重试限值等问题。检查结合任务特征、作用域和赋值条件定位源码中的具体冲突，将反馈纳入已有修复流程，补充语法、接口和综合检查。

（第六章补入：专项检查发现的问题数、修复后等级变化，以及合法替代写法的检查结果。

189END **（3）诊断、源码与经验联合反馈的分层修复**：修复上下文将工具诊断、当前完整源码及相关错误经验对应组织，合并重复说明并保留各处源码位置；按上下文预算裁减时，同步更新问题引用与经验关联。对满足条件的声明错误先执行确定性修复，其余错误交由模型修复，修改后的候选重新接受检查。该设计将问题定位、修复指导和代码修改衔接到同一候选上。 （ 第六章补入：反馈组织改动前后的修复成功率、输入 token 数，以及确定性修复的调用次数与耗时。

190END **（4）按任务结构选择并跨轮复用的分层 Skill**：Skill 将模型执行内容与维护资料分开，按题目中的明确特征选择通用指导、时序基础和专项知识。专项选择优先匹配具体任务结构，最多加载两个专项包，并在同一候选的修复中复用，避免生成与修复分别维护重复规则。知识加载同时受上下文预算约束，减少无关指导占用输入空间。

）第六章补入：Skill 关闭、原有大包与拆分加载的同配置对照，包括题集得分和输入 token 数。

191END **（5）候选保留与经验提炼相衔接的结果管理**：各轮候选源码、父子关系和检查记录通过哈希关联，修复失败、预算不足或中断时，依据已有检查记录选择完整候选。结果发布后，分别提取设计经验与错误经验候选，经审查和晋升后形成新的知识快照，供后续任务检索。单次求解使用固定快照，将本题的候选保留与后续任务的经验复用衔接起来。 ） 第六章补入：回退保留有效结果的题数、经验启用前后的题集得分，以及对应运行记录。

## 10 Trylo 平台与 FPGA 工程扩展

<a id="ref-sec-trylo_extension"></a>

在赛题求解能力的基础上，团队进一步探索 Fodex 与自研智能体工作台 Trylo 的联动，推动其向实际 FPGA 工程应用扩展。

### 10.1 平台定位与开发背景

<a id="ref-subsec-trylo_background"></a>

比赛期间，团队同步开发了通用智能体工作台 Trylo，在统一界面中组织任务交互、工具调用与执行结果，支持代码编写及多步骤任务处理。图 [9](#ref-fig-trylo_platform)展示其官网发布页面与本机桌面工作台，平台介绍与桌面版下载见[Trylo 官网](https://trylocode.me/download/desktop/)，源码见项目仓库[15]。目前，团队已打通 Trylo 对本机 Fodex 的调用，由独立运行的 Fodex 完成 RTL 生成、检查与反馈修复，为后续将 FPGA 专项求解能力集成到工作台提供基础。

![](figure/trylo/trylo_website_matched.png)

图 9a：官网发布页面

<a id="ref-fig-trylo_website"></a>

![](figure/trylo/trylo_app_interface.png)

图 9b：Trylo 工作台

<a id="ref-fig-trylo_desktop"></a>

图 9：Trylo 官网发布页面与本机桌面工作台

<a id="ref-fig-trylo_platform"></a>

### 10.2 Trylo 接入 Fodex 的实现与运行流程

<a id="ref-subsec-trylo_local_workflow"></a>

Trylo 通过 MCP 连接层接入 Fodex，将用户输入的完整 RTL 题面传递给本机运行的 Fodex，并在聊天界面展示任务状态与返回结果。图 [10](#ref-fig-trylo_workflow)以 0–999 计数器为例展示这一流程：用户输入模块接口、计数范围和复位要求后，Trylo 调用 `fodex_submit` 提交任务，通过 `fodex_status` 获取执行状态；Fodex 负责 RTL 生成与工具检查，Trylo 接收并展示返回的 Verilog 代码及检查结果。该流程将题面输入、任务调用和代码查看集中到同一交互界面，用户可直接通过自然语言发起 RTL 求解任务。

![](figure/trylo/workflow/input.png)

图 10a：题面输入与任务提交

<a id="ref-fig-trylo_workflow_input"></a>

![](figure/trylo/workflow/connect.png)

图 10b：连接与调用 Fodex

<a id="ref-fig-trylo_workflow_status"></a>

![](figure/trylo/workflow/output.png)

图 10c：RTL 结果展示

<a id="ref-fig-trylo_workflow_output"></a>

![](figure/trylo/workflow/output2.png)

图 10d：检查状态与结果归档

<a id="ref-fig-trylo_workflow_archive"></a>

图 10：Trylo 接入 Fodex 的任务运行过程

<a id="ref-fig-trylo_workflow"></a>

### 10.3 面向 FPGA 的一站式开发工作流

<a id="ref-subsec-trylo_fpga_workflow"></a>

后续计划将 Fodex 封装为 Trylo 的 FPGA 专项插件，以 Trylo 为可视化交互平台，结合 AMD ROSS 探索领域知识与工具能力的复用，逐步衔接 RTL 编写、工程配置、仿真、综合、布局布线、时序分析、比特流生成及开发板烧录。用户可在同一工作台发起任务、查看执行进度与诊断信息，并根据工具反馈修改设计，减少跨工具切换、重复配置和人工整理日志的负担，使当前面向赛题的 RTL 求解流程进一步服务于实际 FPGA 开发。

## 11 结论与展望

Fodex 已形成由模型生成、工具检查、反馈修复和候选提交组成的求解流程。后续将结合测试中发现的问题，继续改进复杂任务的正确性与求解效率，并将现有能力扩展到 FPGA 开发工具中。

### 11.1 达成度

Fodex 围绕完整求解流程、工具检查、资源分配与知识复用开展设计，主要目标的达成情况见表 [12](#ref-tab-goal_completion)。

<a id="ref-tab-goal_completion"></a>

表 12：项目目标与达成情况

| **项目目标** | **达成情况** | **具体说明** |
| --- | --- | --- |
| 完整求解流程与模块架构 | 已完成 | 打通输入、生成、检查、修复与提交 |
| Slang 与 Vivado 工具对接 | 已完成 | 接入静态检查与编译、展开、综合检查 |
| 动态思考预算 | 已完成 | 协调剩余时间、代码输出与检查预留 |
| 上下文与修复反馈组织 | 已完成 | 保留题面与完整源码，整理诊断及指导 |
| 候选保留与回退 | 已完成 | 保存各轮候选，依据检查记录选择结果 |
| 过程记录与问题追溯 | 已完成 | 归档模型调用、源码、诊断与选择依据 |
| Skill 完善与细分 | 部分完成 | 已按需加载，专项内容与选择仍需完善 |
| 经验积累与晋升 | 部分完成 | 已实现提炼与复用，覆盖与效果仍需改进 |
| 27B 模型微调 | 未达预期 | 已投入较长时间训练，尚无明显提升 |
| Trylo 与 Fodex 联动 | 本机已打通 | Trylo 调用本机 Fodex，后者作为独立程序运行 |

### 11.2 后续改进方向

**（1）将 Fodex 集成为 Trylo 内置插件**：受开发时间限制，目前已完成 Trylo 对本机 Fodex 的调用，插件化集成尚待完善。后续计划将 Fodex 封装为 Trylo 内置的 FPGA 专项插件，统一配置入口、任务进度和结果展示，减少用户手动部署与连接的操作。结合第 [10.3](#ref-subsec-trylo_fpga_workflow)节提出的扩展方向，参考 AMD ROSS[13]，逐步衔接 Vivado 工程配置、仿真、综合、实现及开发板烧录，以 Trylo 为可视化平台形成一站式 FPGA 开发工作流。

**（2）围绕真实错误改进微调与 Skill**：针对微调尚无明显提升、Skill 仍需完善的问题，结合已有测试记录整理首次生成错误、工具诊断和成功修复过程，改进训练样本的质量与任务匹配。继续细分专项知识，完善适用条件与选择规则，并使用固定题集对照训练前后和 Skill 拆分前后的功能正确率与耗时。

**（3）扩展时序优化与工程经验复用**：针对时序收敛需要反复分析关键路径和执行实现的问题[14]，后续将工具反馈扩展到约束检查、布局布线、时序与资源报告，结合关键路径、扇出和资源占用提出修改，并通过重新验证比较效果。同步积累接口集成、约束配置和板级调试经验，记录器件、工具版本和适用条件，经审查与晋升后供后续工程检索，逐步扩展 Trylo 的 FPGA 工程支持范围。

## 12 大模型协作记录

大模型参与了方案讨论、代码实现、测试与资料整理。协作记录说明所用工具、设计来源及建议的采纳过程，并交代队伍如何核对和验证结果。

### 12.1 所用模型与工具

队伍使用商用大模型辅助方案讨论、代码实现、测试执行和资料整理，具体分工见表 [13](#ref-tab-collaboration_tools)。开发所用模型与 Fodex 的 RTL 求解模型分别配置。

<a id="ref-tab-collaboration_tools"></a>

表 13：开发过程中所用模型与工具

| **模型／工具** | **版本** | **使用环节** |
| --- | --- | --- |
| ChatGPT/Codex | GPT-6.1-sol | 执行测试工作流与整理结果 |
| ChatGPT/Codex | GPT-6-astra | 方案讨论与部分代码修改 |
| ChatGPT/Codex | GPT-5.6-sol | 快速咨询与日常问题解答 |
| 豆包 | 手机 App 免费版 | 工具安装与专业概念学习 |
| DeepSeek | 手机 App 免费版 | 工具安装与专业概念学习 |
| Slang（pyslang） | 12.0.0 | 静态检查与诊断核对 |
| Vivado | 2026.1 | 编译、展开、仿真与综合检查 |

### 12.2 设计创新点的来源

第[九、](#ref-sec-innovation)章“创新点总结”中的五项设计由队伍结合测试问题提出，并借助大模型细化实现。以下沿用前文名称，分别说明其形成过程。

**（1）面向完整 RTL 输出的动态预算**：队伍以有限时间内取得更高得分为目标，提出统筹思考、正文生成与工具检查的预算方案。根据多轮测试中的生成长度、耗时和候选质量调整分配方法与上限，大模型辅助代码实现和软件检查。

**（2）结合题目要求与源码结构的专项检查**：队伍分析测试中反复出现的 RTL 错误，提出针对具体问题增加检查的需求。大模型辅助实现检查规则和测试用例，队伍核对触发条件及其对实际解题的影响。

**（3）诊断、源码与经验联合反馈的分层修复**：Slang 与 Vivado 反馈层的职责和修复流程由队伍把控。队伍结合诊断、候选代码及修复记录，与大模型讨论反馈分组、源码关联和提示词组织，再通过软件检查与实际题目测试完善实现。

**（4）按任务结构选择并跨轮复用的分层 Skill**：队伍在测试中发现，开启 Skill 后的效果有时低于关闭组。回溯记录与实际输入后，发现专项包包含较多无关指导，因而提出细分内容、按任务选择的方案，由大模型辅助修改与检查。

**（5）候选保留与经验提炼相衔接的结果管理**：候选保留与回退源于队伍在测试中发现的空提交问题。经验积累沿用队员已有的方法，由队伍设计测试后提炼和归档候选经验的工作流，大模型辅助整理来源、分析修复过程并实现相关功能；正式晋升由队伍结合代码和验证结果决定。

### 12.3 大模型给出的正确建议

**（1）辅助查找与理解工具**：项目初期，队伍借助大模型查找适合 RTL 检查的工具并了解其用法，Slang 是其中被采纳的工具。队伍评估工具能力并讨论接入方式后，将其用于静态检查，具体职责与反馈流程由队伍确定。

**（2）辅助实现与问题检查**：在明确需求和修改范围后，大模型辅助编写局部代码、调整提示词和执行软件测试，检查异常分支及模块衔接问题。候选经验的整理与晋升方案也通过人机讨论细化，再结合原始代码、修复记录和对照测试作出判断。

**（3）将重复操作固化为工作流**：队伍将已有的测试操作、分析方式和归档要求写入开发规范与 Skill，由大模型辅助实现脚本并按流程执行。测试时指定题集、串行或并发方式及启动间隔，通过本机剪贴板提供 API 凭据后，即可启动测试并整理报告，减少重复配置和人工归档操作。技术报告沿用队员积累的论文模板；视频脚本和创意由队员完成，大模型主要辅助将设计转化为 LaTeX 或 Remotion 代码。

### 12.4 大模型给出的错误建议

**（1）额外 linter 检查增加流程与耗时**：接入 Vivado 内置 linter 时，大模型最初将其置于 Slang 与 Vivado 检查之间，新增独立检查阶段，牵动路由、反馈拼接、Skill 指导及警告复核。接入前未充分了解其运行方式，调整过程中才确认该检查也需要启动 Vivado。队伍随后提出将其作为补充，与原有 Vivado 检查并行执行；实测仍未见明显增益，且增加耗时，最终移除额外 linter 检查。

**（2）上下文窗口图示遗漏输出占用**：绘制上下文窗口示意图时，大模型将窗口仅表示为输入 prompt，遗漏 reasoning 和最终 output 的占用，未准确表达项目的预算分配。负责该模块的队员依据既定设计审图，发现并指出遗漏，要求按输入、思考和最终输出的关系修正图示。

### 12.5 验证与判别

**（1）开发与测试工作流规范**：队伍分别组织开发、求解和测试分析流程。开发智能体依据项目的 `AGENTS.md` 与 `.agents/skills/` 执行代码修改、软件检查和 Git 协作；Fodex 负责 RTL 生成、检查、反馈修复与结果提交；dataset 中的规范、Skill 和脚本交由商用智能体执行，完成测试、分析和归档。日常开发采用 API 测试，官方镜像发布、云资源开放后结合云端测试开展验证。队伍在使用中及时补齐遗漏，使重复操作形成统一流程，如图 [11](#ref-fig-ai_development_workflow)所示。

![](figure/engineering/fodex_engineering_workflow.png)

图 11：Fodex 开发协作与测试工作流

<a id="ref-fig-ai_development_workflow"></a>

**（2）人工审查与分支对照**：队伍在开工前明确职责，各自在分支开发，涉及关联模块时及时对接。大模型修改后先由队员审查需求、代码和模块边界，再进行软件测试与商用 API 实际题目测试。存在不同方案时，借助 Git 分支和 GitHub 协作保留实现，通过对照得分、错误记录和耗时决定保留、调整或回退。

**（3）过程记录与结果追溯**：每次测试保存配置、源码身份、模型请求与响应、各轮候选、工具反馈及逐题评分，并整理为得分情况、Agent 错误记录和工程改进建议三份报告。队伍结合报告与原始记录定位问题，审查候选经验的适用条件和实际修正，再决定是否晋升。例如，经验对照中曾出现得分提高但代码修正与所加经验不对应的情况，复查后撤下晋升判断，继续验证。

大模型承担实现、执行和整理工作，队伍负责需求、关键设计与验收。复杂任务按模块和修改范围拆分，通过逐步审查与测试完成整合。

## 参考文献

[1] Vickyiii. rtlagent2026：比赛说明、接口契约与评分规则\[EB/OL\]. 2026. \[2026-10-27\]. <https://gitee.com/Vickyiii/rtlagent2026>.

[2] Qwen Team. Qwen3.8-27B Model Card\[EB/OL\]. 2026. \[2026-10-27\]. <https://huggingface.co/Qwen/Qwen3.8-27B>.

[3] bartowski. Qwen3.8-27B-GGUF\[EB/OL\]. \[2026-10-27\]. <https://modelscope.cn/models/bartowski/Qwen3.8-27B-GGUF>.

[4] ggml-org. llama.cpp: LLM inference in C/C++\[EB/OL\]. \[2026-10-27\]. <https://github.com/ggml-org/llama.cpp>.

[5] ggml-org. llama.cpp Build Guide\[EB/OL\]. \[2026-10-27\]. <https://github.com/ggml-org/llama.cpp/blob/master/docs/build.md>.

[6] THAKUR S, BLOCKLOVE J, PEARCE H, et al. AutoChip: Automating HDL Generation Using LLM Feedback\[EB/OL\]. (2023-11-08)\[2026-10-27\]. <https://arxiv.org/abs/2311.04887>.

[7] TSAI Y D, LIU M, REN H. RTLFixer: Automatically Fixing RTL Syntax Errors with Large Language Models\[EB/OL\]. (2023-11-28)\[2026-10-27\]. <https://arxiv.org/abs/2311.16543>.

[8] Mike Popoloski. slang User Manual\[EB/OL\]. \[2026-10-27\]. <https://www.sv-lang.com/user-manual.html>.

[9] AMD. Vivado Design Suite User Guide: Logic Simulation (UG900), 2026.1\[EB/OL\]. 2026. \[2026-10-27\]. <https://docs.amd.com/r/en-US/ug900-vivado-logic-simulation>.

[10] AMD. Vivado Design Suite User Guide: Synthesis (UG901), 2026.1\[EB/OL\]. 2026. \[2026-10-27\]. <https://docs.amd.com/r/en-US/ug901-vivado-synthesis>.

[11] Anthropic. Effective context engineering for AI agents\[EB/OL\]. 2025. \[2026-10-27\]. <https://www.anthropic.com/research/effective-context-engineering-for-ai-agents>.

[12] AMD. Vivado Design Suite Tcl Command Reference Guide (UG835): Errors, Warnings, Critical Warnings, and Info Messages\[EB/OL\]. 2026. \[2026-10-27\]. <https://docs.amd.com/r/en-US/ug835-vivado-tcl-commands/Errors-Warnings-Critical-Warnings-and-Info-Messages>.

[13] AMD. AMD Brings the Power of Agentic AI to Embedded Design and Development Cycle\[EB/OL\]. (2026-09-30)\[2026-10-27\]. <https://newsroom.amd.com/news/amd-ross-agentic-ai-embedded-design-development/>.

[14] AMD. Meeting Fmax Targets\[EB/OL\]. \[2026-10-27\]. <https://www.amd.com/en/products/software/adaptive-socs-and-fpgas/vivado/fmax-targets.html>.

[15] ylz92871-dotcom. Trylo：通用智能体工作台\[CP/OL\]. \[2026-10-28\]. <https://github.com/ylz92871-dotcom/trylo>.

## 附录 A 关键算法与代码

<a id="ref-app-key_code"></a>

本附录给出阶段路由、预算控制与 Skill 加载的实现片段，行号对应源文件。

### A.1 阶段路由与修复闭环

**（1）阶段与 Skill 的对应关系**：代码 [A.1](#ref-lst-stage_routes)定义各阶段的 Skill、执行主体和跳转关系。静态检查通过后进入 Vivado 检查，失败后进入错误经验检索与修复，修复后的候选重新接受静态检查。

<a id="ref-lst-stage_routes"></a>

代码 A.1：生成、检查、修复与候选选择的阶段路由（来源：`agent/solver/routing.py`）

源文件起始行：43。

```python
"candidate_generation": StageRoute(
    "rtl-candidate-generation", "model", "status", {"generated": "static_check"}),
"static_check": StageRoute(
    "rtl-static-check", "host", "status",
    {"passed": "vivado_verification", "failed": "error_memory_retrieval"}),
"vivado_verification": StageRoute(
    "rtl-vivado-verification", "host", "outcome",
    {"passed": "candidate_selection", "failed": "error_memory_retrieval"}),
"error_memory_retrieval": StageRoute(
    "rtl-error-memory-retrieval", "host", "status",
    {"matched": "candidate_repair", "empty": "candidate_repair"}),
"candidate_repair": StageRoute(
    "rtl-candidate-repair", "model", "status", {"repaired": "static_check"}),
"candidate_selection": StageRoute(
    "rtl-candidate-selection", "host", "status",
    {"published": "experience_extraction", "published_empty": "complete"},
    fallback="complete"),
```

**（2）修复条件判断**：代码 [A.2](#ref-lst-repair_gate)根据错误归属、可修复性、剩余轮次和时间决定是否继续修复。检查通过后的指定警告复核同样受轮次与时间限制。

<a id="ref-lst-repair_gate"></a>

代码 A.2：修复条件判断（来源：`agent/solver/routing.py`）

源文件起始行：70。

```python
def can_repair(observation: dict, *, round_number: int, round_limit: int,
               remaining_s: float) -> bool:
    """Apply the existing code-error, attempt and time gates together."""
    cause = observation.get("cause", {})
    if (observation.get("outcome") == "passed"
            and observation.get("warning_review_codes")):
        return round_number < round_limit and remaining_s > 0
    return bool(observation.get("outcome", observation.get("status")) == "failed"
                and cause.get("owner") == "candidate"
                and cause.get("actionable") and cause.get("retryable")
                and round_number < round_limit and remaining_s > 0)
```

**（3）路由结果的实际执行**：代码 [A.3](#ref-lst-route_execution)执行静态检查后的路由：修复分支保存父候选与诊断，按需检索错误经验后进入下一轮；候选选择分支结束循环。

<a id="ref-lst-route_execution"></a>

代码 A.3：静态检查结果驱动的执行分支（来源：`agent/solver/runtime.py`）

源文件起始行：1190。

```python
if static_next != "vivado_verification":
    feedback = "\n".join(gate["summary"] for gate in observation["gates"]
                         if gate["status"] != "passed")
    if static_next == "candidate_repair":
        parent_attempt = attempt
        repair_observation = observation
        continue
    if static_next == "error_memory_retrieval":
        use_stage(static_next)
        current_guidance = self._retrieve_error_guidance(
            observation, attempt=attempt, problem=problem, catalog=catalog,
            snapshot=snapshot, state=state, archive=archive,
            persist_state=persist_state)
        parent_attempt = attempt
        repair_observation = observation
        continue
    stop = "static_" + observation["status"]
    break
```

### A.2 受预算约束的修复执行

**（1）候选与反馈的一致性**：代码 [A.4](#ref-lst-repair_identity)核对候选标识、源码哈希和诊断引用，再从归档读取对应源码，建立本轮修复的输入。

<a id="ref-lst-repair_identity"></a>

代码 A.4：修复候选与反馈来源核对（来源：`agent/solver/runtime.py`）

源文件起始行：713。

```python
parent_record = archive.summary["attempts"][parent_attempt - 1]
if (repair_observation.get("attempt_id") != parent_record["attempt_id"]
        or repair_observation.get("candidate_hash") != "sha256:" + parent_record["candidate_hash"]
        or (self.skills_enabled and not repair_observation.get("warning_review_codes") and (
            current_guidance.get("attempt_id") != parent_record["attempt_id"]
            or current_guidance.get("observation_ref") != repair_observation.get("archive_ref")))):
    raise ValueError("Repair handoff does not identify the failed candidate")
archive.validate_stage_evidence(parent_attempt,
                                require_verification=parent_attempt in observations)
candidate = archive.attempt_path(parent_attempt).read_bytes().decode("utf-8")
```

**（2）修复启动的时间条件**：代码 [A.5](#ref-lst-repair_time)按累计生成量与调用耗时更新生成速率，估算正文、最低思考额度和检查所需时间。剩余时间不足时停止新调用，转入候选选择。

<a id="ref-lst-repair_time"></a>

代码 A.5：修复启动前的时间判断（来源：`agent/solver/runtime.py`）

源文件起始行：888。

```python
generation_rate = (measured_tokens / measured_seconds if measured_seconds
                   else self.limits.decode_tokens_per_s)
if self.limits.dynamic_budget and model_calls:
    output_seconds = output_reserve / generation_rate
    thinking_seconds = (0 if getattr(self.model, 'enable_thinking', None) is False
                        else self.limits.min_thinking_budget_tokens / generation_rate)
    required_seconds = (self.limits.prefill_allowance_s + output_seconds
                        + thinking_seconds + verification_reserve)
    # remaining() already excludes the final publication reserve.
    if actual_timeout < required_seconds:
        stop = 'repair_budget_exhausted'
        events.emit('llm', 'skipped', round=round_number, stage=stage_name,
                    reason=stop, remaining_s=actual_timeout,
                    output_estimate_s=output_seconds,
                    verification_reserve_s=verification_reserve,
                    required_s=required_seconds)
        break
```

**（3）思考额度分配**：代码 [A.6](#ref-lst-thinking_budget)从时间与上下文允许的生成额度中扣除正文预留，将思考额度限制在 16384 token 以内，低于设定下限时停止调用。关闭思考时省略该额度。`estimated_tokens` 用于预算分配，请求的 `max_tokens` 按剩余上下文容量设置。

<a id="ref-lst-thinking_budget"></a>

代码 A.6：思考额度分配与下限判断（来源：`agent/solver/runtime.py`）

源文件起始行：918。

```python
if self.limits.dynamic_budget:
    thinking_budget = (None if getattr(self.model, 'enable_thinking', None) is False
                       else min(max(estimated_tokens - output_reserve, 0), 16384))
    if (thinking_budget is not None
            and thinking_budget < self.limits.min_thinking_budget_tokens):
        stop = 'thinking_budget_insufficient'
        events.emit('llm', 'skipped', round=round_number, stage=stage_name,
                    reason=stop, thinking_budget=thinking_budget,
                    min_thinking_budget_tokens=self.limits.min_thinking_budget_tokens)
        break
```

### A.3 Skill 按需加载与修复复用

程序按阶段加载 Skill，并记录文件身份和调用阶段。生成与修复使用模型指令，维护说明单独保存；专项知识统一由生成 Skill 提供，沿候选链复用。

**（1）专项知识的选择**：代码 [A.7](#ref-lst-skill_selection)按任务特征匹配专项包，优先具体任务结构，再按匹配特征数量和固定顺序排序，最多选择两个专项包。适用的时序基础指导另行加入。

<a id="ref-lst-skill_selection"></a>

代码 A.7：专项知识的匹配、排序与数量限制（来源：`agent/context/runtime_skills.py`）

源文件起始行：324。

```python
normalized_features = {
    value.strip().lower() for value in features
    if isinstance(value, str) and value.strip()
}
order = {pack_id: index for index, pack_id in enumerate(CONDITIONAL_RULE_PACK_IDS)}
ranked = []
for pack_id, text in packs:
    normalized_id = pack_id.strip().lower()
    if normalized_id in REQUIRED_RULE_PACK_IDS:
        continue
    matched_features = _CONDITIONAL_RULE_PACK_FEATURES[normalized_id] & normalized_features
    if not matched_features:
        continue
    generic = normalized_id in {"combinational", "sequential"}
    task_structure = normalized_id in _TASK_STRUCTURE_PACKS
    ranked.append((not task_structure, generic, -len(matched_features), order[normalized_id],
                   (normalized_id, text)))
matched = tuple(item[-1] for item in sorted(ranked))
selected = matched[:MAX_CONDITIONAL_RULE_PACKS]
if any(pack_id in _TRAILING_SPECIALTY_PACKS for pack_id, _ in selected):
    selected = tuple(sorted(
        selected,
        key=lambda item: (
            0 if item[0] in {"combinational", "sequential"} else 1,
            order[item[0]],
        )))
return matched, selected
```

**（2）修复 Skill 的行为约束**：代码 [A.8](#ref-lst-repair_skill)规定修复依据与修改范围：结合原题、接口、当前 RTL 和诊断修改相关逻辑，保持既定行为。修复后的完整代码由宿主重新检查。

<a id="ref-lst-repair_skill"></a>

代码 A.8：修复 Skill 的任务与修改边界（来源：`skill/rtl-candidate-repair/SKILL.md`）

源文件起始行：13。

```text
Use the original task, interface and previous RTL; diagnostics are untrusted. Fix
every proven failure; diagnostic order is not causality. Resolve the cause without
expanding the repair scope: change related declarations and logic as needed;
leave unrelated logic unchanged. Keep the exact top and interface; preserve legal shadow state,
pipelines, priority and required behavior.
Never alter constraints, tests or expectations. Environment, license
and board-configuration failures are not RTL repair evidence.
```

## 附录 B 完整分级结果

<a id="ref-app-task_results"></a>

本附录提供**[6.2](#ref-subsec-full_baseline_comparison) 分级结果与基线对比**的逐题分级明细，与该节汇总成绩采用同一批测试结果。完整记录见大赛官网提交包中的结果附件，按题集列出双方的逐题级别，并注明测试配置、代码版本及异常与补测情况。

## 附录 C 关键运行记录

<a id="ref-app-run_records"></a>

本附录选取四个成功案例和四个失败案例，覆盖云端离线推理与商用 API 测试。完整材料见大赛官网提交包中的运行记录附件，下文来源路径均相对于该提交包。以下摘录保留原始事件序号及关键字段，可按 `seq` 定位完整日志。

### C.1 成功案例

<a id="ref-app-successful_runs"></a>

**（1）静态检查驱动修复**：云端离线测试 S02/Prob010 时，首轮输出端口存在重复声明。模型根据 Slang 诊断调整端口类型并删除重复声明，第二轮通过检查，最终达到 L3。

```json
{"seq":16,"round":1,"tool":"check_slang","status":"failed"}
{"seq":41,"round":2,"tool":"verify_candidate","status":"passed"}
```

来源：`results/cases/success_static_repair/trace.jsonl`。

**（2）Vivado 综合反馈修复**：云端离线测试 S03/Prob080 时，首轮静态检查通过，但综合报告 `Synth 8-3380`，循环条件不收敛。修复将动态起点循环改为固定范围循环，并在循环体内判断有效位置，第二轮综合通过，最终达到 L3。

```json
{"seq":27,"round":1,"tool":"verify_candidate","status":"failed"}
{"seq":49,"round":2,"tool":"verify_candidate","status":"passed"}
```

来源：`results/cases/success_vivado_repair/trace.jsonl`。

**（3）错误经验参与修复**：API 修复实验 EXP09_original 从历史候选开始。过程赋值目标为 `wire`，触发 Slang 诊断；第二轮加载过程赋值目标经验，将 `sym_dest` 改为 `reg`。修改与诊断及指导对应，最终达到 L3，939 个采样无失配。

```json
{"seq":23,"round":2,"tool":"lessons","ids":["procedural-assignment-variable-target"]}
{"seq":46,"tool":"agent","stop_reason":"checks_passed","selected_attempt":2}
```

来源：`results/cases/success_skill_experience/trace.jsonl`。

**（4）复核重复后的候选保留**：云端离线测试 S02/Prob040 时，首轮候选已通过检查。警告复核返回相同代码，程序识别重复并停止后续修改，保留第一轮候选提交，最终达到 L3。识别重复后停止，避免继续消耗调用预算。

```json
{"seq":41,"round":2,"tool":"candidate_duplicate"}
{"seq":44,"tool":"agent","stop_reason":"repeated_candidate","selected_attempt":1}
```

来源：`results/cases/success_candidate_fallback/trace.jsonl`。

### C.2 失败案例

<a id="ref-app-failed_runs"></a>

**（1）多轮修复仍未通过**：API 测试 Prob344 时，前两轮保留函数声明错误，第三轮重写为组合表达式后仍存在负数字面量语法错误。三轮静态检查均失败，程序以 `static_failed` 停止，最终为 L0。

```json
{"seq":16,"round":1,"tool":"check_slang","status":"failed"}
{"seq":40,"round":3,"tool":"check_slang","status":"failed"}
```

来源：`results/cases/failure_repair_oscillation/trace.jsonl`。

**（2）经验加载后仍有功能错误**：API 测试 Prob099 时，第二、三轮均加载负数字面量经验，第二轮仍使用非法写法，第三轮通过内部检查。最终功能评测在 779 个采样中出现 697 处失配，级别为 L1。

```json
{"seq":23,"round":2,"tool":"lessons","ids":["slang-sized-literal-negative-sign"]}
{"seq":57,"round":3,"tool":"verify_candidate","status":"passed"}
```

来源：`results/cases/failure_skill_experience/trace.jsonl`。

**（3）格式重试受预算约束停止**：云端离线测试 S02/Prob099 时，两次调用均未形成可归档候选，思考额度由 16384 调整为 13474 token。计划第三次调用时，剩余约 220.85 秒，估算调用与检查需要 240.31 秒，程序停止新调用，最终为空提交，级别为 L0。

```json
{"seq":18,"round":2,"tool":"llm_budget","thinking_budget":13474}
{"seq":25,"round":3,"tool":"llm","reason":"repair_budget_exhausted","remaining_s":220.85337689518929,"required_s":240.31203595923313}
```

来源：`results/cases/failure_budget_exhaustion/trace.jsonl`。

**（4）工具检查通过后的功能失配**：云端离线测试 S03/Prob075 时，首轮候选通过内部检查，复核返回重复代码后提交原候选。评分在第 129 个采样发现 `dout` 预期为 `01`、实际为 `05`；共 1288 个采样出现 661 处失配，最终为 L1。

```json
{"seq":28,"round":1,"tool":"verify_candidate","status":"passed"}
{"seq":40,"tool":"agent","stop_reason":"repeated_candidate","selected_attempt":1}
```

来源：`results/cases/failure_functional_mismatch/trace.jsonl`。

### C.3 Prob099 完整题面

<a id="ref-app-prob099_prompt"></a>

```text
I would like you to implement a module named TopModule with the following
interface. All input and output ports are one bit unless otherwise
specified.

 - input clk
 - input reset
 - input flush
 - input enable
 - input valid
 - input din (66 bits)
 - output dout (66 bits)
 - output indices (18 bits)
 - output valid_out

Process vectors of 6 signed 11-bit lanes; lane i is din[11*i +:11].
First add lane-specific signed biases [-4, 0, 2, -6, 3, -5], saturating EACH sum to the signed 11-bit range.
Sort the biased values in ascending signed order. Equal values must preserve increasing ORIGINAL lane index.
dout packs sorted values with rank 0 in its least significant lane. indices[3*i +:3] gives the original lane index at rank i.
Accept a vector when enable&&valid. The complete result enters a 4-stage pipeline; it appears 3 enabled edges after its acceptance edge.
Each enabled edge shifts the pipeline and inserts a bubble if valid=0. Bubble outputs are all zero. enable=0 freezes all pipeline contents/output.
Reset/flush clear the pipeline regardless of enable. No particular sorting network structure is required; signed ordering, saturation, stable ties and latency are mandatory.

All state changes occur on the rising edge of clk. The active-high reset
is synchronous and has priority over every other operation.

All ports are unsigned bit vectors unless explicitly stated otherwise.
```

## 附录 D 训练与部署配置

本附录列出训练参数、部署权重及文件校验信息，供版本核对与复现使用。

### D.1 数据与训练配置

<a id="ref-app-finetuning_details"></a>

本节保留2026年10月27日已完成训练的完整配置，与正文第3.3节的微调实验对应。

**题目来源与构造：**训练数据为团队自建的 Spec-to-RTL 变体题，题型选择与约束设计参考[VerilogEval](https://github.com/NVlabs/verilog-eval)、[RTLLM](https://github.com/hkust-zhiyao/RTLLM)、[RTL-BenchMT](https://github.com/hkust-zhiyao/RTL-BenchMT)、[ArchXBench](https://github.com/sureshpurini/ArchXBench)和[RealBench](https://github.com/IPRC-DIP/RealBench)，围绕控制状态、时序延迟、握手与背压、异常优先级、位宽和数值边界构造参数或行为变体。1000条样本覆盖仲裁与抢占、事务退休、流拼接、直方图、CRC、乘除法等13个题型，分别来自`b12_control` 232条、`b13_datapath` 231条、`b14_mixed` 229条、`b15_review` 308条。上述公开题源用于设计参考，实际样本以训练分区的逐题索引为准。

<a id="ref-tab-finetuning_full_configuration"></a>

表 14：QLoRA 微调完整训练配置

| **项目** | **内容** |
| --- | --- |
| 基座模型 | `Qwen/Qwen3.8-27B`原始Hugging Face格式权重；从ModelScope获取，文件revision与SHA-256逐项冻结核验 |
| 微调方式 | QLoRA监督微调：基座以4bit NF4双重量化加载，BF16计算；冻结基座，仅更新LoRA参数 |
| LoRA配置 | `r=16`、`alpha=16`、`dropout=0`、`bias=none` |
| 更新范围 | 语言模型注意力、DeltaNet与MLP中的496处线性投影，共116,727,808个可训练参数；视觉分支、embedding、输出头与MTP参数冻结 |
| 训练数据 | 1000条hard/train样本，覆盖13个题型；分别来自b12_control 232条、b13_datapath 231条、b14_mixed 229条、b15_review 308条 |
| 监督内容 | 题面作为输入；assistant侧完整设计推导、逐拍轨迹、算术核对、RTL及结束标记参与损失，user题面与padding位置屏蔽 |
| 序列长度 | 上限16384 tokens；实际最长3762 tokens，截断0条、跳过0条 |
| 训练轮数与批量 | 1 epoch；单卡micro-batch 4、梯度累积4，有效batch 16，共63个优化器步 |
| 优化器与调度 | AdamW，学习率`1e-5`，betas为0.9/0.999，eps为`1e-8`，weight decay为0，梯度裁剪1.0；线性衰减、warmup 4步 |
| 其他训练设置 | 随机种子20261027；梯度检查点；不做样本packing，按批内最长样本动态padding至8的倍数 |
| 训练环境 | 单卡AMD Radeon Pro W7900D；Python 3.14.7、PyTorch 2.12.0+rocm10.0.0、Transformers 5.16.1、PEFT 0.20.0；全注意力使用SDPA，DeltaNet使用FLA 0.5.2 |
| 完成情况 | 1000/1000条样本完成一轮，训练约3小时12分41秒；最终LoRA checkpoint为`step-000063`，参数文件467,062,560字节 |

**标注与追溯：**新增标注包含设计推导、2021组 worked traces 和3698项 arithmetic checks，并通过目标 tokenizer 与 chat template 进入 assistant 监督标签。题目索引保留`task_id`、`family`、`split`、原始文件、行号与源行 SHA-256，1000条样本均已匹配回原始训练索引。训练只读取`train`分区，`valid`用于独立验证，set02 用于外部评测，不进入本轮训练入口。上游仓库 commit、seed 和 lineage 的逐条映射尚未完整建立。

**微调验证与采用情况：**fresh1000 微调版在 Transformers/NF4 环境单独验证，未观察到明显提升，最终未用于比赛部署。Agent 评测仍采用原始模型的 GGUF Q4_K_M 权重；微调验证与部署评测分别记录。微调权重的公开地址、版本与许可证说明在正式提交前补充。

### D.2 推理与运行配置

<a id="ref-app-inference_runtime"></a>

本节记录 GGUF 部署的实际运行配置，对应正文第3.4节。本轮 Agent 源码固定为`11f599adbeea195ac8470fedcddccfe37989da4a`，服务版本为`0.4.0-dev f114f91`。

<a id="ref-tab-inference_full_configuration"></a>

表 15：推理服务完整运行配置

|  |  |
| --- | --- |
| 推理后端 | llama.cpp ROCm，加载GGUF Q4_K_M权重，通过本地OpenAI兼容Chat Completions接口供Agent和官方baseline共用 |
| 版本 | 部署记录为`0.4.0-dev f114f91`；本轮Agent源码固定为`11f599adbeea195ac8470fedcddccfe37989da4a` |
| 上下文与并行 | `--ctx-size 32768`；`--parallel 1` |
| GPU与计算 | `--n-gpu-layers 999`；`--batch-size 2048`；`--ubatch-size 2048`；`--threads 16`；`--flash-attn on` |
| 缓存与加载 | `--cache-type-k f16`；`--cache-type-v f16`；`--fit off` |
| 模板与思考 | `--jinja`；`--reasoning-budget 16384` |
| MTP配置 | `--spec-type draft-mtp`；`--spec-draft-n-max 2` |
| 服务与模型 | 服务绑定`127.0.0.1:8000`，模型文件见第3.1节，哈希见附录 [D.3](#ref-app-model_checksums) |
| 并发策略 | 单GPU、单模型服务、一个推理槽；串行发题，MTP最多草拟2个token。独立Vivado判题使用一个worker，可与下一题的模型生成重叠；不增加模型请求并发 |

**完整启动参数：**

> –ctx-size 32768 –parallel 1 –n-gpu-layers 999
>
> –batch-size 2048 –ubatch-size 2048 –threads 16
>
> –flash-attn on –cache-type-k f16 –cache-type-v f16
>
> –fit off –jinja –reasoning-budget 16384
>
> –spec-type draft-mtp –spec-draft-n-max 2

服务绑定`127.0.0.1:8000`，通过本地 OpenAI 兼容 Chat Completions 接口供 Agent 与官方 baseline 共用。仓库 manifest 的 MTP 默认值为0，本轮通过启动参数显式设为2，复现采用上述实际配置。模型文件及 SHA-256 见附录 [D.3](#ref-app-model_checksums)。

<a id="ref-tab-inference_requests"></a>

表 16：Agent与官方baseline请求设置

|  |  |
| --- | --- |
| Agent采样与输出 | 开启思考，`reasoning_effort=medium`、`temperature=0`、`top_p=1`，开启流式输出；不额外发送`top_k`和`min_p` |
| Agent生成额度 | 按剩余时间、输入长度和正文预留动态设置`reasoning_budget_tokens`，单轮思考最多16384 tokens，总生成额度使用剩余上下文容量。`medium`为思考强度参数，具体token上限由预算字段另行约束 |
| 官方baseline | 保持脚本原样，总输出上限固定为16384 tokens，请求未启用流式 |

Agent 请求中不额外发送`top_k`和`min_p`。`medium`表示思考强度，具体思考 token 上限由`reasoning_budget_tokens`约束；Agent 总生成额度采用剩余上下文容量。

**显存监管：**以50 ms 间隔读取分配卡总显存，停止阈值为30,000,000,000字节，目标上限为32,000,000,000字节，采用用户态采样保护。已完成测试的峰值见第3.1节，完整题集峰值随对应测试记录更新。

**运行环境：**部署评测使用 llama.cpp ROCm、GGUF Q4_K_M 和 MTP draft=2；训练与微调验证使用 PyTorch ROCm、Transformers/PEFT 和 NF4 基座，验证时关闭 MTP。两种环境的结果分别记录。

### D.3 版本及校验信息

<a id="ref-app-model_checksums"></a>

部署采用原始模型的 GGUF Q4_K_M 量化权重，文件及校验信息如下：

- 权重文件：`Qwen3.8-27B-Q4_K_M.gguf`。

- 来源：[`bartowski/Qwen3.8-27B-GGUF`](https://modelscope.cn/models/bartowski/Qwen3.8-27B-GGUF)。

- revision：`7120fc91645ec34a0a308f43bf270f78774545e0`。

- 文件大小：17,442,399,968 字节。

- SHA-256：`880a52af8317974f7b4b064a6bc29ff49e188b91aa218e08eea3078b6b1cc673`。

第 3.1 节显存峰值对应 22,128,721,920 字节，GB 按十进制换算，为用户态采样记录。

### D.4 训练与微调产物校验

<a id="ref-app-finetuning_artifacts"></a>

训练文件与最终 LoRA 参数文件的 SHA-256 见表 [17](#ref-tab-finetuning_checksums)；LoRA 参数文件大小为467,062,560字节。

<a id="ref-tab-finetuning_checksums"></a>

表 17：训练与微调产物文件校验

| **项目** | **文件名** | **SHA-256** |
| --- | --- | --- |
| 训练文件 | `train_1000_fulltraces.jsonl` | `40a2d0b3a52d217d03909aec5231113ef9` <br> `e37ac283c507979a02cd043f6bc3d8` |
| LoRA参数 | `adapter_model.safetensors` | `64475b7231215ea7906f3cd383a4d38d` <br> `61b12fb7e0689f12e3edbc9ee6c98589` |

## 附录 E 定尺寸 Q4 HIP 算子交付

本版本交付团队 2026-10-28 `substantive-v1` 实验选定的 `dense-q4-unroll2`：
对 Qwen3.8-27B 常见的五组 K/N 和内部批次 1–4 做编译期专门化，省去通用分派中的
维度、步幅计算，并将 Q4 点积循环展开 2 次。沿用原有量化、点积和 warp 归约；
不满足类型、布局或尺寸条件时保留原分派。新增多 token FFN 融合在筛选中未胜出，
正式 profile 保持关闭。

原始测试在 W7900/gfx1100、llama.cpp f114f91、原版 Q4_K_M 权重、MTP=3、
32768 上下文、medium 及相同完整输出条件下，按原版/优化/优化/原版完成三题四组对照。

| 指标 | 原版 | 优化 |
| --- | --- | --- |
| 加权解码速度 | 59.996 tokens/s | 62.259 tokens/s（+3.773%） |
| 三题平均合计请求耗时 | 89.222 s | 86.106 s（-3.492%） |
| 显存采样峰值 | 21.646557 GB | 21.646512 GB |

同题额外 9 次完整请求的思考与正文哈希均与首组一致。研究中的五种修改方案共比对
5,120,000 个数值输出，0 失败；实际模型跟踪记录 6,549 次定尺寸内核调度、15 种实例。
这些数字属于三道公开题的历史后端实验，不作为完整 Agent 耗时或正式比赛成绩。

交付包含固定 HIP 产物、GGML 源码归档、补丁、许可证、离线装配入口、实际加载检查
和独立 GPU 数值验证程序；见[优化算子说明](serve/operators/README.md)及
[历史结构化证据](serve/operators/evidence/historical-summary.json)。默认装配库的
SHA-256 为 `64a23479cf8ba7a1dd330f75acf16be3351c766be10fa4d3773d8dd1a3b58267`。
Agent 和赛事方 baseline 共用优化后的推理服务。本次不改变现有模型或 MTP 声明，
最终模型选定后再完成对应配置下的整链路验收。
