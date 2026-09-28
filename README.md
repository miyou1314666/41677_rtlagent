# Fodex

2026 年全国大学生嵌入式芯片与系统设计竞赛 FPGA 赛道 AMD 选题一（RTL Track）的本地智能体工程。目前已有 Vivado 验证、逐轮归档与可视化基础设施；模型驱动的自动生成和赛事提交入口尚未接通。

> [!IMPORTANT]
> **`adapter/` 下的共用工具代码要正常提交，不要忽略整个目录。**

## 更新 main 后，每个人按这几步做

1. **先保存并提交自己手上的改动**，再把最新 `main` 合并到当前任务分支；下一项任务从最新 `main` 创建新分支。
2. **在当前终端配置 Vivado 路径**，具体步骤就在下面，不用改共用代码。
3. **涉及功能改动时运行回归与收尾检查**；提交前核对文件列表，确认没有个人工具路径、测试资料和运行产物。

## 自己的 Vivado 配置写在哪里

**adapter 把 Windows、Linux 下调用工具的差别集中处理，大家共用一份代码。** 完整流程当前可在 Windows 直接调用 Vivado 2026.1；在 Linux 会优先查找原生 Vivado，尚不能从 WSL 自动调用 Windows 安装。个人安装路径不要写进共用源码。

### Windows / PowerShell

赛题当前要求 Vivado 2026.1。在仓库根目录配置完整安装目录，然后运行内置计数器验证：

```powershell
$env:FODEX_VIVADO_ROOT = 'D:/myapp/mycodeapp/vivado/2026.1/Vivado'
python -B -m agent.vivado_agent --demo
```

命令默认只向终端输出紧凑 JSON 摘要，完整阶段、输入、日志和报告索引仍写入摘要中 `result_file` 指向的 `result.json`；只有确需在终端展开完整结果时才加 `--full-output`。这是当前机器实测路径，其他成员按自己的安装位置修改。变量对当前终端及子进程生效，新终端需要重新设置。
Agent 会依次检查版本和器件，执行编译、仿真和综合，并输出 JSON 结果。每次运行的源码副本、日志、波形、检查点和报告保存在独立系统临时目录，其位置见 `result_file`。

### Linux / WSL

初期 Linux/WSL 调用 Windows 工具链仍是待实现目标；当前完整流程不支持从 Linux 直接执行 Windows `.bat`。目前在 Windows 端执行上述命令。

迁移后的 Linux 若存在本地 Vivado，可将 `FODEX_VIVADO_ROOT` 指向 Linux 安装目录，或将同一套 `vivado`、`xvlog`、`xelab`、`xsim` 加入 `PATH`，运行相同 Agent 命令。原生 Linux 选择逻辑已有测试，实际 Linux 仿真和综合尚未验证。

## 目前做到哪一步

Windows + Vivado 2026.1 下已实际完成计数器的编译、行为仿真和综合，67 次自检查通过，生成 WDB/VCD、DCP、综合网表及资源、时序、DRC 报告。示例器件为 `xc7a35tcpg236-1`，不代表比赛最终型号。`mod10_pulse` 示例还验证了逐轮归档、阶梯波形、资源统计图和 Vivado 原生 RTL/综合电路图的导出。

这些示例没有完整的开发板引脚及电平约束，DRC 板级告警会保留在结果中；本流程不包含布局布线、位流生成或上板验证。`run.sh` 和 `run_baseline.sh` 目前为空占位，尚不能作为赛事提交入口。详见 [adapter 使用说明](adapter/README.md) 和 [实测记录](skill/vivado-verify/references/validation.md)。

### AI 使用规则与错误经验

AI 每次任务先使用 [Skill 路由器](skill/skill-router/SKILL.md)，只读取包含 `name`、`trigger`、`exclude` 和 `path` 的紧凑元数据；匹配完成后只加载一个领域路由和当前阶段的一个叶子 Skill。RTL 创建、修改、运行或纠错任务进入 [RTL 总流程 Skill](skill/rtl-development-workflow/SKILL.md)，并随阶段增量切换需求、Vivado 验证或修复 Skill；自包含修复 Skill 不再加载兄弟 Skill。根目录 [AGENTS.md](AGENTS.md) 提供项目级路由约束。
归档图片分别由 [波形与资源统计图 Skill](skill/verification-plots/SKILL.md) 和
[Vivado 原生电路图 Skill](skill/vivado-schematic-export/SKILL.md) 指导。
Agent 是确定性工具执行器，不包含模型推理或自动修改 RTL；外部 AI 负责按 Skill 分析和修复，Agent 负责执行检查和阻止失败结果被当作成功。

后续总控 Agent 的单题候选、模型生成记录、逐轮 Vivado 证据及最终选择使用
[单题运行产物结构](docs/运行产物结构.md)；归档接口位于 `agent/artifacts.py`。
运行时目录 `runs/` 不提交到 Git。

只有观察到 Verilog、SystemVerilog 或 EDA 错误、审计当前现场，或收尾检查报告失败时，才加载 [Verilog 错误经验 Skill](skill/verilog-error-memory/SKILL.md)。遇错后通过 `agent.error_memory`，基于当前错误日志查询 Git 跟踪的 [共享经验库](skill/verilog-error-memory/references/error-memory.json)，默认输出 Top-K 经验摘要，确认候选后再按 ID 展开完整经验；不会查询机器本地的历史现场。本次现场保存在 `agent/error-memory/`，只作为本机审计证据。新经验只有在修复并重跑验证后才补入共享库；原始现场记录仅保存在本机并被该目录的 `.gitignore` 忽略。

## 回归与收尾检查

在仓库根目录运行：

```powershell
python -B -m agent.closeout run
```

该命令递归运行 `tests/` 下的 `unit/`、`contract/` 和 `integration/` 测试，控制台默认只显示测试数量、通过/失败/跳过摘要和日志路径，完整输出写入日志；需要逐项输出时使用 `python -B -m agent.closeout run --verbose`。随后检查本机失败现场和归档的 Vivado 失败尝试。测试命令失败会自动生成待处理现场；未处理的异常、缺少共享经验关联或复验依据的已解决记录、没有现场记录的归档失败都会让收尾检查返回非零。`expected_fault_injection` 只用于断言已经通过的故障注入测试。仅核对现有记录而不运行测试时使用 `python -B -m agent.closeout check`。

真实 Vivado 测试默认跳过。需要将它们纳入回归时，在当前终端设置测试工具路径并明确要求运行：

```powershell
$env:FODEX_TEST_VIVADO_ROOT = 'D:/myapp/mycodeapp/vivado/2026.1/Vivado'
python -B -m agent.closeout run --require-vivado
```

日志和现场保存在 `agent/error-memory/`，该目录的运行记录不提交；可复用且已验证的处理经验保存在共享 [经验库](skill/verilog-error-memory/references/error-memory.json)。收尾检查只验证记录与证据的关联，不能代替对题目要求、测试覆盖和根因的人工审查。

## 项目目录

```text
Fodex/
├─ adapter/
│  ├─ __init__.py          # adapter 包入口
│  ├─ vivado_flow.py       # 编译、仿真、综合及证据检查
│  ├─ visualize.py         # 归档波形与综合单元统计图
│  ├─ schematic_export.py  # Vivado 原生电路图导出
│  └─ README.md            # adapter 配置与使用说明
├─ docs/
│  ├─ Git使用与协作流程.md  # Git 命令与团队协作步骤
│  ├─ 团队工作路线.md      # 阶段目标与开发路线
│  ├─ 开发环境安装说明.md  # WSL 与 Docker 环境安装
│  └─ 运行产物结构.md      # 每题候选、验证证据与最终版本的结构
├─ agent/
│  ├─ vivado_agent.py     # Vivado 工作流命令行入口
│  ├─ artifacts.py        # 单题候选、模型记录与 Vivado 证据归档
│  ├─ error_memory.py     # 错误经验检索与失败记录
│  ├─ closeout.py          # 运行测试并检查故障经验闭环
│  └─ error-memory/       # 本机失败现场与测试日志，不提交
├─ examples/
│  ├─ counter/            # 计数器、测试台、时序约束
│  ├─ error-repair/       # 报错修复示例
│  └─ mod10_pulse/        # 模十脉冲示例
├─ model/                 # 模型说明与相关文件
├─ serve/                 # 模型推理服务占位，接口尚未实现
├─ tests/
│  ├─ unit/               # Agent 与 adapter 的快速隔离测试
│  ├─ contract/           # 不启动 Vivado 的跨模块契约测试
│  └─ integration/        # 需要显式配置的真实 Vivado 集成测试
├─ skill/
│  ├─ skill-router/
│  │  ├─ SKILL.md         # 基于紧凑元数据的项目 Skill 路由
│  │  └─ references/      # name/trigger/exclude/path 路由清单
│  ├─ git-commit-conventions/
│  │  └─ SKILL.md         # 分支与提交约定
│  ├─ git-review-merge-reminders/
│  │  └─ SKILL.md         # MR/PR 前审查提醒与合并后清理提醒
│  ├─ rtl-requirements-fidelity/
│  │  └─ SKILL.md         # 需求与验证证据对应
│  ├─ rtl-development-workflow/
│  │  ├─ SKILL.md         # RTL 全流程编排与阶段增量路由
│  │  ├─ references/      # 项目 Skill 同步登记
│  │  └─ scripts/         # Skill 新增或更新检查
│  ├─ verification-plots/
│  │  └─ SKILL.md         # 仿真波形与综合资源统计图
│  ├─ vivado-schematic-export/
│  │  └─ SKILL.md         # Vivado 原生 RTL 和综合连线图
│  ├─ verilog-error-memory/
│  │  ├─ SKILL.md         # Verilog 错误提取、匹配和经验沉淀规范
│  │  └─ references/      # Verilog 共享错误经验库
│  ├─ vivado-error-repair-loop/
│  │  └─ SKILL.md         # Vivado 报错驱动的有界修复循环
│  └─ vivado-verify/
│     ├─ SKILL.md         # AI 执行与结果判定规范
│     └─ references/      # Vivado 实测记录
├─ Dockerfile             # 比赛容器构建文件
├─ REPORT.md              # 项目报告
├─ run.sh                 # 赛事运行入口占位，尚未实现
├─ run_baseline.sh        # Baseline 入口占位，尚未实现
├─ runs/                  # 运行时生成，不提交 Git
├─ AGENTS.md               # AI 项目指引
└─ README.md               # 项目总说明
```

Agent 业务代码放在根目录的 `agent/` 中，Skill 放在 `skill/` 中；Vivado 等外部工具的调用差异集中由 `adapter/` 处理；开发环境和团队流程记录在 `docs/` 中。

## 团队协作规则

从建分支到 PR 合并、清理的具体命令见 [Git 使用与协作流程](docs/Git使用与协作流程.md)。

1. `main` 是团队共享的集成分支。现有验证、归档和绘图功能应在后续合并后继续可用；不要把尚未接通的模型推理或赛事入口写成已完成。
2. 每位成员（包括队长）从最新 `main` 建立自己的任务分支，在分支上开发、调试和提交，不直接向 `main` 提交。分支按 `<type>/<short-kebab-purpose>` 命名，合并完成后清理，再从最新 `main` 开始下一项任务。
3. 妥善保管自己电脑上的本地仓库，不要误删其中的 `.git` 文件夹；重要阶段可把整个项目文件夹（含 `.git`）另存一份。在自己的分支上分阶段提交（commit），不要只把进度留在未提交的文件里；提交时写清改了什么，方便以后查找和恢复。
4. 当天工作结束或完成阶段性成果后，及时把个人分支推送（push）到 GitHub，并确认远端显示最新提交。本地 commit 不会自动上传；push 到个人分支也不会自动合并到 `main`。
5. 一阶段工作完成并自行验证可用后，由用户在 GitHub 网页从自己的分支向 `main` 手动创建 Pull Request（PR）。AI 检查分支实际改动和每个 commit，提供可粘贴的中文 PR 标题与描述，写明改动内容、逐条 commit 简介以及实际验证方法和结果。尚未完成的内容继续留在自己的分支。
6. 合并前，作者检查 PR 中的改动和验证结果。涉及公共接口、容器构建或入口脚本等关键改动时，建议请任一队友再看一遍；不强制要求 GitHub 的正式 Review 或 Approve。
7. AI 在推送成功后、创建 MR/PR 前，提醒一次邀请其他人审查代码和验证结果；用户仍可自行合并，无需为了这条提醒等待回复或正式审查批准。合并确认成功后，提醒清理已合并的本地和远程源分支，并切换到 `main` 拉取最新代码。清理前保留未提交或未合并的工作，提醒本身不代表自动执行删除。具体流程见 [Git 协作提醒 Skill](skill/git-review-merge-reminders/SKILL.md)。
