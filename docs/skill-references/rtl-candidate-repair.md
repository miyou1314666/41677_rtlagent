# rtl-candidate-repair 参考与适配说明

## 在流程中的作用

[候选修复](../../skill/rtl-candidate-repair/SKILL.md)读取原题、拆题结果、上一版
完整 RTL、当前失败信息和可用的错误经验，返回一版完整修正代码。宿主程序把它归档为
子尝试，再从静态检查开始验证。

第一次生成和修复的输出形式相同：一个 `verilog` 代码围栏，DUT 与辅助模块在同一份
源码内，由宿主保存为 `candidate.sv`。修复模型只写代码；模型调用、源码哈希、差异、
父子关系和停止条件由宿主程序处理。

## 参考资料与采用内容

以下资料于 2026-10-03 查阅。没有复制外部项目的完整 skill、模板代码或题目答案。

| 资料 | 用到的部分 | 适配方式 |
| --- | --- | --- |
| [NVIDIA RTLFixer](https://github.com/NVlabs/RTLFixer) | 原代码、编译反馈与检索指导共同用于纠错 | 保留单次调用与有限修复流程；本项目还考虑行为和综合反馈，不把语法修复成功当成功能正确 |
| [rtl-skills vdebug](https://github.com/phamcuong21478/rtl-skills/blob/main/skills/vdebug/SKILL.md) | 从失败输出回溯驱动逻辑和状态，确认观察支持的原因 | 在现有候选和反馈中定位变化范围；不增加其临时测试探针、IP 文档或单独调试代理 |
| [AMD ROSS resolution-guide](https://github.com/Xilinx/ross-ai-assistant/blob/main/skills/vivado-rtl-lint/resolution-guide.md) | 诊断类型对应有理由和范围的修复动作 | 根据本题的接口、时序与数据要求调整动作；不直接套用会改变题目要求的参数或复位修改 |
| [AMD ROSS RTL lint skill](https://github.com/Xilinx/ross-ai-assistant/blob/main/skills/vivado-rtl-lint/SKILL.md) | 将实际消息与源位置对应，修复后重新检查 | 本 skill 使用现有静态/Vivado 观察；后续验证由本项目已有阶段负责，未接入 ROSS MCP |
| [lowRISC Verilog Coding Style](https://github.com/lowRISC/style-guides/blob/master/VerilogCodingStyle.md) | 赋值、位宽、符号、状态和组合路径的语言规则 | 作为修复检查重点；复位极性、命名和是否需要锁存器仍取决于题目 |
| [NVIDIA VerilogEval](https://github.com/NVlabs/verilog-eval) | 区分读规格生成 RTL 与代码补全，分开看编译和仿真结果 | 继续以原题为要求，以独立评测判断效果；修复输入不增加参考实现 |
| [Agent Skills 格式规范](https://agentskills.io/specification) | 核心指令与条件性细节分开 | 主文件说明如何修代码，handoff.md 保存宿主交接，名称与目录保持一致 |

## 本次完善

- 主文件按定位故障、确定修改、保持其余行为、核对改动、返回完整代码组织。
- 把编译、模块绑定、位宽符号、多驱动、组合赋值、周期、存储器及综合问题对应到检查重点。
- 明确同一时钟沿的旧值、控制优先级、脉冲宽度和参数边界，帮助修复局部错误时保留其余功能。
- 保留当前语言、Vivado 2026.1 和运行配置提供的器件、时钟约束。
- 测试预期和验证计划保持冻结；若发现测试与题目冲突，交给验证流程单独处理。
- 哈希、归档和差异从模型执行步骤移到[交接参考](../../skill/rtl-candidate-repair/references/handoff.md)。原 JSON 字段与枚举原样保留。
- `repaired` 表示已归档新代码；后续静态检查接收该状态，再决定是否进入 Vivado。

本轮没有添加新案例，也没有复制初版生成的整套知识。初版生成负责搭建完整实现，
修复围绕当前诊断改变相关逻辑，并重新核对受到影响的需求。

## 当前代码与交接的对应

| 项目 | 当前实现 | 尚需接入核对的内容 |
| --- | --- | --- |
| 输入 | [prompts.py](../../agent/context/prompts.py)提供原题、接口、完整上一版、ProblemDefinition、选中经验与截取至 2000 字符的反馈 | 完整结构化观察、期望/实际值和证据引用并未作为独立对象全部传入模型 |
| 调用 | [runtime.py](../../agent/solver/runtime.py)使用修复 SKILL.md，单轮调用一次模型并检查 finish_reason | 主文件不要求模型再次调用模型或自行调用 Vivado |
| 源码输出 | 提取一个完整源码，按 UTF-8 SHA-256 判重，随后归档 | 格式与初版生成保持一致，不扩大为任意多文件输出 |
| 父子关系 | [artifacts.py](../../agent/run/artifacts.py)保存 parent_attempt_id、origin=repair，新记录 status=repaired | 父候选证据保留，新候选重新经过静态和 Vivado 阶段 |
| 修复记录 | 当前 `repair` 子记录包含 observation_ref、repair_index、affected_requirement_ids、change_summary 与截断标记 | 逻辑 JSON 的 repair_basis、change、generation 是分组说明，当前记录并非同形；需求 ID 目前仍为空 |
| 差异与元数据 | runtime 计算最长 8000 字符的 unified diff；模型用量和 finish_reason 在 calls 记录 | 逻辑 diff_ref、error_guidance_ids 与当前 basis.guidance_ids、调用文件应逐项映射 |
| 失败状态 | runtime 用 stop 原因表示模型失败、重复候选、截止时间等 | 不应把逻辑 JSON 的状态字符串直接当现有 stop 原因；归档失败等异常也需对应处置 |
| 参考文件 | 加载器只读取主 SKILL.md | 主文件保留全部关键修复规则，参考中的 JSON 由宿主接入时查阅 |

以上记录是当前代码与既有逻辑交接的差异，不表示本次修改了 Agent 路由。

## 后续评估

固定原始失败候选、输入题目、模型参数和验证计划，对比修改前后的修复成功率、引入
新错误的比例、重复候选比例、最终功能结果和修复耗时。编译、仿真和综合分别记录；
保持测试输入和期望一致，才能判断代码修改是否有效。
