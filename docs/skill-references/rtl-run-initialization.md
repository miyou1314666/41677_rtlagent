# 运行初始化

对应 skill：[`rtl-run-initialization`](../../skill/rtl-run-initialization/SKILL.md)。[返回流程总览](workflow.md)。

## 做什么

把题目、运行配置、时间预算、归档目录和经验快照准备好，交给拆题阶段。

## 前后怎么接

原始 prompt + 配置 → SolveState（本题运行信息）→ 题目拆解。

- 保存完整题目和接口的任务归档，在 SolveState 中记录其哈希和引用；当前不记录器件、语言、时钟或 XDC。
- 本题固定使用同一份设计、错误经验快照；空库可以继续，读取失败要记录原因。
- 生成和修复共用截止时间；模型调用次数与实际生成的候选数量分别记录。

## 当前实现与接入待办

代码入口：[runtime.py](../../agent/solver/runtime.py)、
[experience.py](../../agent/context/experience.py)。以下状态依据 2026-10-03 的代码核对。

- `runtime.py` 已创建 SolveState，保存到 `state/solve-state.json`。
- `experience.py` 严格校验两类 promoted 目录并一次冻结组合哈希、来源哈希和分类计数；
  旧格式、跨目录类型错配和重复 ID 会阻止初始化。
- 当前预算使用 rounds、deadline_s、reserve_s；skill 中的各类上限还没有全部独立配置。
- SolveState 尚未完整记录器件、时钟和语言；verifier.stages 列出的 simulate 也需要与实际验证路径对齐。
- 独立附件归档和经验禁用选项仍需按实际入口补齐。

2026-10-09 已把主 Skill 收窄为上述实际字段与门禁：不再承诺初始化阶段
校验存储、归档独立行为证据，或把器件、时钟、XDC、语言写入 SolveState；
`verifier.stages` 也明确为能力超集，不代表每次都会执行。

详细规则：[handoff.md](../../skill/rtl-run-initialization/references/handoff.md)。

## 参考资料

下表保留前期整理采用的资料和方法，便于队友回看。

| 资料 | 采用的内容 |
| --- | --- |
| [Agent Skills 格式规范](https://agentskills.io/specification) | 主文件、元数据与按需参考文件 |
| [AMD ROSS](https://github.com/Xilinx/ross-ai-assistant) | skill 与工具服务分别提供 |
| [Python monotonic](https://docs.python.org/3/library/time.html#time.monotonic) | 单调时钟不随系统校时回退 |
| [NVIDIA VerilogEval](https://github.com/NVlabs/verilog-eval) | spec-to-RTL 从题目说明开始 |
