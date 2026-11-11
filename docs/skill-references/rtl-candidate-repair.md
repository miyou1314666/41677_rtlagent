# 候选修复

当前领域拆分和加载策略见[按需加载设计](../runtime-skill-loading.md)。下文保留各次核对与实测的历史范围。

对应 skill：[`rtl-candidate-repair`](../../skill/rtl-candidate-repair/SKILL.md)。[返回流程总览](workflow.md)。

## 做什么

依据原题、上一版代码和本次失败信息，生成一版可安全重建的完整修正代码。

## 前后怎么接

原题 + 精简 ProblemDefinition + 上一候选 + 精简 observation + ErrorGuidance
→ 修复候选 → 静态检查。

- 从报错回到相关表达式、驱动逻辑或状态，确定修改原因和范围。
- 修正后核对受影响的需求，尤其是周期、优先级、位宽和参数边界。
- Model repair returns complete RTL only; patch responses are rejected.
- Only complete candidate source is archived and verified; source diffs are archive metadata.
- 修复版状态为 repaired，重新经过静态检查和 Vivado。

## 2026-10-19 实现核对（历史）

代码入口：[runtime.py](../../agent/solver/runtime.py)、[runtime_skills.py](../../agent/context/runtime_skills.py)。以下状态依据 2026-10-19 的代码核对。

- `prompts.py` 已提供原题、接口、完整上一版、按调用生成的问题差量、精简 observation、
  ErrorGuidance 和修复 Skill 的常驻 `Model Instructions`；同一候选链还复用生成 Skill
  按题目特征选中的至多两个条件 RTL 包，修复 Skill 不再复制领域规则。
- `agent.context.observation` 仅投影 attempt、失败阶段、责任方、诊断码、因果消息、期望/实际值和 requirement ID；位置留在完整归档，并由绑定的源码片段定位，已有诊断时不再重复附加 `feedback`。
- `examples/mod10_pulse` 的当前常驻修复模型段为 1162 字符，复用本题命中的 `counter` 与
  `arithmetic_signedness` 两个包；生成/修复共用的系统基础策略为 457 字符。完整修复
  上下文为 7945 字符，精简 observation 相对完整重复输入仍减少 667 字符。夹具保留
  原有 8000 字符上限；字符数不能代替真实 token、耗时或正确率。
- 常驻修复段保留环境/许可/板卡失败不得驱动 RTL 修复、诊断因果、最小改动、接口与
  无关逻辑保留、六类修复检查和输出合同；电平/边沿、`1+R` 重试、序列与组合细节由
  同题已选择的领域包提供，避免常驻重复。宿主声明工具命中时不组装模型上下文，也不再记录
  `skill_projection.selected`；只有实际模型调用保留该事件和调用记录。
- 稳定的修复规则、原题与显式接口排在完整上一候选、当前诊断和错误指导之前。
  运行记录保存该前缀的无正文指纹；多轮前缀相同只表示缓存潜力，不代替服务端 cached token 证据。
- 修复门禁和错误经验检索仍接收完整结构化观察，完整记录及归档引用不因模型投影而删减；期望/实际值等字段由上游实际填写。
- `artifacts.py` 已保存 parent_attempt_id、origin=repair 和 repair 子记录；其中记录
  `response_format` 与 `patch_hunks`；`affected_requirement_ids` 只复制诊断明确给出的当前需求 ID。
- runtime 记录最多 8000 字符的差异。2026-10-09 已把 handoff 改为实际的
  `basis`、`repair`、`generation_ref` 结构；无法可靠映射时 `affected_requirement_ids` 保持为空，
  未产生完整新源码的修复不会创建 typed RepairAttempt。
- Patch responses, incomplete source and repeated candidates do not create a child candidate;
  格式失败可在剩余轮次内携带独立反馈重试。模型失败、重复候选、超时及归档异常仍对应现有停止原因。

详细规则：[handoff.md](../../skill/rtl-candidate-repair/references/handoff.md)。

## 2026-10-04：修复时保留正确行为

两批数据的复核范围见[生成说明](rtl-candidate-generation.md)。9B 归档显示两类具体修复退化：把过程赋值改为连续赋值时删除了显式声明，信号退化为隐式 1 位 net；替换未声明计数函数时，函数返回值和接收变量都装不下最大计数。另有未交付任务连续三轮保留同一个已被指出的非法常量。

因此在模型段加入：修改赋值方式或辅助函数时连同声明、调用端位宽一起检查；核对所报错误构造确实已被消除；再检查受影响的数值范围、复位/保持和相邻周期。修复仍按原诊断确定范围，统一返回完整 RTL。

ROSS 固定提交 `2cdc9eef1b6b5b17fa45f5e4d468e5483a1c92de` 的
[guided repair](https://github.com/Xilinx/ross-ai-assistant/blob/2cdc9eef1b6b5b17fa45f5e4d468e5483a1c92de/skills/vivado-simulate-rtl/references/guided-interactive-repair.md)
强调把失败输出、期望/实际值和周期对应到 RTL 原因，并在改动后复查。Fodex 用现有 observation、程序门禁和静态/Vivado 回路承接这些原则，继续由宿主决定重试和停止。交互确认、MCP/Tcl 会话和额外工具阶段不进入本次比赛运行时。

路由继续使用 `candidate + actionable + retryable + 剩余预算` 的门禁，环境或 API 故障不会变成 RTL 修复请求。没有增加模型调用；新增指令是否减少修复轮数、避免功能退化，需要后续独立对照测量。

## 2026-10-05：修复组合多驱动

在现有模型段补充明确动作：检查实际重叠的写入位，把误当作顺序执行的连续赋值改为不同阶段信号或同一过程的阻塞更新，同时保留原计算顺序、接口延迟与题目要求的解析 net 行为。依据是[生成说明](rtl-candidate-generation.md)中的未交付样本和内部修复成功样本，不把多次赋值一律认定为错误，也不禁止合法循环。

## 2026-10-09：常驻修复合同精简

修复模型段只保留首个候选因果诊断、最小修正、完整语义保留、原错误复核及严格
diff/完整 RTL 输出合同。组合驱动、算术、memory、counter 和参数边界等规则从生成
Skill 的唯一条件段按当前题目特征复用；具体失败动作仍由诊断匹配后的 ErrorGuidance
按需提供。这样避免生成与修复两份常驻规则漂移。实际质量收益仍需冻结模型、题集、
预算和工具配置后进行首版/最终 L3 对照。

## 参考资料

下表保留前期整理采用的资料和方法，便于队友回看。

| 资料 | 采用的内容 |
| --- | --- |
| [NVIDIA RTLFixer](https://github.com/NVlabs/RTLFixer) | 原代码、编译反馈与检索指导共同用于纠错 |
| [rtl-skills vdebug](https://github.com/phamcuong21478/rtl-skills/blob/main/skills/vdebug/SKILL.md) | 从失败输出回溯驱动逻辑和状态，确认观察支持的原因 |
| [AMD ROSS resolution-guide](https://github.com/Xilinx/ross-ai-assistant/blob/main/skills/vivado-rtl-lint/resolution-guide.md) | 诊断类型对应有理由和范围的修复动作 |
| [AMD ROSS RTL lint skill](https://github.com/Xilinx/ross-ai-assistant/blob/main/skills/vivado-rtl-lint/SKILL.md) | 将实际消息与源位置对应，修复后重新检查 |
| [lowRISC Verilog Coding Style](https://github.com/lowRISC/style-guides/blob/master/VerilogCodingStyle.md) | 赋值、位宽、符号、状态和组合路径的语言规则 |
| [NVIDIA VerilogEval](https://github.com/NVlabs/verilog-eval) | 区分读规格生成 RTL 与代码补全，分开看编译和仿真结果 |
| [Agent Skills 格式规范](https://agentskills.io/specification) | 核心指令与条件性细节分开 |
