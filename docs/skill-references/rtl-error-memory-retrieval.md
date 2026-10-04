# 错误经验检索

对应 skill：[`rtl-error-memory-retrieval`](../../skill/rtl-error-memory-retrieval/SKILL.md)。[返回流程总览](workflow.md)。

## 做什么

根据本次失败诊断，寻找适用的修复经验，帮助下一步缩小修改范围。

## 前后怎么接

当前失败结果 + ProblemDefinition + 经验快照 → ErrorGuidance（修复建议）→ 候选修复。

- 主流程确认是可修复的候选问题且还有预算后，再进入检索。
- 选择 `promoted` 状态的 `error_lesson`；结合诊断、代码结构和适用条件匹配。
- 保留历史原因 supported_cause 和本次匹配依据 match_basis，需求编号对应当前题目。
- 没有经验命中时，修复仍使用原题和当前诊断。

## 当前实现与接入待办

代码入口：[runtime.py](../../agent/solver/runtime.py)、[stages.py](../../agent/solver/stages.py)。以下状态依据 2026-10-03 的代码核对。

- `stages.py` 的 `error_guidance()` 用长度至少 8 的诊断代码或短语匹配摘要，默认最多取两条。
- 静态失败已从 `gates[].summary` 取得检索文字；Vivado 结果使用 `diagnostic.summary`。
- 查询使用失败阶段和该阶段已有诊断代码；更细的位置与期望/实际值仍由观察构造阶段补充。
- 工具版本、适用前提、去重排序、冲突处理和上下文预算仍需补齐。
- 旧 `verified` 历史记录和旧 `matched_lessons()` 入口已经删除；共享错误目录当前为空。
- 后续只接受由解题外审查流程发布、含类型、证据、验证范围和晋升元数据的
  `trust_state=promoted` 条目。

详细规则：[handoff.md](../../skill/rtl-error-memory-retrieval/references/handoff.md)。

## 参考资料

下表保留前期整理采用的资料和方法，便于队友回看。

| 资料 | 采用的内容 |
| --- | --- |
| [AMD ROSS resolution-guide](https://github.com/Xilinx/ross-ai-assistant/blob/main/skills/vivado-rtl-lint/resolution-guide.md) | 按诊断类型组织原因、动作、理由和验证依据 |
| [AMD ROSS RTL lint skill](https://github.com/Xilinx/ross-ai-assistant/blob/main/skills/vivado-rtl-lint/SKILL.md) | 实际报告、源位置与规则处理对应 |
| [NVIDIA RTLFixer](https://github.com/NVlabs/RTLFixer) | 将编译反馈与检索到的指导交给修复模型 |
| [rtl-skills vdebug](https://github.com/phamcuong21478/rtl-skills/blob/main/skills/vdebug/SKILL.md) | 从失败输出追到逻辑来源，区分观测值与推断 |
| [VerilogEval count_failures.py](https://github.com/NVlabs/verilog-eval/blob/main/count_failures.py) | 编译类别、超时及运行错误分别统计 |
| [Agent Skills 格式规范](https://agentskills.io/specification) | 名称、描述、主文件与参考文件 |
