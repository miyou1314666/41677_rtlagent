# 解题流程控制

对应 skill：[`rtl-solving-workflow`](../../skill/rtl-solving-workflow/SKILL.md)。[返回流程总览](workflow.md)。

## 做什么

说明各阶段什么时候开始、结果交给谁、什么时候修复或结束。具体顺序由程序控制。

## 前后怎么接

初始化 → 拆题 → 设计经验检索 → 生成 → 检查与修复 → 选择输出 → 提取经验。

- 静态检查通过后进入 Vivado；可修复的代码错误进入错误经验检索和修复。
- 每版修复代码重新经过静态检查和 Vivado，沿用本题的截止时间。
- 先保存最终输出；只有选中源码时才提取经验，空发布直接记录跳过。经验晋升在解题之外单独进行。

## 当前实现与接入待办

2026-10-09 已同步总流程 Skill：拆题改称确定性有限解析；候选选择写明首个通过/
首个合格 fallback；验证计划不再声称记录器件、时钟和 XDC；发布不再声称跨文件原子；
初始响应只有格式提取失败会在预算内重试，非 stop、模型错误、重复源码或超时直接收尾。

代码入口：[runtime.py](../../agent/solver/runtime.py)、[stages.py](../../agent/solver/stages.py)。以下状态依据 2026-10-03 的代码核对。

- `runtime.py` 已有阶段控制和 skill 加载记录；生成、修复会把主 skill 传给模型。
- 拆题和经验检索由 `stages.py` 的 Python 函数执行。
- 完整流程、共同约定和接入顺序见[流程总览](workflow.md)。

## 参考资料

下表保留前期整理采用的资料和方法，便于队友回看。

| 资料 | 采用的内容 |
| --- | --- |
| [rtl-skills vflow](https://github.com/phamcuong21478/rtl-skills/blob/main/skills/vflow/SKILL.md) | 阶段前提、当前结果决定下一步、修复后重新检查 |
| [AMD ROSS](https://github.com/Xilinx/ross-ai-assistant) | 总流程与专门 skill 分工 |
| [Agent Skills 规范](https://agentskills.io/specification) | 清晰入口及按需参考资料 |
| [NVIDIA VerilogEval](https://github.com/NVlabs/verilog-eval) | 基于题目生成 RTL，再进行工具评测 |
