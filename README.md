# Fodex

2026 年全国大学生嵌入式芯片与系统设计竞赛 FPGA 赛道 AMD 选题一（RTL Track）的本地智能体工程。目前已有 Vivado 验证、逐轮归档与可视化基础设施；模型驱动的自动生成和赛事提交入口尚未接通。

> [!IMPORTANT]
> **共享源码应纳入版本管理；不要用忽略整个目录的方式隐藏个人配置。**

## 设计与开发入口

- [宪法](AGENTS.md)：稳定的开发规则。
- [整体架构](docs/architecture.md)：职责、依赖、数据流和目标目录，当前为待审阅方案。
- [迁移计划](docs/migration-plan.md)：main、已有重构分支和本地新增实现的整合顺序。
- [技能归属](docs/skills.md)：coding agent 与参赛智能体的不同资料及当前路径。

下文命令描述当前 main 的实现。目标目录尚未迁移，不能按目标路径执行命令；
现有文件位置也不构成继续扩张旧目录职责的理由。

## 更新 main 后，每个人按这几步做

1. **先保存并提交自己手上的改动**，再把最新 `main` 合并到当前任务分支；下一项任务从最新 `main` 创建新分支。
2. **在当前终端配置 Vivado 路径**，具体步骤就在下面，不用改共用代码。
3. **涉及功能改动时运行回归与收尾检查**；提交前核对文件列表，确认没有密钥、个人配置、私有题库和运行产物；可共享的测试与夹具应提交。

## 自己的 Vivado 配置写在哪里

**adapter 把 Windows、Linux 下调用工具的差别集中处理，大家共用一份代码。** 初期 Vivado 统一安装在 Windows 中：Windows 直接调用；WSL 通过互操作启动 Windows Python，由相同的 Agent 和 adapter 调用 Windows 工具链。迁移到目标 Linux 环境后，如果系统中存在可用的 Linux Vivado，adapter 应优先调用本地工具链。个人安装路径不要写进 `adapter/adapter.py`。

### Windows / PowerShell

赛题当前要求 Vivado 2026.1。在仓库根目录配置完整安装目录，然后运行内置计数器验证：

```powershell
$env:FODEX_VIVADO_ROOT = '<盘符>:/<Vivado 安装目录>'
python -B -m agent.vivado_agent --demo
```

尖括号内容为占位符，每位成员按自己的实际安装路径替换，不要原样执行。变量对当前终端及子进程生效，新终端需要重新设置。
Agent 会依次检查版本和器件，执行编译、仿真和综合，并输出 JSON 结果。每次运行的源码副本、日志、波形、检查点和报告保存在独立系统临时目录，其位置见 `result_file`。

### Linux / WSL

WSL2 调用 Windows Vivado 已于 2026-09-22 完成实测。在 WSL 仓库根目录运行，先将下面两个路径替换为本机安装位置：

```bash
WIN_PY='/mnt/<盘符>/<Windows Python 安装目录>/python.exe'
VIVADO_WIN='<盘符>:/<Vivado 安装目录>'
"$WIN_PY" -B -m agent.vivado_agent --vivado-root "$VIVADO_WIN" --demo
```

`WIN_PY` 是 WSL 可访问的 Windows Python 可执行文件；`VIVADO_WIN` 是传给 Windows 进程的盘符路径。代码仍在 WSL，Vivado 产物在 Windows 临时目录。Linux Python 自动回退到 Windows `.bat` 尚未实现；这条已验证路线需要显式启动 Windows Python，也不代表 Docker 容器已经接通 Windows 工具。

配置、全量回归、自定义测试和排障步骤见 [WSL 调用 Windows Vivado](docs/WSL调用Windows-Vivado.md)。

迁移后的 Linux 若存在本地 Vivado，可将 `FODEX_VIVADO_ROOT` 指向 Linux 安装目录，或将同一套 `vivado`、`xvlog`、`xelab`、`xsim` 加入 `PATH`，运行相同 Agent 命令。原生 Linux 选择逻辑已有测试，实际 Linux 仿真和综合尚未验证。

> [!NOTE]
> `FODEX_VIVADO_ROOT` 配置完整流程；`FODEX_XVLOG` 仅用于原有 `run_vivado()` 单文件编译接口。原接口不代表仿真或综合通过。

## 目前做到哪一步

Windows + Vivado 2026.1 下已完成计数器的编译、行为仿真和综合。2026-09-22 从 WSL 发起的 12 项回归全部通过，新增测试完成 1,957 次自检查和 64/64 状态/控制组合覆盖；WSL 原生 Python 的 7 项合同测试也全部通过。生成了 WDB、DCP、综合网表及资源、时序、DRC 报告。示例器件为 `xc7a35tcpg236-1`，不代表比赛最终型号。

这些示例没有完整的开发板引脚及电平约束，DRC 板级告警会保留在结果中；本流程不包含布局布线、位流生成或上板验证。`run.sh` 目前为空占位，模型驱动的提交入口尚未接通；`run_baseline.sh` 已接入官方基线，见 [基线说明](docs/baseline.md)。详见 [adapter 使用说明](adapter/README.md) 和 [实测记录](skill/vivado-verify/references/validation.md)。

### 开发技能与错误经验

Coding agent 先按 [技能归属](docs/skills.md) 读完团队开发技能；进行 RTL 创建、修改、运行或纠错时，执行 [RTL 总流程 Skill](skill/rtl-development-workflow/SKILL.md)，由它协调本任务需要的验证阶段。执行 Vivado 时遵循 [Vivado Skill](skill/vivado-verify/SKILL.md)，通过 Agent 获取真实执行证据；若流程失败，则使用 [Vivado 错误修复循环 Skill](skill/vivado-error-repair-loop/SKILL.md) 根据日志迭代修复。根目录 [AGENTS.md](AGENTS.md) 提供项目级宪法入口。
归档图片分别由 [波形与资源统计图 Skill](skill/verification-plots/SKILL.md) 和
[Vivado 原生电路图 Skill](skill/vivado-schematic-export/SKILL.md) 指导。
当前 main 的 `agent.vivado_agent` 是确定性验证入口，不含模型推理或自动修改 RTL。现有九个 SKILL.md 是开发流程，不能直接作为参赛智能体的运行时技能包。

后续总控 Agent 的单题候选、模型生成记录、逐轮 Vivado 证据及最终选择使用
[单题运行产物结构](docs/运行产物结构.md)；归档接口位于 `agent/artifacts.py`。
运行时目录 `runs/` 不提交到 Git。

所有 Verilog 编写、运行、编译、仿真和综合任务都使用 [Verilog 错误经验 Skill](skill/verilog-error-memory/SKILL.md)。遇错时优先查询其 [经验库](skill/verilog-error-memory/references/error-memory.json)，输出匹配关键词、处理步骤和历史记录，再将本次现场保存在 `agent/error-memory/`。新经验只有在修复并重跑验证后才补入共享库；原始现场记录仅保存在本机并被该目录的 `.gitignore` 忽略。

## 回归与收尾检查

在仓库根目录运行：

```powershell
python -B -m agent.closeout run
```

当前 runner 从 `agent/`、`adapter/` 发现 `test_*.py` 测试（尚未迁移，新的软件测试归 `tests/`；迁移须同步更新发现逻辑并核对用例），保存完整日志，并检查本机失败现场和归档的 Vivado 失败尝试。测试命令失败会自动生成待处理现场；未处理的异常、缺少共享经验关联或复验依据的已解决记录、没有现场记录的归档失败都会让收尾检查返回非零。`expected_fault_injection` 只用于断言已经通过的故障注入测试。仅核对现有记录而不运行测试时使用 `python -B -m agent.closeout check`。

真实 Vivado 测试默认跳过。需要将它们纳入回归时，在当前终端设置测试工具路径并明确要求运行：

```powershell
$env:FODEX_TEST_VIVADO_ROOT = 'D:/myapp/mycodeapp/vivado/2026.1/Vivado'
python -B -m agent.closeout run --require-vivado
```

日志和现场保存在 `agent/error-memory/`，该目录的运行记录不提交；可复用且已验证的处理经验保存在共享 [经验库](skill/verilog-error-memory/references/error-memory.json)。收尾检查只验证记录与证据的关联，不能代替对题目要求、测试覆盖和根因的人工审查。

## 当前实现与目标归属

| 当前入口/位置 | 当前用途 | 目标归属 |
| --- | --- | --- |
| `agent/vivado_agent.py` | Vivado 验证 CLI | 薄入口调用核心工具 |
| `adapter/vivado_flow.py` | Vivado 阶段执行与结果判定 | 核心工具归 `agent/tools/`，平台机制按接口分离 |
| `agent/artifacts.py` | 逐轮源码与证据归档 | Agent 运行数据管理 |
| `agent/error_memory.py`、`agent/closeout.py` | 经验、开发现场和回归审计 | 分离运行时知识与开发维护 |
| `adapter/visualize.py`、`adapter/schematic_export.py` | 归档图片及 GUI 导出 | 开发工具，不作为解题依赖 |
| `agent/test_*.py`、`adapter/test_*.py` | 当前软件测试 | `tests/`，与 runner 一起迁移 |
| `skill/` 内九个 SKILL.md | 现有开发流程 | `.agents/skills/`；单独整理比赛技能 |
| `examples/` | RTL、测试台、约束及复现说明 | 继续作为公开示例 |
| `serve/`、`model/` | 服务占位和模型说明 | 按整体架构逐步实现 |

完整目标布局与模块依赖以 [整体架构](docs/architecture.md) 为准；
可执行命令以本页及所链接的操作指南为准。迁移状态见 [迁移计划](docs/migration-plan.md)。

## 团队协作规则

从建分支到 PR 合并、清理的具体命令见 [Git 使用与协作流程](docs/Git使用与协作流程.md)。

1. `main` 是团队共享的集成分支。现有验证、归档和绘图功能应在后续合并后继续可用；不要把尚未接通的模型推理或赛事入口写成已完成。
2. 每位成员（包括队长）从最新 `main` 建立自己的任务分支，在分支上开发、调试和提交，不直接向 `main` 提交。分支按 `<type>/<short-kebab-purpose>` 命名，合并完成后清理，再从最新 `main` 开始下一项任务。
3. 妥善保管自己电脑上的本地仓库，不要误删其中的 `.git` 文件夹；重要阶段可把整个项目文件夹（含 `.git`）另存一份。在自己的分支上分阶段提交（commit），不要只把进度留在未提交的文件里；提交时写清改了什么，方便以后查找和恢复。
4. 当天工作结束或完成阶段性成果后，及时把个人分支推送（push）到 GitHub，并确认远端显示最新提交。本地 commit 不会自动上传；push 到个人分支也不会自动合并到 `main`。
5. 一阶段工作完成并自行验证可用后，由用户在 GitHub 网页从自己的分支向 `main` 手动创建 Pull Request（PR）。AI 检查分支实际改动和每个 commit，提供可粘贴的中文 PR 标题与描述，写明改动内容、逐条 commit 简介以及实际验证方法和结果。尚未完成的内容继续留在自己的分支。
6. 合并前，作者检查 PR 中的改动和验证结果。涉及公共接口、容器构建或入口脚本等关键改动时，建议请任一队友再看一遍；不强制要求 GitHub 的正式 Review 或 Approve。
7. AI 在推送成功后、创建 MR/PR 前，提醒一次邀请其他人审查代码和验证结果；用户仍可自行合并，无需为了这条提醒等待回复或正式审查批准。合并确认成功后，提醒清理已合并的本地和远程源分支，并切换到 `main` 拉取最新代码。清理前保留未提交或未合并的工作，提醒本身不代表自动执行删除。具体流程见 [Git 协作提醒 Skill](skill/git-review-merge-reminders/SKILL.md)。
