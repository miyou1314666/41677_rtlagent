# Fodex 设计报告

## 1 方案概述

Fodex 围绕能力与增益确定技术路线，并结合运行时限和工程要求推进优化。各阶段的模型选择与优化重点随测试结果逐步调整。

### 1.1 任务定位

Fodex 面向根据自然语言规格生成 Verilog/SystemVerilog 代码的任务，由智能体调用本地开源模型生成 RTL，并根据工具检查结果修复代码。方案以生成满足模块接口、功能和综合要求的代码为目标，按照赛道要求，在 AMD Radeon PRO W7900 单卡、32 GB 显存的离线环境中运行，单题时间预算为 900 s<sup>[<a href="#reference-1">1</a>]</sup>。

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

<a id="ref-fig-fodex_architecture"></a>

![Fodex 总体架构与运行流程](figure/architecture/fodex_architecture.png)

图 1：Fodex 总体架构与运行流程

### 2.2 设计依据

**（1）赛道任务与评价要求**：赛道要求根据自然语言规格生成 RTL，在单卡离线环境和单题时限内完成求解，并综合评价能力、增益、代价与工程质量<sup>[<a href="#reference-1">1</a>]</sup>。因此，架构需要同时支持本地模型推理、工具检查、限时收尾及结果追溯。

**（2）已有研究与工具能力**：AutoChip、RTLFixer 为工具反馈驱动的生成与修复提供参考<sup>[<a href="#reference-2">2</a>, <a href="#reference-3">3</a>]</sup>。Slang、Vivado 能提供语法、接口、展开与综合诊断，但无法覆盖全部功能错误。因此，方案将诊断与源码关联用于修复，并补充针对明确任务要求的专项检查。

**（3）团队持续测试与迭代记录**：困难任务暴露出小模型的能力瓶颈，推动主力模型由 14B 转向 27B；长思考、不完整输出和修复耗时促成动态预算与候选保留；冗长日志、多轮信息累积及无关 Skill 指导推动诊断整理、上下文裁减和知识拆分；反复出现的设计与代码错误则成为经验提炼、审查和复用的来源。

## 3 模型与推理栈

模型选型与推理配置共同影响 RTL 生成质量和求解耗时。团队通过逐步扩大题型范围、提高任务难度，比较模型表现并调整推理方案。

### 3.1 最终选用的模型

最终选用的模型及部署配置见表 [2](#ref-tab-model_configuration)。

<a id="ref-tab-model_configuration"></a>

表 2：最终选用的模型

| **项目** | **内容** |
| --- | --- |
| 模型 | Qwen3.8-27B<sup>[<a href="#reference-4">4</a>]</sup> |
| 部署权重 | [`bartowski/Qwen3.8-27B-GGUF`](https://modelscope.cn/models/bartowski/Qwen3.8-27B-GGUF)<sup>[<a href="#reference-5">5</a>]</sup>，`Q4_K_M` |
| 版本 | revision：`7120fc91645e` |
| 实测显存峰值 | 22.13 GB |
| 上下文容量 | 32768 token |
| 输出额度 | Agent 动态分配；baseline 总输出上限 16384 token |
| 思考上限 | 16384 token |
| RoPE 外推 | 未配置 |

显存峰值来自自命题题集 set02、set03 的 Skill 开关对照测试（开发期历史测试），采用单请求、MTP draft=2 和 f16 KV，采样间隔为 50 ms。完整权重版本与校验信息见附录 [D.3](appendix.md#ref-app-model_checksums)。

### 3.2 模型选型与测试迭代

早期选型以完成部署、验证基本RTL生成能力为主。开发中期主办方培训建议挑战更难的题目后，我们将选型重点转向复杂文字规格理解、时序与逻辑推理，以及后续自主微调的空间，各候选的主要取舍如下。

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

<a id="ref-fig-model_iterations_small"></a>

![小模型阶段的累计测试结果](figure/model_iterations_9b14b.png)

图 2：小模型阶段的累计测试结果

由图 [2](#ref-fig-model_iterations_small) 可见，随着测试题集难度提高，14B 的累计得分率和 L3 通过率在后期逐渐趋稳，Skill 开启组的累计得分率以及L3通过率均低于关闭组。此前围绕知识指导和反馈修复开展的优化未能持续提高通过率，团队因此开始检查 Skill 是否引入无关指导，并进一步比较不同难度任务的表现，定位主要失分环节。

<a id="ref-fig-model_levels_small"></a>

![小模型阶段在不同难度与题集上的等级构成](figure/model_levels_9b14b.png)

图 3：小模型阶段在不同难度与题集上的等级构成

图 [3](#ref-fig-model_levels_small) 进一步显示，小模型在简单任务上已有较好的表现，困难任务却大量停留在 L1。14B Skill 开启组有 77.5% 的困难题记录集中在 L1，两组的困难题 L3 比例分别为 12.7% 和 15.8%。随着测试难度提高，复杂逻辑的功能正确性成为主要瓶颈。团队因此在调整 Skill 内容的同时改变模型选型，将重点从小模型增益转向基础生成能力，随后采用 27B。图中 $`n`$ 为有效测试记录数。因 API 断连、机器内存不足或目录创建失败等外部异常而未完成的测试，补测后取有效记录参与统计，以减少外部环境对结果的影响。

**（2）27B 阶段：扩展任务范围与优化求解耗时**

转用 27B 后，测试从 14B 后期题集扩展到难度更高、题型更丰富的自建题集 RTL Range。

<a id="ref-fig-model_iterations_27b"></a>

![转用 Qwen3.8-27B 后的累计测试结果](figure/model_iterations_27b.png)

图 4：转用 Qwen3.8-27B 后的累计测试结果

图 [4](#ref-fig-model_iterations_27b)中，换用更难的题目使累计指标下降，复杂功能实现成为这一阶段的主要挑战。后期 Skill 开启组取得更高得分，平均求解耗时也更长，知识指导的收益伴随着时间成本增加。团队因此将功能正确性与求解耗时共同作为后续优化依据。

<a id="ref-fig-model_quality_latency_heatmap"></a>

![部分 27B 测试记录在不同耗时阈值下的正确完成率](figure/model_quality_latency_27b_heatmap.png)

图 5：部分 27B 测试记录在不同耗时阈值下的正确完成率

图 [5](#ref-fig-model_quality_latency_heatmap)按题集来源和难度统计了 3370 条 27B 测试记录，其中 Skill 关闭组 1586 条、开启组 1784 条。每个色块表示在指定时间内完成且达到 L3 的记录占本组全部记录的比例， 末列为最终 L3 通过率。困难题在较长时间内仍持续产生正确结果，说明固定的较短调用时限会限制这类任务的求解。开发期间，官方在培训中将单题时限由 360 s 调整为 900 s，为复杂任务的推理、代码输出和反馈修复提供了更多时间。综合前期模型比较与上述测试结果，团队最终确定以 Qwen3.8-27B 为主力模型，将后续优化重点放在动态预算、Skill 拆分和反馈修复上，进一步提高困难任务的正确率与求解效率。

### 3.3 微调

<a id="ref-subsec-finetuning"></a>

**（1）微调方法与训练数据**

团队围绕 Qwen3.8-27B 开展了多阶段、多版本的 QLoRA 微调，持续迭代训练数据、推导标注和训练配置，并完成适配器合并、量化及功能评测。采用`Qwen/Qwen3.8-27B`原始权重，权重从 ModelScope 获取并保存版本与文件校验信息。训练采用 QLoRA<sup>[<a href="#reference-6">6</a>]</sup>，以 NF4 4 bit 双重量化加载基座、BF16 计算，冻结基座参数，仅更新语言模型线性投影中的 LoRA 参数，rank=16、alpha=16、dropout=0、bias=none。assistant 回答中的推导、RTL 代码及结束标记参与监督，user 题面与 padding 标签置为 $`-100`$；优化器采用 AdamW，配合线性学习率调度和 1.0 的梯度范数上限。独立 4000 题版从原始基座新建 LoRA，step313 与 step350 则沿用同一基座并接续既有适配器。

训练数据的题型与约束设计参考[VerilogEval](https://github.com/NVlabs/verilog-eval)、[RTLLM](https://github.com/hkust-zhiyao/RTLLM)、[RTL-BenchMT](https://github.com/hkust-zhiyao/RTL-BenchMT)、[ArchXBench](https://github.com/sureshpurini/ArchXBench)和[RealBench](https://github.com/IPRC-DIP/RealBench)。团队调整参数、位宽、状态转移和时序延迟，补充停顿、清空、握手、背压及异常优先级约束，形成对应规格与参考 RTL；统一顶层模块、端口和复位描述，再补充结构选择、逐拍行为、边界条件和算术核对，组织为 user / assistant 对话样本。训练条目通过内部`task_id`、批次、源文件及行号回查，题源说明、训练文件校验值与样本索引随实验材料保存，训练数据与验证、评测材料分别管理。

**（2）版本迭代与训练条件**

三版实验依次考察了简短设计说明、扩大题型覆盖和详细推导监督，训练起点与规模见表 [4](#ref-tab-finetuning_scale)。累计题量按实际消费记录中的`task_id`去重，并以标准化题面 SHA-256 交叉核对。step313 从 fresh1000 的 1000 题适配器继续训练 5000 题，累计 6000 题；step350 在此基础上分 300、600、2800 三批续训，累计 9700 题，各批题目 ID 和题面哈希无交集。step350 准备集共 4050 题，实际消费 3700 题，余下 350 题未训练。

<a id="ref-tab-finetuning_scale"></a>

表 4：三版微调的训练规模与标注特点

| **项目** | **独立 4000 题版** | **step313** | **step350** |
| --- | --- | --- | --- |
| 训练起点 | 原始基座 | fresh1000 | step313 |
| 本阶段题量 | 4000 | 5000 | 3700 |
| 累计题量 | 4000 | 6000 | 9700 |
| 标注特点 | 简短推导 | 扩充题型与说明 | 详细推导监督 |

独立 4000 题版覆盖 34 类题型，推导与代码的平均总长度为 843 token，84.1% 不超过 1024 token；早期推导偏简略，部分另存的轨迹和算术核对未接入监督目标，测试效果较差，弃用该版。step313 新增集扩展至 67 类题型，包含简单、中等、难题各 2000、2000、1000 题，并完整接入补充说明，推导长度中位数约 5423 字符。step350 增加详细推导，新数据准备集的推导长度中位数约 28808 字符，完整样本最长 22185 token。图 [6](#ref-fig-finetuning_data_evolution)保留各阶段准备集的统计，样本数依次为 4000、5000、4050。

<a id="ref-fig-finetuning_data_evolution"></a>

![微调数据规模与标注演变](figure/finetuning/training_data_evolution.png)

图 6：微调数据规模与标注演变

独立 4000 题版与 step350 使用 H100 80 GB、PyTorch CUDA / Unsloth，step313 使用 W7900D 48 GiB、PyTorch ROCm / Transformers / PEFT。三版的 micro-batch 分别为 8、4、1，梯度累积步数为 1、4、8，有效 batch 为 8、16、8，序列上限为 16384、16384、24576 token，学习率为 $`2\times10^{-5}`$、$`1\times10^{-5}`$、$`5\times10^{-6}`$。独立 4000 题版和 step313 均训练 1 轮，分别完成 500、313 个更新步；step350 三批续训完成 38、75、350 个更新步，step350 为末批检查点编号。训练时保留完整编码样本。

**（3）训练与功能评测结果**

图 [7](#ref-fig-finetuning_losses)保留完整逐步训练记录，并叠加 20 步滑动均值，阶段边界处重新计算。独立 4000 题版的首、末各 20 步平均 loss 从 1.282 降至 0.798，step313 从 1.792 降至 0.569，step350 末段 350 步从 0.347 降至 0.078。固定 valid16 的参考 RTL loss 从 step313 起点的 0.2462，经新增 300、900、3700 题后的 0.2338、0.2109 降至 0.1415，累计下降 42.5%。验证 loss 采用给定参考序列进行前向计算，并按参考 RTL 目标 token 数加权。

<a id="ref-fig-finetuning_losses"></a>

![微调训练与验证损失曲线](figure/finetuning/training_loss_curves.png)

图 7：微调训练与验证损失曲线

功能评测采用 set04、Mix100 和均衡 50 题三套内部改造测试集，每题运行一次。set04 为自建 RTL 系列第 4 套，共 120 题；Mix100 从 RTL Mixed_500 的 400 题开发池分层抽取，覆盖 40 个家族，未使用其 100 题保留池；均衡 50 题分别从 set01–05、set06–10、RTL Mixed 开发池及 RTL Challenge 开发池抽取 13、12、13、12 题。题面用于模型生成，参考 RTL 与测试台用于独立判分，抽样清单及文件校验值随评测材料保存。表 [5](#ref-tab-finetuning_agent_scores)列出题集加权得分，L0 / L1 / L2 / L3 的系数分别为 0 / 0.2 / 0.7 / 1，各批次沿用对应评测配置。

<a id="ref-tab-finetuning_agent_scores"></a>

表 5：团队的 Agent 在三套内部测试集上的加权得分

| **模型** | **set04 / 120** | **Mix100 / 100** | **均衡 50 题 / 50** |
| --- | --- | --- | --- |
| 原版 Q4_K_M | 104.8 | 82.8 | 43.6 |
| step313 | **108.8** | 80.6 | 43.2 |
| step350 | 105.6 | **94.2** | **45.2** |

<a id="ref-fig-finetuning_model_scores"></a>

![各版模型的跨题集得分率](figure/finetuning/model_scores.png)

图 8：各版模型的跨题集得分率

step313 在 set04 较原版提高 4.0 分，但在 Mix100 下降 2.2 分、均衡 50 题下降 0.4 分，表明收益依赖题目分布。step350 在 Mix100 和均衡 50 题分别提高 11.4 分和 1.6 分，取得更好的跨题集表现。图 [8](#ref-fig-finetuning_model_scores)比较各版得分率，图 [9](#ref-fig-finetuning_gain_tradeoffs)将差值按题集题量归一化为百分点，虚线为原版参照。

<a id="ref-fig-finetuning_gain_tradeoffs"></a>

![微调模型相对原版的得分率变化](figure/finetuning/model_gain_tradeoffs.png)

图 9：微调模型相对原版的得分率变化

**（4）输出稳定性与最终取舍**

step350 在 Mix100 的 baseline 得分为 45.6/100，出现 12 个空 RTL 提交，其中 9 个达到总输出上限，3 个以 stop 结束但未提取到代码，均属于 44 个 L0 的子集。官方对 baseline 大量无法解析等异常设置人工复核，直接请求下的完整代码输出能力因而也是模型选型条件。在同一均衡 50 题上，step350 的平均耗时较 step313 增加约 20.9%，模型调用次数由 63 增至 76，首轮输出长度基本相同，额外时间主要伴随更多轮生成与修复，具体指标见表 [6](#ref-tab-finetuning_time)及图 [10](#ref-fig-finetuning_stability_time)；耗时取逐题`wall_s`，不含后续独立判分。

<a id="ref-tab-finetuning_time"></a>

表 6：两版微调模型在同一均衡 50 题上的求解代价

| **均衡 50 题指标** | **step313** | **step350** |
| --- | --- | --- |
| 单题平均求解耗时 / s | 157.2 | 190.0 |
| 模型调用总次数 | 63 | 76 |
| 首轮平均输出 / token | 4701 | 4705 |

<a id="ref-fig-finetuning_stability_time"></a>

![微调模型的输出稳定性与求解耗时](figure/finetuning/stability_and_time.png)

图 10：微调模型的输出稳定性与求解耗时

step313 的**主要限制是跨题集收益不稳定；step350 虽在两套题集上更强，但 baseline 空提交会影响官方基线评测及复核，且多轮求解时间增加。**综合功能成绩、baseline 稳定性和时间预算，团队**最终采用原版 Qwen3.8-27B Q4_K_M**，保留微调模型及数据作为实验成果。step313 与 step350 合并后的完整 GGUF Q4_K_M 权重公开地址见表 [7](#ref-tab-finetuning_public_weights)。

<a id="ref-tab-finetuning_public_weights"></a>

表 7：微调版完整量化权重的公开地址

| **版本** | **开源地址** |
| --- | --- |
| step313 | [ModelScope · step313 Q4_K_M](https://www.modelscope.cn/models/YLZ92871/fodex-qwen38-27b-step313-q4km) |
| step350（imatrix） | [ModelScope · step350 imatrix Q4_K_M](https://www.modelscope.cn/models/YLZ92871/fodex-qwen38-27b-step350-imatrix-q4km) |

### 3.4 推理栈

<a id="ref-subsec-inference_stack"></a>

推理栈结构见图 [11](#ref-fig-inference_stack)，最终部署配置见表 [8](#ref-tab-inference_configuration)。

<a id="ref-fig-inference_stack"></a>

![比赛环境下的模型推理栈](figure/model_selection/inference_stack.png)

图 11：比赛环境下的模型推理栈

<a id="ref-tab-inference_configuration"></a>

表 8：推理栈主要配置

| **项目** | **内容** |
| --- | --- |
| 推理后端 | llama.cpp ROCm，GGUF Q4_K_M |
| 版本 | `0.4.0-dev f114f91` |
| 关键启动参数 | 上下文 32768；f16 KV；Flash Attention；思考上限 16384；MTP=3 |
| 算子配置 | `dense-q4-unroll2` |
| 并发策略 | 模型请求串行、单推理槽；Vivado 判题可与下一题生成重叠 |

团队选择 llama.cpp ROCm<sup>[<a href="#reference-7">7</a>]</sup>，主要考虑现有 GGUF Q4_K_M 权重的部署可行性，以及与动态预算机制的衔接。该组合已在 AMD GPU 上完成实际运行，可在所设显存预算内提供32768 token 上下文，并支持请求级思考额度、流式输出和 MTP，满足 Fodex 多轮生成与反馈修复的需求。最终部署的启动与复现方式见第 [7](#ref-sec-deployment_reproduction) 章；历史实验的完整运行配置见附录 [D.2](appendix.md#ref-app-inference_runtime)。

### 3.5 推理加速与算子优化

<a id="ref-subsec-inference_acceleration"></a>

**（1）优化目标与实现**

最终部署采用 MTP draft=3 与定尺寸 Q4 内核的联合加速方案。MTP 草拟上限设为 3，由主模型验证候选 token；定尺寸内核覆盖内部批次 1–4，针对 gfx1100 的固定 K/N 形状专门化索引与循环，采用展开 2 次。五组专门化 K/N 为 5120/17408、17408/5120、5120/10240、5120/6144、5120/12288，适用于 Q4_K、所需连续布局和 F32 输入输出。将 Q8_1 激活的等效反量化值记为 $`\widetilde x`$，Q4 编码记为 $`q`$，块尺度记为 $`d_b,d_b^{\min}`$，子组参数记为 $`s_g,m_g`$，则单 token 计算可表示为式 [(1)](#ref-eq-q4_specialized_decode)。本次优化保持其数值逻辑，通过调整固定形状下的索引和循环组织降低解码成本。

<a id="ref-eq-q4_specialized_decode"></a>

```math
y_n=\sum_{k=1}^{K}\widehat W_{nk}\widetilde x_k,
\qquad \widehat W_{nk}=d_b s_g q_{nk}-d_b^{\min}m_g.
\qquad\text{(1)}
```

**（2）imatrix 辅助量化**

微调适配器合并后，团队还生成带 imatrix 的 Q4_K_M 权重，利用校准激活的重要程度分配量化误差。令 $`W`$、$`\widehat W`$ 分别为原权重和量化权重，$`\Sigma_x=\mathbb E[xx^{\mathsf T}]`$ 为输入的二阶矩，则输出扰动满足式 [(2)](#ref-eq-imatrix_output_error)；以其对角项近似重要性，可得到式 [(3)](#ref-eq-imatrix_weighted_quantization)中的加权量化目标。其中 $`T`$ 为校准激活数，$`\mathcal Q`$ 为量化格式可表示的权重集合，使高能量输入通道对应的量化误差具有更高代价，具体编码与搜索由 llama.cpp 实现。

<a id="ref-eq-imatrix_output_error"></a>

```math
\mathcal E=\mathbb E\!\left[\left\|(W-\widehat W)x\right\|_2^2\right]
=\mathrm{tr}\!\left((W-\widehat W)\Sigma_x(W-\widehat W)^{\mathsf T}\right).
\qquad\text{(2)}
```

<a id="ref-eq-imatrix_weighted_quantization"></a>

```math
h_j=\frac{1}{T}\sum_{t=1}^{T}x_{t,j}^2,
\qquad\min_{\widehat W\in\mathcal Q}\sum_{i=1}^{N}\sum_{j=1}^{K}h_j\left(W_{ij}-\widehat W_{ij}\right)^2.
\qquad\text{(3)}
```

**（3）初始方案与最终部署方案对比**

比较原始通用后端、MTP 关闭的初始工况与 MTP3、定尺寸 Q4 展开 2 次的最终工况，配置和指标见表 [9](#ref-tab-inference_initial_final)及图 [12](#ref-fig-inference_initial_final)。两者均采用原版 Qwen3.8-27B Q4_K_M，单槽串行；三道公开样例的完整输出上限为 20480 token，思考上限为 16384，其余部署参数见第 [3.4](#ref-subsec-inference_stack) 节。初始工况取同题完整输出补测，最终工况取选型阶段两次完整请求的合并统计，加载与预热不计入。解码吞吐按后端计时加权计算，$`n_i`$ 为请求输出 token 数，$`t_i`$ 为其解码计时，单位为秒：

<a id="ref-eq-decode_throughput"></a>

```math
v_{\mathrm{decode}}=\frac{\sum_i(n_i-1)}{\sum_i t_i}.
\qquad\text{(4)}
```

<a id="ref-tab-inference_initial_final"></a>

表 9：初始与最终推理方案的配置及性能

| **配置与指标** | **初始方案** | **最终方案** |
| --- | --- | --- |
| MTP 草拟上限 | 关闭 | 3 |
| Q4 计算内核 | 通用实现 | 定尺寸，展开 2 次 |
| 解码吞吐 / tokens/s | 31.49 | 62.26 |
| 显存峰值 / GB | 20.13 | 21.65 |

<a id="ref-fig-inference_initial_final"></a>

![初始与最终推理方案的吞吐和显存](figure/finetuning/inference_initial_final.png)

图 12：初始与最终推理方案的吞吐和显存

最终方案实测 62.26 tokens/s，约为初始方案的 1.98 倍，显存峰值为 21.65 GB；同轮完整输出复测为 31.49 至 61.39 tokens/s，提升 95.0%，同样保持在 32 GB 预算内。在 MTP=3 保持不变的完整请求对照中，定尺寸内核将吞吐由 60.00 提高至 62.26 tokens/s，额外提升 3.77%。前者体现 MTP 与内核配置的组合收益，后者说明定尺寸内核在最终工作点的贡献。

**（4）实现验证与最终启用项**

最终定尺寸候选在五组 K/N 与内部批次 1–4 上核对 1,024,000 个输出元素，错误数与最大绝对差均为 0。MTP3 内核对照的额外 9 次完整输出与首组同题结果一致，独立模型跟踪记录 6,549 次定尺寸调度，确认实际命中。FFN 融合与 GPU Embedding 放置未超过选定组合，最终关闭；交付的源码、HIP 库与启动配置对应 MTP3、定尺寸 Q4 展开 2 次，团队的 Agent 与官方 baseline 共用该推理服务。

## 4 智能体设计

智能体负责组织模型调用、工具检查与多轮修复，在时间和上下文预算内保留候选并完成提交。其设计重点包括控制流、重试与回退、上下文管理及自我验证。

### 4.1 求解控制流

AutoChip 与 RTLFixer 等研究采用工具反馈辅助 RTL 生成与修复<sup>[<a href="#reference-2">2</a>, <a href="#reference-3">3</a>]</sup>。Fodex 的检查工具采用 Slang<sup>[<a href="#reference-8">8</a>]</sup> 和 Vivado<sup>[<a href="#reference-9">9</a>, <a href="#reference-10">10</a>]</sup>。

Fodex 按照图 [1](#ref-fig-fodex_architecture)所示流程组织一次求解，由求解核心统一调度模型与检查工具。系统先整理题面和接口要求，结合相关 Skill 与经验构建上下文，再根据剩余预算调用模型生成 RTL。提取出的完整候选经去重、归档后进入检查流程；需要修复时，将对应源码与工具诊断送入下一轮处理。各阶段的操作与流向见表 [10](#ref-tab-solve_control_flow)。

<a id="ref-tab-solve_control_flow"></a>

表 10：求解阶段与控制流向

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

**（1）重试与修复**：Fodex 将首次生成与后续修复限制在最多三轮内，各轮共用单题 900 s 的时间预算，并为结果发布预留 5 s。失败后的处理依据输出状态和工具诊断确定，见表 [11](#ref-tab-retry_policy)。代码修复沿用当前候选及其诊断，返回完整 RTL 后重新检查；模型调用异常则结束本次迭代，转入候选选择。

<a id="ref-tab-retry_policy"></a>

表 11：重试与修复策略

| **触发情况** | **处理方式** |
| --- | --- |
| 提取失败或输出不完整 | 满足重试条件时请求完整代码 |
| 可修复的代码错误 | 规则修复或模型修复后重新检查 |
| 修复候选重复 | 满足条件时追加一次重试 |
| 环境或许可证异常 | 满足条件时对原源码重试一次工具 |
| 检查通过但命中特定告警 | 预算允许时追加一次复核 |

提取重试、重复候选重试和告警复核均占用原有轮次；环境重试只重新调用工具，沿用原检查截止时间。输出因长度限制截断且未提取出代码草稿时停止生成；环境重试要求故障不包含候选代码错误或进程清理异常。

输出处理区分完整 RTL、残缺 RTL 草稿和未提取到 RTL 三种情况。回复中存在明确的思考结束标记时，从其后的最终答案中提取代码；恢复出的完整代码进入原有检查流程。残缺代码仅作为未经检查的草稿，在轮次和预算允许时，连同原题、接口及补全要求送入下一轮，要求返回整份实现，不直接提交草稿或将不同回复中的冲突代码拼接。未提取到 RTL 时，沿用前述格式重试与停止条件。

**（2）动态思考预算**：系统在每次模型调用前，根据剩余时间和实际输入长度重新计算思考额度。设 $`T_r`$ 为扣除发布预留后的剩余时间，$`V_r`$ 为检查预留时间，$`v_r`$ 为生成速率估计，$`C`$ 为上下文容量，$`I_r`$ 为按聊天模板计算并计入 128 token 安全余量的输入占用，则用于预算分配的生成量估计为

<a id="ref-eq-generation_estimate"></a>

```math
E_r=\max\!\left\{0,\min\!\left[\left\lfloor v_r\max(T_r-V_r,0)\right\rfloor,\ C-I_r\right]\right\}.
\qquad\text{(5)}
```

当前配置 $`C=32768`$，检查预留取 71 s 与本次求解已观测到的最大检查耗时中的较大值。$`v_r`$ 初始取配置值 50 token/s，获得有效用量记录后，按累计输出 token 数与对应模型调用总耗时之比更新，输出计数包含思考内容。

为完整代码预留的输出额度 $`O_r`$ 为

<a id="ref-eq-code_output_reserve"></a>

```math
O_r=\begin{cases}
    8192, & \text{尚无待修复候选},\\
    \left\lceil1.25L_r+512\right\rceil, & \text{已有待修复候选},
  \end{cases}
\qquad\text{(6)}
```

式 [(6)](#ref-eq-code_output_reserve)中的修复代码预留采用经验估算：在当前代码长度基础上增加 25% 的增长余量，再补充 512 token 的固定余量。开发阶段对完整求解流程中的模型修复前后候选进行配对统计，在源码哈希核验通过且能够计算长度变化的 491 次修复中，490 次修复后代码的 token 数未超过该预留，占 99.80%。这一统计用于确定代码输出预留，不代表修复正确率；预留值也不是实际代码输出的硬上限。

其中，$`L_r`$ 为待修复代码的 token 数。开启思考时，扣除代码预留后，计算候选思考额度：

<a id="ref-eq-thinking_allocation"></a>

```math
B_r=\min\!\left\{16384,\max(E_r-O_r,0)\right\}.
\qquad\text{(7)}
```

1024 token 是开启思考时的调用门槛。当 $`B_r<1024`$ 时跳过本次模型调用，转入已有候选选择，不将额度强行提高到下限。后续调用还要求剩余时间足以覆盖代码输出、最低思考额度和工具检查。请求的总输出上限取 $`C-I_r`$，模型调用截止时间取工作截止时间，检查预留通过思考额度分配和调用前判断实现。这样可随剩余资源调整思考长度，并为完整代码输出保留空间。

图 [13](#ref-fig-dynamic_budget_rounds)展示实际测试中同一题目的三次模型调用。输入占用、代码预留和生成速率逐轮更新，思考额度依次调整为 16384、12552 和 4977 token。第一次修复受上下文剩余额度限制；第二次修复的输入占用虽减少，但剩余时间进一步缩短，思考额度随之降低。柱状部分表示调用前的预算构成，折线表示剩余工作时间，横轴下方标注各轮采用的生成速率估计。

<a id="ref-fig-dynamic_budget_rounds"></a>

![实际测试中同一题目的逐轮动态预算分配](figure/budget/fodex_dynamic_budget.png)

图 13：实际测试中同一题目的逐轮动态预算分配

**（3）候选回退**：系统保留各轮完整源码及其检查记录。已有通过完整检查的候选时优先保留该结果；否则，当前配置允许从归档候选中选择结果，依次比较是否通过静态检查且没有已知代码错误、连续通过的工具检查阶段数和候选生成顺序，条件相同时选择较新的候选。发布前核对源码与检查记录的一致性，并保存实际检查状态；没有可发布候选时输出空方案。

### 4.3 上下文管理

上下文管理需要在有限容量内组织与当前任务相关的信息<sup>[<a href="#reference-11">11</a>]</sup>。Fodex 的上下文窗口由输入 Prompt、推理内容和代码输出共同占用。输入组装、工具日志处理与修复反馈的关系如图 [14](#ref-fig-fodex_context)所示。

<a id="ref-fig-fodex_context"></a>

![Fodex 上下文管理与工具日志反馈流程](figure/context/fodex_context.png)

图 14：Fodex 上下文管理与工具日志反馈流程

**（1）上下文组织与多轮保留**：Fodex 在每轮调用前重新构建上下文。首次生成以原始题面和明确接口为基础，加入按任务特征选择的 Skill 与设计经验；修复时加入当前完整源码、对应工具诊断及相关修复指导。源码在提示词中按物理行编号，诊断引用同一份代码的位置，便于模型定位。多轮修复仅补充最近一次修复的诊断、修改摘要和检查进展，较早的交互保存在运行归档中。历史诊断最多保留 600 个字符，修改摘要最多保留 1200 个字符，并在裁减时标记省略情况。

**（2）工具输出压缩与诊断回灌**：Vivado 原生消息包含严重程度、子系统和消息编号<sup>[<a href="#reference-12">12</a>]</sup>。 系统通过程序解析 Slang 与 Vivado 输出，提取检查阶段、错误码、问题描述及源码位置，按问题分组后送入模型。重复说明合并展示，不同位置分别保留；关联附注随问题保留，重叠源码片段合并。修复输入已包含完整代码时，可直接引用行号，减少重复片段。预算不足时按组减少附加诊断，并提示省略情况。模型接收整理后的诊断，完整工具日志与各轮调用记录另行归档，供问题追溯和复现使用。

以历史候选 S1P084 为例，Vivado 对 7 个端口分别报告 ANSI 端口重复声明错误（`VRFC 10-9336`）。整理后的反馈分别保留各端口名称和源码行号，将相同的声明修改建议集中展示一次，并注明适用的问题，避免同一建议反复出现。

**（3）长度控制与信息裁减**：上下文构建同时检查字符数和 token 数，并结合第 4.2 节的代码输出预留确定输入容量。超出预算时，先减少重复源码片段、普通告警和被拒绝的回复，再移除可选历史摘要与知识指导，随后按需减少附加诊断和专项指导；告警复核时保留必要告警。主要信息的保留方式见表 [12](#ref-tab-context_retention)。原始题面、明确接口和当前完整源码保持不变，必要输入仍无法容纳时停止本次模型调用，转入候选选择。

<a id="ref-tab-context_retention"></a>

表 12：上下文信息保留方式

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

## 5 技能包与经验管理

<a id="ref-sec-skills_experience"></a>

技能包与经验为模型提供任务相关的设计指导和修复依据。其组织重点是细分知识、按需加载，并将测试中积累的经验经审查后用于后续求解。

### 5.1 技能清单与适用条件

<a id="ref-subsec-skill_inventory"></a>

技能包由8项阶段技能和40项领域技能组成，前者规定初始化、题目拆解、候选生成、检查、修复与选择等环节的执行要求，后者针对时序、算术、存储及协议等RTL设计问题提供具体规则，并根据题目特征按需加载到生成与修复请求中，正文列出通用流程技能的职责与启用条件，完整领域技能清单见附录[C.6](appendix.md#ref-app-domain_skill_inventory)。

<a id="ref-tab-stage_skills"></a>

表 13：阶段技能清单

| 技能名称 | 职责 | 启用条件 |
| --- | --- | --- |
| rtl-solving-workflow | 组织生成、检查、修复、选择和收尾 | 每次完整求解 |
| rtl-run-initialization | 初始化输入与执行限制 | 求解开始前 |
| rtl-problem-decomposition | 用词法规则提取接口、需求和检索特征 | 题面及可选接口已提供 |
| rtl-candidate-generation | 生成并归档完整 DUT 与辅助模块 | 输入与预算满足生成条件 |
| rtl-static-check | 检查接口、语法和专项源码问题 | 候选已归档 |
| rtl-vivado-verification | 执行配置的 Vivado 检查并绑定候选 | 静态检查通过且工具可用 |
| rtl-candidate-repair | 修复错误，归档新候选并重新检查 | 允许重试且轮次、时间充足 |
| rtl-candidate-selection | 选择首个配置计划通过者；按策略回退或发布空结果 | 检查通过或求解停止 |

### 5.2 技能与经验的提炼过程

<a id="ref-subsec-knowledge_extraction"></a>

提炼从归档候选及其失败记录出发，保留三步：**复现**首个失配及输入条件，**归因**到具体声明或状态更新，**抽象**为带适用条件的规则，再补充正确写法、边界与路由测试。提炼后的技能正文保留通用设计规则，题号、信号名和固定位宽等实例信息则保留在对应的案例记录中。技能形成后，根据后续测试中的错误与效果分析继续修订规则及其适用条件，提炼与迭代优化流程如图[15](#ref-fig-skill_refinement)所示。

<a id="ref-fig-skill_refinement"></a>

![技能提炼与迭代优化流程](figure/md/skill_refinement.png)

图 15：技能提炼与迭代优化流程

以字段打包错误为例，表[14](#ref-tab-field_packing_extraction)展示了从失配记录到通用规则的提炼过程，完整历史案例见附录[C.4](appendix.md#ref-app-skill_extraction_cases)。

<a id="ref-tab-field_packing_extraction"></a>

表 14：字段打包技能的提炼过程

| 环节 | 实际记录 |
| --- | --- |
| 失败现象 | `034/m11p020`第2个采样点，索引预期为`081`，实际为`021` |
| 源码归因 | 三个2位索引直接拼接后整体扩宽，未满足每个索引占3位槽的接口要求 |
| 修正方法 | 每个索引分别零扩展至3位，再按规定顺序拼接 |
| 提炼规则 | 区分内部编码宽度与公开槽宽，逐字段扩展，并核对字段偏移及总宽度 |

### 5.3 有效性验证

<a id="ref-subsec-skill_validation"></a>

以自命题测试集`set_11`中的`m11p020`为例，该题要求对三路有符号数据加偏置、饱和处理并稳定排序，同时按规定槽宽输出原始通道索引。该次实验使用的冻结版本包含37项领域规则，当前技能清单已扩展至40项。在实验`038-opt3-confirm-on`中，系统根据字段打包特征加载`rtl-field-packing`技能，其完整正文出现在首次生成的实际API请求中，且未被预算裁剪；该次生成的候选经独立参考仿真完成749个样本、零失配，并通过综合，本地独立判题结果为L3。关键加载记录、实际请求中的技能正文及独立判题记录见附录[C.5](appendix.md#ref-app-field_packing_validation)。完整记录见[`results/SKILL_LOAD_LOG_rtl-field-packing.md`](../results/SKILL_LOAD_LOG_rtl-field-packing.md)。

## 6 实测结果与分析

<a id="ref-sec-experimental_results"></a>

采用原版 Qwen3.8-27B Q4_K_M 开发期得分最高的完整 set04 批次，与同模型 baseline 对照。两组均覆盖 120 题；团队的 Agent 得分为 104.8/120，较 baseline 的最终得分 65.3 分提高 39.5 分，提高约 60.49%。

### 6.1 测试环境与实验设置

<a id="ref-subsec-experiment_setup"></a>

set04 为团队基于相关开源 RTL 题型与规格改造的内部测试集，共 28 个家族。模型仅接收题面与接口，参考 RTL 和测试台用于独立判定。完整题集随提交包提供，位于提交包根目录下的[`datasets/set_04/`](../datasets/set_04/)，对应逐题结果见[`results/full_grading_results.md`](../results/full_grading_results.md)。

<a id="ref-tab-set04_configuration"></a>

表 15：set04 评测配置

| 项目 | 配置 |
| --- | --- |
| 模型与硬件 | 原版 Qwen3.8-27B Q4_K_M；AMD Radeon Pro W7900D，32 GB 显存预算 |
| 推理后端 | llama.cpp ROCm `f114f91`；32768 token；单槽串行；f16 KV；Flash Attention；MTP draft=2 |
| 采样与思考 | 每题一次；temperature=0、top_p=1；思考 medium，上限 16384 token |
| 团队的 Agent | 源码 `997b6fd`，Skill 开启；最多 3 轮、单题 900 秒，动态分配输出预算 |
| baseline | 官方原始脚本；同模型与思考设置，单次直接生成，总输出上限 16384 token |
| 独立判定 | 官方脚本与 Vivado 2026.1；`xczu3eg-sbva484-1-e`，时钟 5 ns |

本章保留历史批次的实际配置；最终部署采用 MTP draft=3 与定尺寸 Q4 内核，见第 [3.4](#ref-subsec-inference_stack) 节和[第七章](#ref-sec-deployment_reproduction)。

### 6.2 分级结果与基线对比

<a id="ref-subsec-full_baseline_comparison"></a>

<a id="ref-fig-set04_scores"></a>

![set04 题集上团队 Agent 与 baseline 的等级分布及加权得分率](figure/evaluation/set04_scores_and_levels.png)

图 16：set04 题集上团队 Agent 与 baseline 的等级分布及加权得分率

Agent 与 baseline 分别取得 104.8、65.3 分，L3 题数由 59 增至 101。设 $`S_A`$、$`S_B`$ 为平均分级系数，官方归一化增益为：

```math
g=\frac{S_A-S_B}{1-S_B}=\frac{104.8-65.3}{120-65.3}=0.7221.
\qquad\text{(8)}
```

按该内部批次折算，能力项为 $`30S_A=26.20`$（满分 30），增益项为 $`40\min(g/0.6,1)=40.00`$（满分 40）。

### 6.3 生成稳定性

<a id="ref-subsec-generation_stability"></a>

官方分级 pass@1 为平均等级系数，与 L3 完成率分别列示。set04 主试验报告单次得分与输出完整性，另以 set02 五次采样实验补充考察稳定性。

<a id="ref-tab-set04_stability"></a>

表 16：单次采样成绩与输出稳定性

| 指标 | 团队的 Agent | baseline |
| --- | --- | --- |
| 官方分级 pass@1 | 87.33% | 54.42% |
| L3 完成率 | 84.17% | 49.17% |
| 空 RTL 提交 | 0/120 | 3/120 |
| L0 题数 | 0/120 | 32/120 |

<a id="ref-fig-set04_transitions"></a>

![set04 题集上团队 Agent 与 baseline 的等级转移及逐题变化](figure/evaluation/set04_paired_transitions.png)

图 17：set04 题集上团队 Agent 与 baseline 的等级转移及逐题变化

为进一步考察重复求解的稳定性，在 set02 题集上开展每题五次的独立采样实验。set02 同为基于开源 RTL 题型与规格改造的内部题集。采用原版 Q4 与 Agent `11f599a`，temperature=0、MTP draft=2、思考 medium，上限 16384 token；统计已完成五次独立求解与判定的 71 题，共 355 次样本。

<a id="ref-fig-set02_pass5"></a>

![set02 题集上五次独立采样的分级得分与 L3 达成情况](figure/evaluation/set02_pass5_stability.png)

图 18：set02 题集上五次独立采样的分级得分与 L3 达成情况

### 6.4 求解耗时

<a id="ref-subsec-solving_time"></a>

墙钟取逐题记录的 `wall_s`，包含模型调用和 Agent 内部检查、修复，不含后续独立判分。两组均统计全部 120 题。

<a id="ref-tab-set04_time"></a>

表 17：set04 求解耗时

| 指标 | 团队的 Agent | baseline |
| --- | --- | --- |
| 单题平均 / s | 202.6 | 119.1 |
| 单题中位数 / s | 176.7 | 95.2 |
| 单题最短 / s | 73.1 | 30.8 |
| 单题 P95 / s | 455.1 | 294.7 |
| 单题最长 / s | 777.1 | 305.3 |
| 全题集累计 / h | 6.75 | 3.97 |

<a id="ref-fig-set04_time"></a>

![set04 题集上的求解耗时累计分布与 Agent 模型调用次数分布](figure/evaluation/set04_walltime_and_calls.png)

图 19：set04 题集上的求解耗时累计分布与 Agent 模型调用次数分布

在使用相同模型权重的条件下，Agent 将得分由 65.3 分提高至 104.8 分，增幅达 60.49%，L3 题数也由 59 题增至 101 题，体现了智能体流程在模型直接生成基础上带来的整体提升。这一收益伴随着平均求解耗时增加 70.1%，但全部任务仍在 900 s 时限内完成，说明 Agent 能够利用时限内的计算资源，通过任务相关指导、工具检查与反馈修复提高最终 RTL 的功能正确性。

### 6.5 结果分析

<a id="ref-subsec-design_effects"></a>

<a id="ref-fig-set04_families"></a>

![各任务家族的加权得分率变化（Agent − baseline，单位：百分点）](figure/evaluation/set04_family_gains.png)

图 20：各任务家族的加权得分率变化（Agent − baseline，单位：百分点）

家族层面的比较表明，Agent 相较 baseline 取得了显著的整体收益，提升覆盖算术运算、队列仲裁、FIFO 和数据流处理等多类任务，体现出较广的收益覆盖面。整数平方根、混合进制计数和队列仲裁等家族的大幅提升，进一步展示了 Agent 在这些任务上的求解优势。

## 7 部署与复现

<a id="ref-sec-deployment_reproduction"></a>

部署采用固定源码、原版 Q4 权重、HIP 算子和本地 Vivado。依赖与权重在准备阶段装配，正式求解使用本地文件和回环地址上的共享推理服务。

<a id="ref-fig-deployment_flow"></a>

![部署与复现流程](figure/md/deployment_flow.png)

图 21：部署与复现流程

### 7.1 环境准备与构建

<a id="ref-subsec-reproduction_build"></a>

基础镜像提供 AMD GPU、ROCm、llama.cpp `f114f91` 与 Vivado 2026.1。参照 llama.cpp 官方构建说明<sup>[<a href="#reference-13">13</a>]</sup>，在方案包根目录创建独立环境，安装固定依赖并装配算子：

```bash
export PATH="/opt/python/bin:/tools/Xilinx/2026.1/Vivado/bin:$PATH"
python3 -m venv --system-site-packages .venv
source .venv/bin/activate
export FODEX_PYTHON="$PWD/.venv/bin/python"
python3 -m pip install -r requirements.txt \
  --index-url https://mirrors.aliyun.com/pypi/simple/
python3 -B -m serve.operators.build
```

原版 GGUF 大小为 17,442,399,968 字节，路径与 SHA-256 按 `manifest.json` 核对。准备阶段确认真实 curl 可执行、Vivado 可调用，完整命令与依赖版本见方案包 README。

### 7.2 服务启动

<a id="ref-subsec-reproduction_service"></a>

最终配置为 32768 token、单槽、f16 KV、MTP draft=3、`dense-q4-unroll2`；思考 medium，预算上限 16384 token。模型就绪后启动入口返回，重复启动复用同一健康进程。

```bash
export LLM_BACKEND=openai MODEL_NAME=Qwen3.8-27B-Q4_K_M
export LLM_BASE_URL=http://127.0.0.1:8000/v1
export FODEX_VIVADO_BACKEND=native
export FODEX_VIVADO_ROOT=/tools/Xilinx/2026.1/Vivado
export NO_PROXY="127.0.0.1,localhost,::1" no_proxy="127.0.0.1,localhost,::1"
export AGENT_TMP=/var/tmp/fodex EDA_TMP=/var/tmp/eda
export TMPDIR="$AGENT_TMP/tmp"
export FODEX_EXPERIENCE_REVIEW_ROOT="$AGENT_TMP/experience-review"
mkdir -p "$TMPDIR" "$EDA_TMP" "$FODEX_EXPERIENCE_REVIEW_ROOT"
./serve/llamacpp.sh --check
./serve/start.sh
```

### 7.3 单题与基线运行

输入目录提供 `prompt.txt` 与接口文件；参考 RTL、测试台独立保存。Agent 与官方原样 baseline 共用模型服务，均输出 `solution.v` 和 `trace.jsonl`：

```bash
./run.sh /workspace/inputs/example_task /var/tmp/fodex/out_agent
./run_baseline.sh /workspace/inputs/example_task /var/tmp/fodex/out_baseline
```

比赛投题入口为 `python3 -B -m serve.api --port 7860`，提供 `health / solve / jobs` 接口；`FPGACHINA_TOKEN` 通过环境变量传入，由平台通道连接。

### 7.4 自测与结果复现

使用官方判定工具独立检查编译、仿真和综合。以下 `$OFFICIAL` 为赛事方工具包目录：

```bash
export OFFICIAL=/workspace/rtlagent2026
python3 -B "$OFFICIAL/selftest/judge.py" \
  --task "$OFFICIAL/tasks/ex01_popcount8" \
  --solution /var/tmp/fodex/out_agent/solution.v \
  --outdir /var/tmp/fodex/judge_agent \
  --json /var/tmp/fodex/judge_agent/result.json
```

<a id="ref-tab-deployment_validation"></a>

表 18：36078 实例上的实际验证

| 检查项 | 结果 |
| --- | --- |
| 环境与权重 | 固定依赖、Vivado、算子装配及后端检查通过；完整权重 SHA-256 一致 |
| 参考实现 | 3/3 达到 L3 |
| 历史候选复核 | 3/3 与原判定一致（L3、L3、L1） |
| 新生成输出 | Agent 2/2、baseline 2/2 均达到 L3 |
| 启动与资源 | 启动 5.8 s；重复启动复用同一进程；显存峰值 21.88 GB |
| 验证收尾 | 本次模型服务退出，验证端口关闭，实例与材料保留 |

### 7.5 已知的环境依赖

离线运行所需的环境依赖及其配置位置见表 [19](#ref-tab-offline_dependencies)。

<a id="ref-tab-offline_dependencies"></a>

表 19：离线运行的环境依赖

| 依赖项 | 配置位置 | 注意事项 |
| --- | --- | --- |
| 模型权重 | 第[7.1](#ref-subsec-reproduction_build)节，`manifest.json` 的 `model.local_path` | 按 `model.sha256` 校验，启动前挂载 |
| 分词器 | `agent/models/tokenizers/qwen38/` | 随源码提供，仅加载本地文件 |
| 临时工程 | 第[7.2](#ref-subsec-reproduction_service)节，`AGENT_TMP`、`EDA_TMP`、`TMPDIR` | 本地目录可写，工程不落在网络存储上 |
| Vivado | 第[7.2](#ref-subsec-reproduction_service)节，`FODEX_VIVADO_ROOT` | 保留器件数据及可用授权 |
| 推理与算子库 | 第[7.1](#ref-subsec-reproduction_build)节算子构建命令，第[7.2](#ref-subsec-reproduction_service)节 `serve/start.sh` | 预装优化库，由启动器清理实验开关 |

## 8 失败分析

<a id="ref-sec-failure_analysis"></a>

失败分析结合候选源码、工具诊断和重复测试记录，定位功能失配与求解波动的原因，并据此总结无效改进及方案边界。

### 8.1 求解不稳定与仍未通过的任务

<a id="ref-subsec-unsolved_task_types"></a>

<a id="ref-tab-failure_types"></a>

表 20：代表性失分任务与原因

| **题目类型** | **记录** | **卡在哪一级** | **题集来源** | **测试配置** | **原因判断** |
| --- | --- | --- | --- | --- | --- |
| 有符号预处理与排序 | S02/Prob099 | L0/L1/L3 | 自命题 | 云端/API，多版本，全量/单题 | 复合约束下的求解波动 |
| 标签事务管理 | S03/Prob117 | L1 | 自命题 | 云端，`11f599a`，全量 | 组合输出替代时钟脉冲 |
| 带暂停的帧发送 | S03/Prob119 | L1 | 自命题 | 云端，`11f599a`，全量 | 暂停阻断空闲请求 |
| 多通道加权仲裁 | S03/Prob075 | L1 | 自命题 | 云端，`11f599a`，全量 | 通道与权重映射错误 |
| 迭代平方根 | S03/Prob113 | L1 | 自命题 | 云端，`11f599a`，全量 | 迭代更新关系错误 |

**（1）Prob099复合约束下的求解不稳定**：题设需处理 6 路 11 位有符号数：逐路加上指定偏置，每路结果饱和到 $`[-1024,1023]`$；随后按有符号值升序排序，相等值保持原始通道索引顺序，同时输出排序结果和原始索引。结果进入四级流水线，在接收后的第 3 个使能时钟沿输出；无效输入插入空泡，关闭使能时冻结流水线，复位或清空操作不受使能限制。完整题面见提交包中的[`datasets/prob99.txt`](../datasets/prob99.txt)。

该题的约束相互关联：偏置和饱和决定待排序数值，排序时还要同步保留原始索引，流水线则决定结果在哪个时钟沿输出。10 月 25 日的一次 API 测试将有符号输入零扩展后参与偏置运算，把负数解释成正数，后续饱和与排序也随之偏离题意。语法修复后，这一数值错误仍被保留，779 个采样中有 697 处失配，最终为 L1。10 月 23 日的云端离线测试中，两次调用均未形成完整候选，格式重试持续消耗预算，最终因剩余时间不足停止调用，空提交为 L0。该题在相隔数日的多次测试中曾达到 L3，后续重测仍出现长思考、不完整输出和功能失配。该题的波动同时体现在能否输出完整代码，以及完整代码能否同时满足多项功能约束。

**（2）Prob117将接收条件误作接收脉冲**：题目要求在时钟沿接收请求，并输出单周期 `accepted` 脉冲。候选代码直接用使能、请求有效和空闲槽位等组合条件驱动 `accepted`，将“当前可以接收”当成“本拍已经接收”。因此，请求输入在时钟沿前变化时，该输出就会提前拉高；检查记录在第 2 个采样的时钟沿前发现预期为 0、实际为 1。错误来自事件发生时刻的实现偏差，修复时需要将接收判定留在组合逻辑中，再由时钟沿更新脉冲输出。

**（3）Prob119将暂停条件扩大到空闲状态**：题目规定 `pause` 只冻结正在发送的帧；空闲时收到 `start`，即使暂停也应接收请求。候选代码先判断 `pause`，再进入空闲或忙碌分支，使暂停时整个模块都跳过业务处理。当空闲、暂停和启动同时出现时，代码不会锁存输入，也不会拉高 `busy` 与 `accepted`。检查在第 948 个采样发现 `busy` 预期为 1、实际为 0。暂停逻辑本身存在，但被放在了过大的控制范围内，应将其限制在忙碌发送分支。

**（4）Prob075混淆物理通道与扫描槽位**：题目的扫描顺序为通道 2、3、1、0，而权重按物理通道给出，依次为 3、2、2、3。因此，按扫描槽位排列的权重应为 2、3、2、3。候选代码完成了槽位到通道的转换，却将原始权重数组直接用于槽位，复位时也把首槽额度设为 3。连续非空时，通道 2 会多获得一次服务，通道 3 的额度则少一次，后续游标和出队顺序随之偏离。检查在第 129 个采样发现 `dout` 预期为 `01`、实际为 `05`。根本问题是编号体系未统一，权重选择与初始额度都需要跟随槽位到通道的映射。

**（5）Prob113混用候选平方与剩余量**：题目要求输出被开方数的向上取整平方根，同时按向下取整平方根计算余数。候选代码逐位尝试根，每次却把完整候选根的平方与已经扣减的余量比较，并再次扣除该平方，造成重复扣减。例如，被开方数为 12 时，接受候选根 2 后余量变为 8，随后候选根 3 的平方为 9，被错误拒绝，最终输出 3；正确的根输出应为 4，余数应为 3。若采用逐位试探法，应始终与原始被开方数比较，最后根据向下取整根计算余数。该错误在 1616 个采样中造成 1387 处失配。相关运行过程见[C.2 失败案例](appendix.md#ref-app-failed_runs)。

### 8.2 尝试过但无效的改进

<a id="ref-subsec-ineffective_improvements"></a>

开发过程中尝试了补充检查、扩大知识内容和增强模型等方法，详细情况见表 [21](#ref-tab-ineffective_improvements)。

<a id="ref-tab-ineffective_improvements"></a>

表 21：未达预期的尝试与取舍依据

| **尝试的做法** | **预期效果** | **实际结果** | **原因判断** |
| --- | --- | --- | --- |
| 额外接入 linter | 补充错误诊断 | 增加耗时后移除 | 检查重叠与启动开销 |
| 模型生成自测台 | 提供功能反馈 | 整体效果下降 | 自测台错误、漏测或误判 |
| 扩大专项 Skill 包 | 覆盖更多问题 | 部分测试表现下降 | 无关指导随包加载 |
| 放宽思考额度 | 增强复杂推理 | 首轮调用过长 | 挤压后续输出与修复时间 |
| 大量提炼候选经验 | 积累有效知识 | 验证耗时，有效条目少 | 需逐条对照并核验作用 |
| 27B 模型微调 | 提高复杂题能力 | 部分题集提升，综合未采用 | 跨题集收益不稳、空提交及额外耗时 |

**（1）检查与知识扩展的取舍**：Vivado 内置 linter 最初被接成独立阶段，牵动路由、反馈和 Skill 拼接，且同样需要启动 Vivado。改为与原有检查并行后，实测收益仍未抵消额外耗时，最终移除。模型自测台存在错误、漏测或误判，未提供有效功能反馈，也被舍弃。专项 Skill 则由大包转向细分和按需加载，减少命中包中无关内容的干扰。

**（2）思考额度的取舍**：动态预算早期试跑中，072 批次 Prob002 前两次思考额度分别为 20488 和 16544 token，对应模型调用约 435.52 秒和 354.55 秒，第三次调用已无法分配思考额度。后续将思考上限收敛到 16384 token，并结合正文与检查预留动态调整。

**（3）经验提炼的验证成本**：每条候选需冻结独立快照，准备原题、变式与反例，核验题集后再进行模型对照。部分候选未带来提升，部分分数变化对应的代码修正与经验内容不一致，还需人工回溯。日常测试使用 API，断连、余额不足和网络波动又增加了恢复与补测成本。大量候选经过筛选和测试后，仅少量形成可晋升的有效经验。

### 8.3 方案的边界

<a id="ref-subsec-solution_boundaries"></a>

Fodex 的运行依赖知识匹配、有效反馈、上下文容量和推理资源。表 [22](#ref-tab-solution_boundaries)列出条件变化时首先受影响的环节及可能后果。

<a id="ref-tab-solution_boundaries"></a>

表 22：条件变化与方案受影响的环节

| **触发条件** | **首先受影响的环节** | **可能后果** |
| --- | --- | --- |
| 题型超出已有知识覆盖 | 知识匹配与模型生成 | 指导缺失或遗漏行为要求 |
| 语义错误未触发修复条件 | 诊断复核与修复路由 | 带错候选通过检查后提交 |
| 题面及候选源码显著变长 | 上下文组织 | 可选指导被裁减或调用停止 |
| 模型生成变慢或思考增长 | 模型调用与预算分配 | 后续检查和修复时间减少 |
| 更换模型但沿用原配置 | 输入计数与请求构建 | 计数失准或接口参数不匹配 |
| 显存不足以容纳权重和缓存 | 推理服务加载与运行 | 加载失败或需缩减上下文 |

修复主要由 error 驱动，warning 复核限定为六类 Slang 诊断，并受剩余轮次、时间和每题一次复核的限制。未进入修复的语义问题可能随候选保留。Skill 与经验的适用条件及加载粒度，则决定新题能否取得相关指导。

**特例：Prob099**（题面附件见附录 [C.3](appendix.md#ref-app-prob099_prompt)）是项目迭代中始终未能稳定解决的任务。团队在相隔数日、跨多个版本的测试中反复调整求解流程，虽然个别测试达到 L3，后续仍出现长思考、输出不完整和功能失配。局部改善未能持续，经过多轮改进，该题仍无法稳定通过。

## 9 创新点总结

<a id="ref-sec-innovation"></a>

Fodex 以有限时间内生成完整、正确的 RTL 为目标。针对测试中出现的长思考、功能失配、无关指导和空提交等问题，团队从预算分配、专项检查、反馈修复、Skill 加载和候选管理五个方面改进求解流程，形成以下设计。

<a id="ref-innovation-dynamic_budget"></a>

**（1）面向完整 RTL 输出的动态预算**：Fodex 将思考、代码输出和工具检查纳入同一时间预算。每轮根据剩余时间、实际输入长度和当前代码长度计算思考额度，并利用已完成调用的用量和耗时更新生成速率估计。代码输出预留与检查预留共同约束思考额度，模型实际执行时限与预算估计分别处理，使后续修复随剩余资源调整。在满足配对统计条件的 491 次修复中，490 次修复后的代码长度未超过所设输出预留，占 99.80%。

<a id="ref-innovation-semantic_checks"></a>

**（2）结合题目要求与源码结构的专项检查**：在 Slang 静态检查与 Vivado 检查之间，根据题目中的明确要求执行专项源码检查，覆盖饱和运算上界、同拍更新、完成脉冲、FIFO 消费顺序和重试限值等问题。检查结合任务特征、作用域和赋值条件定位源码中的具体冲突，将反馈纳入已有修复流程，补充语法、接口和综合检查。对于饱和加法，检查进一步落实到比较前是否丢失进位。

<a id="ref-innovation-layered_repair"></a>

**（3）诊断、源码与经验联合反馈的分层修复**：修复上下文将工具诊断、当前完整源码及相关错误经验对应组织，合并重复说明并保留各处源码位置；按上下文预算裁减时，同步更新问题引用与经验关联。对满足条件的声明错误先执行确定性修复，其余错误交由模型修复，修改后的候选重新接受检查。该设计将问题定位、修复指导和代码修改衔接到同一候选上。在 S1P084 的反馈中，7 个端口重复声明错误分别保留名称和行号，共同修改建议仅展示一次。

<a id="ref-innovation-layered_skills"></a>

**（4）按任务特征与求解阶段加载的分层 Skill**：Skill 将模型执行内容与维护资料分开，按题目中的明确特征选择通用指导、时序基础和专项知识。领域技能依据任务特征和生成、修复阶段匹配，按优先级组织并补齐依赖，生成与修复共享同一规则来源。知识加载同时受上下文预算约束，减少无关指导占用输入空间。字段打包技能的提炼与加载体现了这一过程：从历史错误中提炼出将 2 位索引分别扩展至 3 位槽宽的规则；后续实际加载该技能的候选在独立仿真中完成 749 个样本、零失配，并通过综合，独立判题为 L3。

<a id="ref-innovation-candidate_memory"></a>

**（5）候选保留与经验提炼相衔接的结果管理**：各轮候选源码、父子关系和检查记录通过哈希关联，修复失败、预算不足或中断时，依据已有检查记录选择完整候选。结果发布后，在流程与剩余预算允许时提取设计经验与错误经验候选，经求解流程外的审查、验证和晋升后，供后续任务检索。单次求解使用固定经验快照，将本题的候选保留与后续任务的经验复用衔接起来。

## 10 Trylo 平台与 FPGA 工程扩展

<a id="ref-sec-trylo_extension"></a>

在赛题求解能力的基础上，团队进一步探索 Fodex 与自研智能体工作台 Trylo 的联动，推动其向实际 FPGA 工程应用扩展。

### 10.1 平台定位与开发背景

<a id="ref-subsec-trylo_background"></a>

比赛期间，团队同步开发了通用智能体工作台 Trylo，在统一界面中组织任务交互、工具调用与执行结果，支持代码编写及多步骤任务处理。图 [22](#ref-fig-trylo_platform)展示其官网发布页面与本机桌面工作台，平台介绍与桌面版下载见[Trylo 官网](https://trylocode.me/download/desktop/)，源码见项目仓库<sup>[<a href="#reference-14">14</a>]</sup>。目前，团队已打通 Trylo 对本机 Fodex 的调用，由独立运行的 Fodex 完成 RTL 生成、检查与反馈修复，为后续将 FPGA 专项求解能力集成到工作台提供基础。

<a id="ref-fig-trylo_platform"></a>

<a id="ref-fig-trylo_website"></a>
<a id="ref-fig-trylo_desktop"></a>

| ![官网发布页面](figure/trylo/trylo_website_matched.png) | ![Trylo 工作台](figure/trylo/tryloAPP界面.png) |
| --- | --- |
| 官网发布页面 | Trylo 工作台 |

图 22：Trylo 官网发布页面与本机桌面工作台

### 10.2 Trylo 接入 Fodex 的实现与运行流程

<a id="ref-subsec-trylo_local_workflow"></a>

Trylo 通过 MCP 连接层接入 Fodex，将用户输入的完整 RTL 题面传递给本机运行的 Fodex，并在聊天界面展示任务状态与返回结果。图 [23](#ref-fig-trylo_workflow)以 0–999 计数器为例展示这一流程：用户输入模块接口、计数范围和复位要求后，Trylo 调用 `fodex_submit` 提交任务，通过 `fodex_status` 获取执行状态；Fodex 负责 RTL 生成与工具检查，Trylo 接收并展示返回的 Verilog 代码及检查结果。该流程将题面输入、任务调用和代码查看集中到同一交互界面，用户可直接通过自然语言发起 RTL 求解任务。

<a id="ref-fig-trylo_workflow"></a>

<a id="ref-fig-trylo_workflow_input"></a>
<a id="ref-fig-trylo_workflow_status"></a>
<a id="ref-fig-trylo_workflow_output"></a>
<a id="ref-fig-trylo_workflow_archive"></a>

| ![题面输入与任务提交](figure/trylo/workflow/input.png) | ![连接与调用 Fodex](figure/trylo/workflow/connect.png) | ![RTL 结果展示](figure/trylo/workflow/output.png) | ![检查状态与结果归档](figure/trylo/workflow/output2.png) |
| --- | --- | --- | --- |
| 题面输入与任务提交 | 连接与调用 Fodex | RTL 结果展示 | 检查状态与结果归档 |

图 23：Trylo 接入 Fodex 的任务运行过程

### 10.3 面向 FPGA 的一站式开发工作流

<a id="ref-subsec-trylo_fpga_workflow"></a>

后续计划将 Fodex 封装为 Trylo 的 FPGA 专项插件，以 Trylo 为可视化交互平台，结合 AMD ROSS 探索领域知识与工具能力的复用，逐步衔接 RTL 编写、工程配置、仿真、综合、布局布线、时序分析、比特流生成及开发板烧录。用户可在同一工作台发起任务、查看执行进度与诊断信息，并根据工具反馈修改设计，减少跨工具切换、重复配置和人工整理日志的负担，使当前面向赛题的 RTL 求解流程进一步服务于实际 FPGA 开发。

## 11 结论与展望

Fodex 已形成由模型生成、工具检查、反馈修复和候选提交组成的求解流程。后续将结合测试中发现的问题，继续改进复杂任务的正确性与求解效率，并将现有能力扩展到 FPGA 开发工具中。

### 11.1 达成度

Fodex 围绕完整求解流程、工具检查、资源分配与知识复用开展设计，主要目标的达成情况见表 [23](#ref-tab-goal_completion)。

<a id="ref-tab-goal_completion"></a>

表 23：项目目标与达成情况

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
| 27B 模型微调 | 完成多版实验 | 部分题集提升，综合稳定性与耗时未采用 |
| Trylo 与 Fodex 联动 | 本机已打通 | Trylo 调用本机 Fodex，后者作为独立程序运行 |

### 11.2 后续改进方向

**（1）将 Fodex 集成为 Trylo 内置插件**：受开发时间限制，目前已完成 Trylo 对本机 Fodex 的调用，插件化集成尚待完善。后续计划将 Fodex 封装为 Trylo 内置的 FPGA 专项插件，统一配置入口、任务进度和结果展示，减少用户手动部署与连接的操作。结合第 [10.3](#ref-subsec-trylo_fpga_workflow)节提出的扩展方向，参考 AMD ROSS<sup>[<a href="#reference-15">15</a>]</sup>，逐步衔接 Vivado 工程配置、仿真、综合、实现及开发板烧录，以 Trylo 为可视化平台形成一站式 FPGA 开发工作流。

**（2）围绕真实错误改进微调与 Skill**：针对微调收益随题集变化、直接输出稳定性不足及 Skill 仍需完善的问题，结合已有测试记录整理首次生成错误、工具诊断和成功修复过程，改进训练样本的质量与任务匹配。继续细分专项知识，完善适用条件与选择规则，并使用固定题集对照训练前后和 Skill 拆分前后的功能正确率与耗时。

**（3）扩展时序优化与工程经验复用**：针对时序收敛需要反复分析关键路径和执行实现的问题<sup>[<a href="#reference-16">16</a>]</sup>，后续将工具反馈扩展到约束检查、布局布线、时序与资源报告，结合关键路径、扇出和资源占用提出修改，并通过重新验证比较效果。同步积累接口集成、约束配置和板级调试经验，记录器件、工具版本和适用条件，经审查与晋升后供后续工程检索，逐步扩展 Trylo 的 FPGA 工程支持范围。

## 12 大模型协作记录

大模型参与了方案讨论、代码实现、测试与资料整理。协作记录说明所用工具、设计来源及建议的采纳过程，并交代队伍如何核对和验证结果。

### 12.1 所用模型与工具

队伍使用商用大模型辅助方案讨论、代码实现、测试执行和资料整理，具体分工见表 [24](#ref-tab-collaboration_tools)。开发所用模型与 Fodex 的 RTL 求解模型分别配置。

<a id="ref-tab-collaboration_tools"></a>

表 24：开发过程中所用模型与工具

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

[第9章“创新点总结”](#ref-sec-innovation)中的五项设计由队伍结合测试问题提出，并借助大模型细化实现。以下沿用前文名称，分别说明其形成过程。

**（1）[面向完整 RTL 输出的动态预算](#ref-innovation-dynamic_budget)**：队伍以有限时间内取得更高得分为目标，提出统筹思考、正文生成与工具检查的预算方案。根据多轮测试中的生成长度、耗时和候选质量调整分配方法与上限，大模型辅助代码实现和软件检查。

**（2）[结合题目要求与源码结构的专项检查](#ref-innovation-semantic_checks)**：队伍分析测试中反复出现的 RTL 错误，提出针对具体问题增加检查的需求。大模型辅助实现检查规则和测试用例，队伍核对触发条件及其对实际解题的影响。

**（3）[诊断、源码与经验联合反馈的分层修复](#ref-innovation-layered_repair)**：Slang 与 Vivado 反馈层的职责和修复流程由队伍把控。队伍结合诊断、候选代码及修复记录，与大模型讨论反馈分组、源码关联和提示词组织，再通过软件检查与实际题目测试完善实现。

**（4）[按任务特征与求解阶段加载的分层 Skill](#ref-innovation-layered_skills)**：队伍在测试中发现，开启 Skill 后的效果有时低于关闭组。回溯记录与实际输入后，发现专项包包含较多无关指导，因而提出细分内容、按任务选择的方案，由大模型辅助修改与检查。

**（5）[候选保留与经验提炼相衔接的结果管理](#ref-innovation-candidate_memory)**：候选保留与回退源于队伍在测试中发现的空提交问题。经验积累沿用队员已有的方法，由队伍设计测试后提炼和归档候选经验的工作流，大模型辅助整理来源、分析修复过程并实现相关功能；正式晋升由队伍结合代码和验证结果决定。

### 12.3 大模型给出的正确建议

**（1）辅助查找与理解工具**：项目初期，队伍借助大模型查找适合 RTL 检查的工具并了解其用法，Slang 是其中被采纳的工具。队伍评估工具能力并讨论接入方式后，将其用于静态检查，具体职责与反馈流程由队伍确定。

**（2）辅助实现与问题检查**：在明确需求和修改范围后，大模型辅助编写局部代码、调整提示词和执行软件测试，检查异常分支及模块衔接问题。候选经验的整理与晋升方案也通过人机讨论细化，再结合原始代码、修复记录和对照测试作出判断。

**（3）将重复操作固化为工作流**：队伍将已有的测试操作、分析方式和归档要求写入开发规范与 Skill，由大模型辅助实现脚本并按流程执行。测试时指定题集、串行或并发方式及启动间隔，通过本机剪贴板提供 API 凭据后，即可启动测试并整理报告，减少重复配置和人工归档操作。技术报告沿用队员积累的论文模板；视频脚本和创意由队员完成，大模型主要辅助将设计转化为 LaTeX 或 Remotion 代码。

### 12.4 大模型给出的错误建议

**（1）额外 linter 检查增加流程与耗时**：接入 Vivado 内置 linter 时，大模型最初将其置于 Slang 与 Vivado 检查之间，新增独立检查阶段，牵动路由、反馈拼接、Skill 指导及警告复核。接入前未充分了解其运行方式，调整过程中才确认该检查也需要启动 Vivado。队伍随后提出将其作为补充，与原有 Vivado 检查并行执行；实测仍未见明显增益，且增加耗时，最终移除额外 linter 检查。

**（2）上下文窗口图示遗漏输出占用**：绘制上下文窗口示意图时，大模型将窗口仅表示为输入 prompt，遗漏 reasoning 和最终 output 的占用，未准确表达项目的预算分配。负责该模块的队员依据既定设计审图，发现并指出遗漏，要求按输入、思考和最终输出的关系修正图示。

### 12.5 验证与判别

**（1）开发与测试工作流规范**：队伍分别组织开发、求解和测试分析流程。开发智能体依据项目的 `AGENTS.md` 与 `.agents/skills/` 执行代码修改、软件检查和 Git 协作；Fodex 负责 RTL 生成、检查、反馈修复与结果提交；dataset 中的规范、Skill 和脚本交由商用智能体执行，完成测试、分析和归档。日常开发采用 API 测试，官方镜像发布、云资源开放后结合云端测试开展验证。队伍在使用中及时补齐遗漏，使重复操作形成统一流程，如图 [24](#ref-fig-ai_development_workflow)所示。

<a id="ref-fig-ai_development_workflow"></a>

![Fodex 开发协作与测试工作流](figure/engineering/fodex_engineering_workflow.png)

图 24：Fodex 开发协作与测试工作流

**（2）人工审查与分支对照**：队伍在开工前明确职责，各自在分支开发，涉及关联模块时及时对接。大模型修改后先由队员审查需求、代码和模块边界，再进行软件测试与商用 API 实际题目测试。存在不同方案时，借助 Git 分支和 GitHub 协作保留实现，通过对照得分、错误记录和耗时决定保留、调整或回退。

**（3）过程记录与结果追溯**：每次测试保存配置、源码身份、模型请求与响应、各轮候选、工具反馈及逐题评分，并整理为得分情况、Agent 错误记录和工程改进建议三份报告。队伍结合报告与原始记录定位问题，审查候选经验的适用条件和实际修正，再决定是否晋升。例如，经验对照中曾出现得分提高但代码修正与所加经验不对应的情况，复查后撤下晋升判断，继续验证。

大模型承担实现、执行和整理工作，队伍负责需求、关键设计与验收。复杂任务按模块和修改范围拆分，通过逐步审查与测试完成整合。

## 参考文献

<a id="reference-1"></a>

[1] Vickyiii. rtlagent2026: 比赛说明、接口契约与评分规则\[EB/OL\]. (2026)\[2026-10-27\]. <https://gitee.com/Vickyiii/rtlagent2026>.

<a id="reference-2"></a>

[2] THAKUR S, BLOCKLOVE J, PEARCE H, et al. AutoChip: Automating HDL Generation Using LLM Feedback\[EB/OL\]. (2023-11-08)\[2026-10-27\]. <https://arxiv.org/abs/2311.04887>.

<a id="reference-3"></a>

[3] TSAI Y D, LIU M, REN H. RTLFixer: Automatically Fixing RTL Syntax Errors with Large Language Models\[EB/OL\]. (2023-11-28)\[2026-10-27\]. <https://arxiv.org/abs/2311.16543>.

<a id="reference-4"></a>

[4] Qwen Team. Qwen3.8-27B Model Card\[EB/OL\]. (2026)\[2026-10-27\]. <https://huggingface.co/Qwen/Qwen3.8-27B>.

<a id="reference-5"></a>

[5] bartowski. Qwen3.8-27B-GGUF\[EB/OL\]. \[2026-10-27\]. <https://modelscope.cn/models/bartowski/Qwen3.8-27B-GGUF>.

<a id="reference-6"></a>

[6] DETTMERS T, PAGNONI A, HOLTZMAN A, et al. QLoRA: Efficient Finetuning of Quantized LLMs\[EB/OL\]. (2023-05-23)\[2026-11-02\]. <https://arxiv.org/abs/2305.14314>.

<a id="reference-7"></a>

[7] ggml-org. llama.cpp: LLM inference in C/C++\[EB/OL\]. \[2026-10-27\]. <https://github.com/ggml-org/llama.cpp>.

<a id="reference-8"></a>

[8] POPOLOSKI M. slang User Manual\[EB/OL\]. \[2026-10-27\]. <https://www.sv-lang.com/user-manual.html>.

<a id="reference-9"></a>

[9] AMD. Vivado Design Suite User Guide: Logic Simulation (UG900), 2026.1\[EB/OL\]. (2026-07-08)\[2026-10-27\]. <https://docs.amd.com/r/en-US/ug900-vivado-logic-simulation>.

<a id="reference-10"></a>

[10] AMD. Vivado Design Suite User Guide: Synthesis (UG901), 2026.1\[EB/OL\]. (2026-07-08)\[2026-10-27\]. <https://docs.amd.com/r/en-US/ug901-vivado-synthesis>.

<a id="reference-11"></a>

[11] Anthropic. Effective context engineering for AI agents\[EB/OL\]. (2025-09-29)\[2026-10-27\]. <https://www.anthropic.com/research/effective-context-engineering-for-ai-agents>.

<a id="reference-12"></a>

[12] AMD. Vivado Design Suite Tcl Command Reference Guide (UG835): Errors, Warnings, Critical Warnings, and Info Messages\[EB/OL\]. (2026-06-23)\[2026-10-27\]. <https://docs.amd.com/r/en-US/ug835-vivado-tcl-commands/Errors-Warnings-Critical-Warnings-and-Info-Messages>.

<a id="reference-13"></a>

[13] ggml-org. llama.cpp Build Guide\[EB/OL\]. \[2026-10-27\]. <https://github.com/ggml-org/llama.cpp/blob/master/docs/build.md>.

<a id="reference-14"></a>

[14] ylz92871-dotcom. Trylo: 通用智能体工作台\[CP/OL\]. \[2026-10-28\]. <https://github.com/ylz92871-dotcom/trylo>.

<a id="reference-15"></a>

[15] AMD. AMD Brings the Power of Agentic AI to Embedded Design and Development Cycle\[EB/OL\]. (2026-09-30)\[2026-10-27\]. <https://newsroom.amd.com/news/amd-ross-agentic-ai-embedded-design-development/>.

<a id="reference-16"></a>

[16] AMD. Meeting Fmax Targets\[EB/OL\]. \[2026-10-27\]. <https://www.amd.com/en/products/software/adaptive-socs-and-fpgas/vivado/fmax-targets.html>.

## 附录

关键算法与代码、完整分级结果、关键运行记录及训练与部署配置见 [附录](appendix.md)。
