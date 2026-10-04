# 初版代码生成

对应 skill：[`rtl-candidate-generation`](../../skill/rtl-candidate-generation/SKILL.md)。[返回流程总览](workflow.md)。

## 做什么

根据原题、拆题结果和选中的设计经验，生成第一版完整 RTL。

## 前后怎么接

prompt + ProblemDefinition + DesignGuidance → CandidateAttempt（候选记录）→ 静态检查。

- 将需求落实到输出表达式、寄存器和更新条件，核对功能覆盖。
- 重点检查同沿更新、控制优先级、终值脉冲、位宽符号和参数边界。
- 模型返回一个完整代码围栏，DUT 与辅助模块一起保存为 `candidate.sv`。
- 程序负责提取代码、计算哈希、去重和归档。

## 当前实现与接入待办

代码入口：[runtime.py](../../agent/solver/runtime.py)、[runtime_skills.py](../../agent/context/runtime_skills.py)。以下状态依据 2026-10-04 的代码核对。

- `prompts.py` 已组装原题、接口、按调用生成的问题差量、经验和主 Skill 的 `Model Instructions`；完整 Skill 文件哈希保留在调用归档，维护段不进入模型。
- `examples/mod10_pulse` 固定结构样例在 Skill 核心投影后为 4816 字符，问题差量投影后为 4086 字符；阶段 Skill 与公共系统策略去重后进一步降至 3726 字符（再减少 360 字符、8.8%）。这是结构回归，不是题集正确率或真实 token 结论。
- 系统/阶段规则、原题与显式接口构成可复用前缀；归档只记录其哈希和大小。
  该指纹用于检测结构重复，真实缓存命中仍只信任模型服务的用量字段。
- 交接定义使用 `basis.design_guidance_ids`，当前归档使用 `basis.guidance_ids`，接入时需要统一映射。
- 模型用量和 finish_reason 在调用记录中；归档 generation 保存 model_name、model_version、parameters、prompt。
- 失败状态需要对应 runtime 的实际停止原因。

详细规则：[guidance.md](../../skill/rtl-candidate-generation/references/guidance.md)、[handoff.md](../../skill/rtl-candidate-generation/references/handoff.md)。

## 参考资料

下表保留前期整理采用的资料和方法，便于队友回看。

| 资料 | 采用的内容 |
| --- | --- |
| [rtl-skills vdesign](https://github.com/phamcuong21478/rtl-skills/blob/main/skills/vdesign/SKILL.md) | 保持接口、明确存储与时序、按行为选择结构 |
| [rtl-skills vfill](https://github.com/phamcuong21478/rtl-skills/blob/main/skills/vfill/SKILL.md) | 按设计要求完成实现 |
| [lowRISC Verilog Coding Style](https://github.com/lowRISC/style-guides/blob/master/VerilogCodingStyle.md) | 组合与时序赋值、明确优先级、位宽和符号处理 |
| [AMD ROSS Vivado RTL Lint](https://github.com/Xilinx/ross-ai-assistant/blob/main/skills/vivado-rtl-lint/SKILL.md) | 主指令与细节参考分开，工具结论对应实际报告 |
| [NVIDIA VerilogEval sv-generate](https://github.com/NVlabs/verilog-eval/blob/main/scripts/sv-generate) | 区分 spec-to-RTL 和代码补全，关注完整代码及组合逻辑写法 |
| [AMD UG901 2026.1 SystemVerilog Support](https://docs.amd.com/r/en-US/ug901-vivado-synthesis/SystemVerilog-Support) | 综合语言支持的官方依据 |
