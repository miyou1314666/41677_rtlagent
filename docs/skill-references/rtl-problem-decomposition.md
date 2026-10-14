# 题目拆解

对应 skill：[`rtl-problem-decomposition`](../../skill/rtl-problem-decomposition/SKILL.md)。[返回流程总览](workflow.md)。

## 做什么

当前宿主用确定性规则提取简单顶层/端口、逐行需求和检索特征；完整原题仍直接供生成使用。

## 前后怎么接

原始 prompt + 接口与运行约束 → ProblemDefinition（题目定义）→ 设计经验检索、代码生成。

- 最多读取前 100 个非空物理行，每行形成一个 requirement 和对应 obligation。
- 保守解析简单 ANSI 端口并正确继承连续端口的方向、范围和 signedness；重复名称、
  参数化和复杂接口保留原文，不声称已经结构化。候选静态接口检查仍由
  `agent.tools.rtl` 独立负责，问题分解不反向依赖工具层。
- 表格、波形、跨行条件、参数和精确时序目前不做语义拆分。
- 固定词法特征供经验检索使用，否定词只做有界处理。

## 当前实现与接入待办

代码入口：[runtime.py](../../agent/solver/runtime.py)、[stages.py](../../agent/solver/stages.py)。以下状态依据 2026-10-04 的代码核对。

- `stages.py` 的 `decompose_problem()` 当前使用规则和关键词，尚未独立调用模型拆题。
- 需求主要来自前 100 个非空行，并保留原题物理行号；文字端口列表、跨行语义、表格和波形还需要补充解析。
- 完整 `ProblemDefinition` 继续归档并供宿主检索、验证与审计；模型只接收无法从当前
  题面/接口恢复的差量：明确假设，以及缺少独立接口时推断的 top。端口列表只有在
  `port_list.completeness=complete` 时才会重复投影；未确认的简化解析结果不进入模型。
  分类和检索特征只供宿主使用；行号映射仅标注当前 guidance/observation 引用的 `[R*]`，不再发送 JSON。
- `behavioral_evidence` 当前为空；缺少独立接口文件时的状态判断，需要改为检查题目是否已提供完整接口。
- 拆题与设计检索共享稳定特征词；除组合/时序、计数器、流水线等原有词外，当前还识别
  `vector_bitwise_logic`、`scalar_logical_logic`、`vector_packing`、算术专项、memory、FSM、
  单入口弹性缓冲、双入口 FIFO、序列检测、重试控制器和参数边界等特征，供设计提取、
  生成/修复条件规则包选择与后续检索闭环使用；
  `mixed` 映射到组合与时序通用包，population count 的粗粒度 `counter` 特征不会
  单独触发计数器包。条件包采用更强的肯定证据：单独的 reset 端口不证明时序逻辑，
  单独的 valid 标志不证明握手，`count` 与时钟并存也不会自动升级为 rollover；明确
  实现计数器、递增/递减、terminal/rollover、数值范围或指定周期数，才触发
  `counter_rollover`。粗粒度 `memory` 也只供检索；RAM/ROM/register file、容量维度、
  寻址、读写、深度、端口或 collision 证据才触发 `memory_parameter`，固定 FIFO 不因
  名称本身误选同步 memory 读写规则，“一位 memory（一个触发器）”也不触发。
  valid-ready 关系、handshake/backpressure 才触发握手专项；明确 one-entry elastic
  buffer 或 two-entry FIFO 再触发对应结构配方。仓库中文演示使用的“计数器”“回卷”
  也属于明确计数器证据。
- 时钟、复位、延迟和 latch 等特征采用有界否定语义检查；`no clock, reset, state, or latency`
  和 `do not infer a latch` 不再产生相反的时序、reset、pipeline 或 latch 检索特征。

2026-10-09 已把主 Skill 改为当前确定性实现合同：简单 ANSI/顶层推断、最多
100 个非空物理行逐行形成需求、固定词法特征和空 `behavioral_evidence`。
原接口、表格、波形和语义拆分参考已标成未来解析器设计资料，不再冒充当前输出。

详细规则：[example.md](../../skill/rtl-problem-decomposition/references/example.md)、[interface.md](../../skill/rtl-problem-decomposition/references/interface.md)、[behavior.md](../../skill/rtl-problem-decomposition/references/behavior.md)。

## 参考资料

下表保留前期整理采用的资料和方法，便于队友回看。

| 资料 | 采用的内容 |
| --- | --- |
| [Agent Skills specification](https://agentskills.io/specification) | 名称、描述元数据，主文件与按需参考文件分工 |
| [AMD ROSS RTL lint skill](https://github.com/Xilinx/ross-ai-assistant/blob/main/skills/vivado-rtl-lint/SKILL.md) | 明确前提、职责和证据来源，区分真实工具结果与推断 |
| [rtl-skills / vdesign](https://github.com/phamcuong21478/rtl-skills/blob/main/skills/vdesign/SKILL.md) | 保留接口名称、参数和时序意图，区分结构接口与功能描述 |
| [rtl-skills / vfill](https://github.com/phamcuong21478/rtl-skills/blob/main/skills/vfill/SKILL.md) | 下游实现必须遵守上游明确接口和行为 |
| [rtl-agent-team / systemverilog](https://github.com/babyworm/rtl-agent-team/blob/main/skills/systemverilog/SKILL.md) | 按主题组织条件性指导 |

## 题集核对记录

前期在本地 `dataset_spec-to-rtl` 目录清点了 156 个 prompt，并完整阅读下列 17 题，用于检查拆题规则。这里保留题号，方便回看原题。

| 题目 | 读题重点 |
| --- | --- |
| Prob004_vector2 | 字节顺序与位顺序不同；端口由文字列表给出。 |
| Prob009_popcount3 | 输出是置位数量，保留输入输出宽度，不能换成奇偶校验。 |
| Prob028_m2014_q4a | 明确要求 D latch 和 always block，不能以通用风格规则删除该要求。 |
| Prob047_dff8ar | 正沿、异步高有效复位、零复位值分别提取。 |
| Prob068_countbcd | 十进制编码、位序和外部使能输出分别保留。 |
| Prob143_fsm_onehot | 只要组合方程，且明确允许多个输入状态位同时有效。 |
| Prob146_fsm_serialdata | 数据位序、恢复行为、完成条件，以及仅在 done 有效时约束数据。 |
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

补充资料：[varch](https://github.com/phamcuong21478/rtl-skills/blob/main/skills/varch/SKILL.md)用于需求覆盖检查；[VerilogEval](https://github.com/NVlabs/verilog-eval/blob/main/README.md)用于了解 spec-to-RTL 评测；[UG901](https://docs.amd.com/r/en-US/ug901-vivado-synthesis/SystemVerilog-Support)用于核对综合语言支持。
