# rtl-run-initialization 参考与适配说明

## 作用和衔接

初始化先把原题、配置、时间预算、运行目录和经验快照固定下来，再把 SolveState
交给拆题。它由宿主程序执行，不额外调用模型。题目可以只通过 prompt 给出接口。

- [主文件](../../skill/rtl-run-initialization/SKILL.md)：输入检查、归档、预算、经验快照和阶段出口。
- [交接定义](../../skill/rtl-run-initialization/references/handoff.md)：原有 SolveState JSON，字段与枚举保持不变。

## 参考资料及取舍

资料于 2026-10-03 核对。

| 资料 | 有用的部分 | 适配方式 |
| --- | --- | --- |
| [Agent Skills 格式规范](https://agentskills.io/specification) | 主文件、元数据与按需参考文件 | 主文件保留执行规则，JSON 交接细节移到 references，保持现有 skill 名称 |
| [AMD ROSS](https://github.com/Xilinx/ross-ai-assistant) | skill 与工具服务分别提供 | 明确 skill 描述规则，实际模型和验证能力由 Fodex 注入；不引入另一套 MCP 配置 |
| [Python monotonic](https://docs.python.org/3/library/time.html#time.monotonic) | 单调时钟不随系统校时回退 | 截止时间与重试预算使用同一时钟；墙上时间只用于显示和记录 |
| [NVIDIA VerilogEval](https://github.com/NVlabs/verilog-eval) | spec-to-RTL 从题目说明开始 | 初始化保留完整 prompt；参考实现和评测器留在开发评测侧 |

本阶段主要依赖项目已有运行契约，外部项目的目录、默认器件、超时和采样配置不作为本项目要求。

## 本项目的具体约定

1. 设计经验、错误经验共同形成一次运行的固定快照；快照记录两个来源的内容身份。
2. 没有可用条目的正常空库可以继续；配置的目录缺失或损坏要记录知识加载失败。
3. 调用次数与已归档候选数量分别理解：不完整回复消耗调用预算，但不会形成候选。
4. 重试沿用同一截止时间和发布预留时间。模型超时、工具超时分别受剩余预算限制。
5. 工具和器件来自配置；配置存在与工具已实际可用分别记录。

## 当前代码与待核对部分

| 项目 | 当前代码情况 |
| --- | --- |
| 初始化 | [runtime.py](../../agent/solver/runtime.py) 构建 SolveState，保存到 state/solve-state.json |
| 预算 | Limits 使用 rounds、deadline_s、reserve_s；轮次是统一循环预算，逻辑接口中的几个上限不是独立可配置预算 |
| 双目录快照 | [catalog_snapshot](../../agent/solver/stages.py) 读取配置来源、按长度区分内容、检查跨目录 ID，再保留 promoted 条目 |
| 空库策略 | 正常空库可用；读取错误令初始化 blocked。独立的禁用经验配置不能仅凭 skill 说明认定已经实现 |
| 能力记录 | 当前 verifier.stages 静态列出了 simulate，实际是否仿真仍取决于 selftest_mode 和验证路径，需要以后对齐 |
| 配置覆盖 | 目标器件、时钟和语言未完整展开到 SolveState；当前 skill 保持原字段，后续需核对配置如何传入各阶段 |
| 原始输入 | 当前主要保存 problem/interface；独立证据附件的归档与身份校验需要按实际接入补全 |

本轮只修改 skill 和说明文档。上述实现差距保留给后续路由及配置接入，不通过文档声称已经完成。
