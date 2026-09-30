# Fodex

2026 年全国大学生嵌入式芯片与系统设计竞赛 FPGA 赛道 AMD 选题一（RTL Track）的本地智能体工程。目前已有 Vivado 验证、逐轮归档与可视化基础设施；模型驱动的自动生成和赛事提交入口尚未接通。

> [!IMPORTANT]
> **共享源码应纳入版本管理；不要用忽略整个目录的方式隐藏个人配置。**

## 设计与开发入口

- [宪法](AGENTS.md)：稳定的开发规则和 metadata-first 技能路由入口。
- [整体架构](docs/architecture.md)：职责、依赖、数据流和目标目录，当前为待审阅方案。
- [迁移计划](docs/migration-plan.md)：主干、已有重构和后续实现的整合顺序。
- [技能归属](docs/skills.md)：coding agent 与参赛智能体的不同资料及当前路径。

下文命令描述当前实现。Python 测试已经迁入 `tests/`，旧的
`adapter.adapter` 单文件接口已经删除；其他目标目录尚未全部迁移，不能把
架构文档中的目标路径当作已完成实现。

## 更新 main 后，每个人按这几步做

1. **先保存并提交自己手上的改动**，再把最新 `main` 合并到当前任务分支；下一项任务从最新 `main` 创建新分支。
2. **在当前终端配置 Vivado 路径**，具体步骤就在下面，不用改共用代码。
3. **涉及功能改动时运行回归与收尾检查**；提交前核对文件列表，确认没有密钥、个人配置、私有题库和运行产物；可共享的测试与夹具应提交。

## 自己的 Vivado 配置写在哪里

完整流程当前可在 Windows 直接调用 Vivado 2026.1；WSL 通过互操作启动 Windows Python，由相同的 Agent 和 adapter 调用 Windows 工具链。迁移到目标 Linux 环境后，如果系统中存在可用的 Linux Vivado，adapter 会优先调用本地工具链。个人安装路径不要写进共用源码。

### Windows / PowerShell

在仓库根目录配置完整安装目录，然后运行内置计数器验证：

```powershell
$env:FODEX_VIVADO_ROOT = '<盘符>:/<Vivado 安装目录>'
python -B -m agent.vivado_agent --demo
```

尖括号内容为占位符，每位成员按自己的实际安装路径替换。命令默认只向终端输出紧凑 JSON 摘要；完整阶段、输入、日志和报告索引写入摘要中 `result_file` 指向的 `result.json`。只有确需在终端展开完整结果时才加 `--full-output`。

### Linux / WSL

WSL2 调用 Windows Vivado 已于 2026-09-22 完成实测。在 WSL 仓库根目录运行，先替换本机安装路径：

```bash
WIN_PY='/mnt/<盘符>/<Windows Python 安装目录>/python.exe'
VIVADO_WIN='<盘符>:/<Vivado 安装目录>'
"$WIN_PY" -B -m agent.vivado_agent --vivado-root "$VIVADO_WIN" --demo
```

`WIN_PY` 是 WSL 可访问的 Windows Python；`VIVADO_WIN` 是传给 Windows 进程的盘符路径。Linux Python 自动回退到 Windows `.bat` 尚未实现；这条路线需要显式启动 Windows Python，也不代表 Docker 已接通 Windows 工具。配置、回归、自定义测试和排障见 [WSL 调用 Windows Vivado](docs/WSL调用Windows-Vivado.md)。

Linux 若存在本地 Vivado，可将 `FODEX_VIVADO_ROOT` 指向安装目录，或将同一套 `vivado`、`xvlog`、`xelab`、`xsim` 加入 `PATH`。原生 Linux 选择逻辑已有测试，实际 Linux 仿真和综合尚未验证。

## 目前做到哪一步

Windows + Vivado 2026.1 下已完成计数器的编译、行为仿真和综合。2026-09-22 从 WSL 发起的 12 项回归全部通过，新增测试完成 1,957 次自检查和 64/64 状态/控制组合覆盖；WSL 原生 Python 的 7 项合同测试也全部通过。另有 `mod10_pulse` 示例验证逐轮归档、阶梯波形、资源统计图和 Vivado 原生 RTL/综合电路图导出。

这些示例没有完整的开发板引脚及电平约束，DRC 板级告警会保留在结果中；本流程不包含布局布线、位流生成或上板验证。`run.sh` 目前仍为空占位；`run_baseline.sh` 已接入官方 `baseline.py`，但不属于赛事正式提交入口，见 [基线说明](docs/baseline.md)。详见 [adapter 使用说明](adapter/README.md) 和 [实测记录](skill/vivado-verify/references/validation.md)。

### 开发技能与错误经验

Coding agent 每次任务先使用 [Skill 路由器](skill/skill-router/SKILL.md)，只读取包含 `name`、`trigger`、`exclude` 和 `path` 的紧凑元数据；匹配完成后只加载一个领域路由和当前阶段的一个叶子 Skill。RTL 创建、修改、运行或纠错任务进入 [RTL 总流程 Skill](skill/rtl-development-workflow/SKILL.md)，并随阶段增量切换需求、Vivado 验证或修复 Skill；自包含修复 Skill 不加载兄弟 Skill。技能受众和计划迁移位置见 [技能归属](docs/skills.md)。

归档图片分别由 [波形与资源统计图 Skill](skill/verification-plots/SKILL.md) 和 [Vivado 原生电路图 Skill](skill/vivado-schematic-export/SKILL.md) 指导。当前 `agent.vivado_agent` 是确定性验证入口，不含模型推理或自动修改 RTL；现有项目 Skill 是开发流程，不能直接当作参赛智能体的运行时技能包。

后续总控 Agent 的单题候选、模型生成记录、逐轮 Vivado 证据及最终选择使用 [单题运行产物结构](docs/运行产物结构.md)；归档接口位于 `agent/artifacts.py`，运行时目录 `runs/` 不提交到 Git。

只有观察到 Verilog、SystemVerilog 或 EDA 错误、审计当前现场，或收尾检查报告失败时，才加载 [Verilog 错误经验 Skill](skill/verilog-error-memory/SKILL.md)。遇错后通过 `agent.error_memory` 基于当前日志查询 Git 跟踪的 [共享经验库](skill/verilog-error-memory/references/error-memory.json)，默认输出 Top-K 摘要，确认候选后再按 ID 展开完整经验；机器本地现场不参与经验匹配。

## 回归与收尾检查

在仓库根目录运行：

```powershell
python -B -m agent.closeout run
```

该命令递归运行 `tests/` 下的 `unit/`、`contract/` 和 `integration/` 测试，控制台默认只显示测试数量、结果摘要和日志路径，完整输出写入日志；需要逐项输出时使用 `python -B -m agent.closeout run --verbose`。随后检查本机失败现场和归档的 Vivado 失败尝试。测试失败会自动生成待处理现场；未处理异常、缺少共享经验关联或复验依据的已解决记录、没有现场记录的归档失败都会使收尾检查返回非零。

真实 Vivado 测试默认跳过。需要纳入回归时，在当前终端设置测试工具路径：

```powershell
$env:FODEX_TEST_VIVADO_ROOT = '<盘符>:/<Vivado 安装目录>'
python -B -m agent.closeout run --require-vivado
```

日志和现场保存在 `agent/error-memory/`，该目录的运行记录不提交；可复用且已验证的处理经验保存在共享经验库。收尾检查只验证记录与证据的关联，不能代替对要求、覆盖和根因的人工审查。

## 当前实现与目标归属

| 当前入口/位置 | 当前用途 | 目标归属或状态 |
| --- | --- | --- |
| `agent/vivado_agent.py` | Vivado 验证 CLI | 薄入口调用核心工具 |
| `adapter/vivado_flow.py` | Vivado 阶段执行与结果判定 | 核心工具计划归 `agent/tools/`，平台机制按接口分离 |
| `agent/artifacts.py` | 逐轮源码与证据归档 | Agent 运行数据管理 |
| `agent/error_memory.py`、`agent/closeout.py` | 经验、开发现场和回归审计 | 后续分离运行时知识与开发维护 |
| `adapter/visualize.py`、`adapter/schematic_export.py` | 归档图片及 GUI 导出 | 开发工具，不作为解题依赖 |
| `tests/unit/`、`tests/contract/`、`tests/integration/` | 当前软件测试 | 已完成集中迁移，按依赖分层发现 |
| `skill/skill-router/` 及其他项目 Skill | 当前 coding-agent 流程 | 计划迁入 `.agents/skills/`；比赛技能单独整理 |
| `examples/` | RTL、测试台、约束及复现说明 | 继续作为公开示例 |
| `serve/`、`model/` | 服务占位和模型说明 | 按整体架构逐步实现 |

完整目标布局与模块依赖以 [整体架构](docs/architecture.md) 为准；可执行命令以本页及所链接的操作指南为准。迁移状态见 [迁移计划](docs/migration-plan.md)。

## 团队协作规则

从建分支到 PR 合并、清理的具体命令见 [Git 使用与协作流程](docs/Git使用与协作流程.md)。

1. `main` 是团队共享的集成分支。现有验证、归档和绘图功能应继续可用；不要把尚未接通的模型推理或赛事入口写成已完成。
2. 每位成员从最新 `main` 建立任务分支，在分支上开发、调试和提交，不直接向 `main` 提交。分支按 `<type>/<short-kebab-purpose>` 命名。
3. 在自己的分支上分阶段提交，不要只把进度留在未提交文件中；提交时写清改动、原因和验证。
4. 阶段性成果及时推送到个人远端分支；本地 commit 不会自动上传，push 也不会自动合并到 `main`。
5. 完成并验证后，由用户在 GitHub 网页从任务分支向 `main` 手动创建 PR。AI 可检查实际差异和 commit，提供中文 PR 标题、描述和验证结果。
6. 涉及公共接口、容器构建或入口脚本等关键改动时，建议请队友复核；用户仍可自行合并，不强制正式 Approve。
7. 合并确认后再清理源分支，并从最新 `main` 开始下一项任务。清理前保留未提交或未合并工作；具体提醒见 [Git 协作提醒 Skill](skill/git-review-merge-reminders/SKILL.md)。
