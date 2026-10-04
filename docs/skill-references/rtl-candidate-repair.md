# 候选修复

对应 skill：[`rtl-candidate-repair`](../../skill/rtl-candidate-repair/SKILL.md)。[返回流程总览](workflow.md)。

## 做什么

依据原题、上一版代码和本次失败信息，生成一版完整修正代码。

## 前后怎么接

原题 + 精简 ProblemDefinition + 上一候选 + 精简 observation + ErrorGuidance
→ 修复候选 → 静态检查。

- 从报错回到相关表达式、驱动逻辑或状态，确定修改原因和范围。
- 修正后核对受影响的需求，尤其是周期、优先级、位宽和参数边界。
- 模型返回完整代码；程序保存父子关系、源码哈希和修改差异。
- 修复版状态为 repaired，重新经过静态检查和 Vivado。

## 当前实现与接入待办

代码入口：[runtime.py](../../agent/solver/runtime.py)、[runtime_skills.py](../../agent/context/runtime_skills.py)。以下状态依据 2026-10-04 的代码核对。

- `prompts.py` 已提供原题、接口、完整上一版、精简拆题视图、精简 observation、经验和 Skill 的 `Model Instructions`；完整 Skill 文件哈希仍保留在调用归档。
- `agent.context.observation` 仅投影 attempt、失败阶段、责任方、诊断码、因果消息、位置、期望/实际值和 requirement ID；已有诊断时不再重复附加 `feedback`。
- `examples/mod10_pulse` 的结构化修复样例在同输入下由完整 observation 加重复 feedback 的 6721 字符降至 6155 字符，减少 566 字符（8.4%）；P1 的 6005 字符使用旧的最小 observation 夹具，不能与新版总数直接比较。这是结构回归，不是题集正确率或真实 token 结论。
- 修复门禁和错误经验检索仍接收完整结构化观察，完整记录及归档引用不因模型投影而删减；期望/实际值等字段由上游实际填写。
- `artifacts.py` 已保存 parent_attempt_id、origin=repair 和 repair 子记录；affected_requirement_ids 目前为空。
- runtime 记录最多 8000 字符的差异；handoff 中 repair_basis、change、generation 等分组需要映射到现有归档与调用记录。
- 模型失败、重复候选、超时及归档异常需对应现有停止原因。

详细规则：[handoff.md](../../skill/rtl-candidate-repair/references/handoff.md)。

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
