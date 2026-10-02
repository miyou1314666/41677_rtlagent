# rtl-solving-workflow 参考与适配说明

## 作用

[主文件](../../skill/rtl-solving-workflow/SKILL.md)管理一次解题的阶段顺序、输入输出关系、
截止时间和结束条件。具体拆题、代码生成和错误处理仍由对应 skill 说明。

主流程为初始化 → 拆题 → 设计经验检索 → 初版生成 → 静态检查 → 配置的 Vivado 验证。
代码问题进入错误经验检索 → 修复 → 重新静态检查；可交付结果进入选择和发布。
经验提取放在发布后；经验晋升独立于一次解题。

## 参考与适配

资料于 2026-10-03 核对。

| 资料 | 采用的内容 | 在 Fodex 中的落点 |
| --- | --- | --- |
| [rtl-skills vflow](https://github.com/phamcuong21478/rtl-skills/blob/main/skills/vflow/SKILL.md) | 阶段前提、当前结果决定下一步、修复后重新检查 | 使用已有 SolveState 和归档证据；不采用交互式 IP 开发审批、目录扫描或额外 flow_status.md |
| [AMD ROSS](https://github.com/Xilinx/ross-ai-assistant) | 总流程与专门 skill 分工 | 使用既有显式阶段名称；不把 ROSS 的客户端调用方式当成比赛路由要求 |
| [Agent Skills 规范](https://agentskills.io/specification) | 清晰入口及按需参考资料 | 主文件保留转移规则，阶段定义相互链接 |
| [NVIDIA VerilogEval](https://github.com/NVlabs/verilog-eval) | 基于题目生成 RTL，再进行工具评测 | 保持解题输入与开发评测材料分开；生成质量通过行为评测确认 |

组委会 [API_CONTRACT](https://gitee.com/Vickyiii/rtlagent2026/blob/main/docs/API_CONTRACT.md)
与 [SCORING](https://gitee.com/Vickyiii/rtlagent2026/blob/main/SCORING.md) 本轮网页读取失败。
本次不补写未经核实的新比赛条款、分值或耗时阈值。

## 这次统一的关系

- generated 是初版生成完成，repaired 是修复完成；两者都交出归档候选，进入静态检查。
- 静态结果用 status，Vivado 结果用 outcome；进入修复还需要 candidate 归属、可执行诊断和重试余量。
- 代码、观察和修复父子关系使用同一 attempt_id/candidate_hash；当前单文件哈希采用源码 SHA-256。
- 自测开启时，由现有验证能力在候选生成前准备并冻结测试台。生成及修复返回 DUT，验证消耗既定测试台。
- 输出选定以后才提取经验；晋升后的目录只进入后续运行的新快照。

## 实际接入状态

[runtime.py](../../agent/solver/runtime.py) 已按阶段读取 skill 并记录调用，但加载文本不等于
完整执行其中全部语义规则。当前拆题和经验匹配主要由 stages.py 的确定性逻辑完成；
候选生成和修复才将主 skill 放进模型上下文。参考文件尚未自动加载。

本轮没有增加模型调用、工具调用或 Python 路由。需要接入时核对的具体差距集中见
[全流程关系与接口说明](workflow.md)，各阶段文档保留更详细的代码对应。
