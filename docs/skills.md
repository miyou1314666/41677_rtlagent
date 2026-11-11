# Skill 归属与边界

仓库编码智能体读取 `.agents/skills/` 下的十一项流程，并且只执行与当前任务相关的
流程。比赛运行时工作流与只读 RTL 知识归入 `skill/`；运行时不得扫描
`.agents/skills/`，也不得把 Git、回归、故障审计或贡献者指令加载到解题提示词。

## 比赛运行时 Skill 与知识

[RTL 解题工作流](../skill/rtl-solving-workflow/SKILL.md)负责协调预定的比赛解题
生命周期，管理阶段顺序、交接、状态转换、截止时间感知的停止决策和完成报告；
各阶段的详细规则分别归属下列运行时 Skill：

| 阶段 | 运行时 Skill | 职责 |
| --- | --- | --- |
| 0 | [运行初始化](../skill/rtl-run-initialization/SKILL.md) | 把输入来源、限制、能力、存储位置和一个只读知识快照冻结到 `SolveState` |
| 1 | [题目拆解](../skill/rtl-problem-decomposition/SKILL.md) | 生成可追溯、与实现无关的 `ProblemDefinition`，包括题目给出的行为证据 |
| 2 | [设计经验检索](../skill/rtl-design-memory-retrieval/SKILL.md) | 只选择适用且已晋升的设计模式，形成有界 `DesignGuidance` |
| 3 | [候选生成](../skill/rtl-candidate-generation/SKILL.md) | 生成、计算哈希并归档一个完整的初始 `CandidateAttempt` |
| 4 | [静态检查](../skill/rtl-static-check/SKILL.md) | 检查归档完整性、源码支持情况、顶层/模块结构和公共接口 |
| 5 | [Vivado 验证](../skill/rtl-vivado-verification/SKILL.md) | 执行已经冻结的验证计划，并保留范围明确的证据 |
| 6 | [错误经验检索](../skill/rtl-error-memory-retrieval/SKILL.md) | 针对一个归属于候选且可行动的诊断，匹配已晋升错误经验 |
| 7 | [候选修复](../skill/rtl-candidate-repair/SKILL.md) | 在不改变检查条件的前提下，生成并归档一个完整子尝试 |
| 8 | [候选选择](../skill/rtl-candidate-selection/SKILL.md) | 根据证据选择，并原子发布一个候选或规定的空结果 |
| 9 | [经验提取](../skill/rtl-experience-extraction/SKILL.md) | 发布后把净化的不可信经验候选写入已完成运行 |
| 10 | [经验晋升](../skill/rtl-experience-promotion/SKILL.md) | 在解题流程之外审查，并为后续运行原子发布新的不可变快照 |

共用的信任、证据和快照规则保存在[运行时经验策略](runtime-experience-policy.md)；
检索、提取和晋升 Skill 在各自阶段应用这些规则。

运行时 Skill 默认开启，使用 `AGENT_SKILLS=on` 开启、`off` 关闭，配置方法见
[README](../README.md)。关闭只跳过加载、附加指导和经验阶段，保留所有 Skill 文件，
并继续执行 Agent 核心检查与修复循环。

启用后，比赛求解器通过固定阶段白名单加载上述 12 项 Skill，由
[routing.py](../agent/solver/routing.py) 与 `runtime.py` 维持阶段顺序和交接。
生成与模型修复的主文件只投影各自 `Model Instructions` 阶段合同，
完整文件哈希、SolveState、候选选择和经验处置仍保留在运行归档。

领域知识另拆为 40 项小 Skill，登记在[领域目录](../skill/domain-skills.json)，
导航见[运行时 Skill 列表](../skill/README.md)。加载器先检索轻量元数据，再按肯定的题目
特征读取相关正文与依赖；生成和修复共用一个目录和不可变缓存，不重复维护领域规则。
memory/parameter、FSM/ready-valid、算术子场景、bit/symbol 序列窗口、WAIT/GAP 与
单 busy/response 重试模板分别维护，已有职责集中的 BCD、缓冲/FIFO、latch、
串行和超时规则保留各自适用条件。普通握手不触发 FIFO，parameter 不等于寻址 memory，
仅提及符号、模式或发送不等于时序序列检测。

FIFO 与保留样本窗口共用有限深度索引规则；样本历史单独说明当前输入与旧历史的映射。
串行接收组装复用位映射规则，整数除法与偶数舍入分别按明确需求检索，
通用有符号正文只维护类型、扩宽、常量和移位，不向普通定点缩放加载整数除法规则。

取消最多两个专项的限制，改由相关性、依赖闭包和现有整次上下文预算约束。
直接匹配的时序基础与 reset 规则保留；预算不足时省略完整低优先级规则及失去用途的依赖。
题面、接口、完整候选和主要诊断不截断。请求记录目录哈希、匹配/加载/投影项、
每个源文件身份与预算省略原因，详见[按需加载设计](runtime-skill-loading.md)。

`Maintainer Reference` 和参考资料不自动进入模型，运行时不扫描 `.agents/skills/`。
领域检索不增加模型调用。阶段 10 继续留在活动求解之外，不自动晋升或修改共享知识。
生成、修复以及 Skill 开/关共享同一基础 `system_policy`，开启 Skill 只追加模型执行内容。

设计检索要求具体特征相关性并按匹配强度排序、合并重复决定；验证通过的所选源码
可以产生运行内 `design_pattern` 候选，修复链可以同时产生 `error_lesson`。空发布
直接记录提取跳过，所有候选仍须在解题外审核后才能进入共享目录。

## 编码智能体 Skill

| 编码 Skill | 用途 |
| --- | --- |
| [competition-agent-ablation](../.agents/skills/competition-agent-ablation/SKILL.md) | 固定 30 题的本地比赛智能体 Skill off/on 消融、官方 L0-L3 公式折算及逐题/总分报告 |
| [git-commit-conventions](../.agents/skills/git-commit-conventions/SKILL.md) | 分支与提交流程 |
| [git-review-merge-reminders](../.agents/skills/git-review-merge-reminders/SKILL.md) | PR 与合并交接 |
| [report-materials-capture](../.agents/skills/report-materials-capture/SKILL.md) | Git 任务中全仓扫描参赛智能体内容并补齐个人报告素材 |
| [rtl-development-workflow](../.agents/skills/rtl-development-workflow/SKILL.md) | 开发阶段的 RTL 流程路由 |
| [rtl-requirements-fidelity](../.agents/skills/rtl-requirements-fidelity/SKILL.md) | 需求与证据审查 |
| [verilog-error-memory](../.agents/skills/verilog-error-memory/SKILL.md) | 开发诊断与故障记录流程 |
| [vivado-verify](../.agents/skills/vivado-verify/SKILL.md) | 开发阶段 Vivado 验证 |
| [vivado-error-repair-loop](../.agents/skills/vivado-error-repair-loop/SKILL.md) | 有界开发修复循环 |
| [verification-plots](../.agents/skills/verification-plots/SKILL.md) | 归档波形图与资源统计图 |
| [vivado-schematic-export](../.agents/skills/vivado-schematic-export/SKILL.md) | GUI 电路图导出 |

原有十四条经验的目录仍保存在[开发经验库](../.agents/skills/verilog-error-memory/references/error-memory.json)。
其验证字段保留带日期的证据和原始本地路径；这些路径不代表当前输出目录要求。
[错误经验目录](../skill/rtl-error-memory-retrieval/experiences/lessons.json)和
[设计经验目录](../skill/rtl-design-memory-retrieval/experiences/lessons.json)按类型独立维护；
错误目录由全量 closeout 同步两条经过仓库审查、范围受限的错误种子：声明语法错误、
ANSI 端口重复声明；后者支持静态门禁和 Vivado 编译两种诊断来源。同一 closeout
也会同步单独清单中已审查的 design seeds，当前默认 design 清单为空，设计目录已有
经过独立行为复核和解题外发布的 `promoted` 条目。原有八条旧 `verified` 错误记录
仍未批量迁移，也未冒充新策略要求的 `promoted` 条目。加载器从不读取开发经验库或
编码 Skill。任务失败证据保留在各自运行中；共享知识只接受显式审查发布或通过全量
回归门禁的仓库审查种子。

错误目录另含显式审查发布的带位宽负数常量语法经验。现有错误检索按静态阶段、
工具及 slang `ExpectedVectorDigits` 诊断选择，修复输入说明将进制标记后的负号移至
完整常量前并保留原位宽和数值；首版输入不加载该经验。编译器及路由验证见
[负数常量检查记录](../tests/fixtures/runtime_error_experience/negative_literal_review.json)。

结构闭合修复知识保存在同一错误目录，按 slang `ExpectedToken` 中明确的
`end`、`endcase`、`endmodule`、`endfunction`、`endtask`、`endgenerate` 报错加载。
它指导模型从内向外核对嵌套结构、按题意确认语句所属分支并修正闭合位置；
普通缺分号或括号报错不加载该知识。沿用现有诊断、完整源码和知识预算，
Skill 关闭时不附加。六类语法与实际修复输入的检查见
[闭合知识测试](../tests/integration/test_closure_knowledge.py)及
[检查记录](../tests/fixtures/runtime_error_experience/closure_review.json)。
参考外部 Verilog Skill 的语法示例后，修复指令和测试示例按本项目独立编写；
参考来源保存在检查记录中。检查通过表示编译器与加载流程验证通过，模型修复效果需另行实测。

初始化通过 `agent.context.experience` 一次读取两份目录，以有长度边界的原始内容
计算组合哈希，并严格校验条目的类型、晋升状态、证据与审查元数据后形成只读快照。
设计与错误检索各自按类型和适用条件选择少量条目，不增加模型调用。
任一目录缺失或损坏时，沿用经验不可用的处置；不会静默只加载另一份。
不再维护独立的 `rtl-knowledge` 目录、旧 `matched_lessons()` 入口或自动加载通用教程。

设计目录另含流水线数据与元信息对齐、事务FIFO回滚后恢复追加位置两条经验。
前者要求题面同时说明流水级使用旧前级、标签或元信息、有效状态；后者要求FIFO具有
已提交前缀、暂存后缀，并明确回滚删除该后缀。沿用已有特征和 `required_patterns`
筛选、需求绑定及知识预算，不因单个 pipeline 或 rollback 词就加载。知识经正常设计检索
进入生成输入；Skill关闭时不检索。本机路径、历史题号及审核信息仅保存在证据元数据，
不进入模型指导。检查点回滚若保留暂存前缀，不套用整段后缀删除规则。
加载、误选排除及prompt边界检查见
[两条设计经验测试](../tests/unit/test_promoted_pipeline_rollback.py)。

工作流保持同一边界：一次解题以后在安全发布后写入带哈希的运行内经验处置；
证据不足时明确记录 `empty`，不猜测经验。只有单独的整理操作完成校验和晋升后，
新经验才能通过 `python -B -m scripts.experience_catalog publish-reviewed` 发布；该命令要求
父快照哈希、审查者、策略版本、评价与证据引用，保存发布前后不可变快照和
`PromotionResult`。后续解题才能从新的不可变知识快照检索该经验。
每次 `agent.main` 求解结束后都会调用 `agent.run.experience_review`，把有效运行内 candidate
幂等汇总到工程根目录 `experience-review/candidates.json`；直接 CLI、`run.sh`、HTTP worker
与批量子进程使用同一边界，题集收尾只做复核。该路径可由
`FODEX_EXPERIENCE_REVIEW_ROOT` 或 `--experience-review-root` 覆盖。审查视图按 `kind`
区分类型而不按任务分组，保留 provenance、目录锁和历史快照，但不会被求解器加载，
也不改变 candidate 的信任状态。默认目录中的候选和审查历史纳入 Git 管理。
仓库维护者也可把已完成审查的有界 design/error seeds 分别登记在
`scripts/runtime_design_experience_seeds.json` 和 `scripts/runtime_error_experience_seeds.json`；
`scripts.closeout run` 仅在全部软件测试和开发现场审计通过后调用
`sync-reviewed-experience-seeds`，将两类目录作为一次事务幂等同步。该路径不读取运行内
候选，测试期间新出现的失败也不会成为共享经验。
既有设计经验可以通过同一维护工具的 `narrow-preconditions` 子命令，经过审查后
追加必需前提；它保留原经验、证据与晋升记录，并单独归档条件修订和软件验证。
该操作不能新增经验或扩大适用范围，详见[运行时经验策略](runtime-experience-policy.md)。

开发故障记录和回归日志使用源码树外的 `FODEX_INCIDENTS_DIR`。
`scripts.incident_memory` 读写开发记录；`scripts.closeout` 审计这些记录和显式选中的
开发运行。核心 Vivado 流程不导入这两个模块。`scripts.vivado_verify` 在核心命令行
之上增加开发故障捕获。保留的 `agent.vivado_agent` 入口只执行确定性流程，不会把
每个失败候选都创建成全局开发故障。

编码 Skill 发生变化后，应复核修改流程的使用者、链接和路由，并从仓库根目录
运行编码 Skill 检查器：

```sh
python3 -B .agents/skills/rtl-development-workflow/scripts/check_skill_sync.py
```

检查器验证注册表、路由标签、哈希和本地 Markdown 链接。检查通过只能说明结构
一致，不能证明流程指令本身正确。

## 运行时 Skill 内容与交接审查

[全流程关系与接口说明](skill-references/workflow.md)汇总每个阶段的输入输出、修复回路、
经验流转及当前代码的接入差距。`docs/skill-references/` 下的同名中文文件记录各项 skill
的参考资料和适配依据；英文执行规则保留在 `skill/`。这些内容说明不代表新增了 Python
路由或工具能力。

初稿内容、已加入的路由及待审核事项见[Skill 初稿与路由接入（待审核）](skill-draft.md)。
只有生成与修复投影模型执行内容；两者按题目特征检索并加载领域 Skill，其余阶段
按现有 Python 函数执行。阶段与领域 Skill 的完整文件哈希分别归档。
值/索引槽的显式打包继续由位映射 Skill 负责；计数有效事件、FIFO 请求资格、
状态更新顺序、有符号扩宽及除法异常适用性分别留在既有领域正文中。
