# 候选选择与输出

对应 skill：[`rtl-candidate-selection`](../../skill/rtl-candidate-selection/SKILL.md)。[返回流程总览](workflow.md)。

## 做什么

根据已有检查结果选定最终代码，保存 solution.v 和选择记录；有选中源码时再交给经验提取。

## 前后怎么接

候选及检查结果 → SelectionRecord（选择记录）+ solution.v → 有源码时经验提取，否则结束。

- 选择记录说明选中了哪版代码、通过哪些检查、为什么结束。
- 每版代码使用自己的验证结果；retryable 表示能继续修复。
- 按 allow_unverified 配置处理尚未完成验证的候选；没有合格候选时输出空文件。

## 当前实现与接入待办

代码入口：[runtime.py](../../agent/solver/runtime.py)、[stages.py](../../agent/solver/stages.py)。以下状态依据 2026-10-03 的代码核对。

- `runtime.py` 当前遇到首个完整验证计划通过的候选就停止。
- 允许未验证输出时，按顺序选择静态通过且没有 failed 验证结果的候选。
- requirement_coverage 当前为空；ranking_basis 只有简短选择理由。
- `workspace.py` 对单个文件先写临时文件再替换；solution.v 和选择记录分别写入，发布异常处理还需对齐。
- 空结果保存 `final/selection-record.json`；选中候选才有 `final/selection.json`，archive_record_ref 应对应实际文件。
- `published_empty` 直接结束并记录经验提取为 skipped，不加载没有输入源码的提取 Skill。

2026-10-09 已删除主 Skill 中尚未实现的六级候选比较承诺。当前合同明确为：
首个完整计划通过即选中；否则仅在显式策略下按创建顺序选第一个静态通过且
没有 failed 验证的候选。`requirement_coverage` 为空，跨文件发布也不再声称原子。

详细规则：[handoff.md](../../skill/rtl-candidate-selection/references/handoff.md)。

## 参考资料

下表保留前期整理采用的资料和方法，便于队友回看。

| 资料 | 采用的内容 |
| --- | --- |
| [NVIDIA VerilogEval](https://github.com/NVlabs/verilog-eval) | spec-to-RTL 评测与编译、仿真结果的区别 |
| [VerilogEval count_failures.py](https://github.com/NVlabs/verilog-eval/blob/main/count_failures.py) | 分别记录编译错误、超时、运行错误与无失配结果 |
| [AMD ROSS RTL lint skill](https://github.com/Xilinx/ross-ai-assistant/blob/main/skills/vivado-rtl-lint/SKILL.md) | 报告内容和结论对应实际工具结果 |
| [Agent Skills 格式规范](https://agentskills.io/specification) | 清楚的职责描述、核心步骤与补充参考 |
