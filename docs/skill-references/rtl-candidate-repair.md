# 候选修复

对应 skill：[`rtl-candidate-repair`](../../skill/rtl-candidate-repair/SKILL.md)。[返回流程总览](workflow.md)。

## 做什么

依据原题、上一版代码和本次失败信息，生成一版可安全重建的完整修正代码。

## 前后怎么接

原题 + 精简 ProblemDefinition + 上一候选 + 精简 observation + ErrorGuidance
→ 修复候选 → 静态检查。

- 从报错回到相关表达式、驱动逻辑或状态，确定修改原因和范围。
- 修正后核对受影响的需求，尤其是周期、优先级、位宽和参数边界。
- 局部修复优先返回固定 `previous.sv`/`revised.sv` 文件头的单文件 unified diff；
  修改范围较大或无法可靠给出精确 hunk 时回退为完整代码。
- 程序只在内存中对已归档父候选应用补丁，严格校验范围、计数和上下文；只保存并验证
  完整重建候选，同时记录响应格式、hunk 数、源码哈希和修改差异。
- 修复版状态为 repaired，重新经过静态检查和 Vivado。

## 当前实现与接入待办

代码入口：[runtime.py](../../agent/solver/runtime.py)、[runtime_skills.py](../../agent/context/runtime_skills.py)。以下状态依据 2026-10-04 的代码核对。

- `prompts.py` 已提供原题、接口、完整上一版、按调用生成的问题差量、精简 observation、经验和 Skill 的 `Model Instructions`；完整 Skill 文件哈希仍保留在调用归档。
- `agent.context.observation` 仅投影 attempt、失败阶段、责任方、诊断码、因果消息、位置、期望/实际值和 requirement ID；已有诊断时不再重复附加 `feedback`。
- `examples/mod10_pulse` 的结构化修复样例在问题差量投影前为 6155 字符，问题差量投影后为 5411 字符；阶段 Skill 与公共系统策略去重后一度为 5051 字符。加入严格补丁输出合同后，当前为 5374 字符；相同当前规则下，完整 observation 加重复 feedback 为 5940 字符，精简 observation 仍减少 566 字符。这是结构回归，不是题集正确率或真实 token 结论。
- 稳定的修复规则、原题与显式接口排在完整上一候选、当前诊断和错误指导之前。
  运行记录保存该前缀的无正文指纹；多轮前缀相同只表示缓存潜力，不代替服务端 cached token 证据。
- 修复门禁和错误经验检索仍接收完整结构化观察，完整记录及归档引用不因模型投影而删减；期望/实际值等字段由上游实际填写。
- `artifacts.py` 已保存 parent_attempt_id、origin=repair 和 repair 子记录；其中记录
  `response_format` 与 `patch_hunks`，affected_requirement_ids 目前为空。
- runtime 记录最多 8000 字符的差异；handoff 中 repair_basis、change、generation 等分组需要映射到现有归档与调用记录。
- 补丁路径变化、hunk 重叠/越界、计数或上下文不符、空修改和不完整重建均不会创建子候选；
  格式失败可在剩余轮次内携带独立反馈重试。模型失败、重复候选、超时及归档异常仍对应现有停止原因。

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
