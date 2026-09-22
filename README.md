# Fodex

2026 年全国大学生嵌入式芯片与系统设计竞赛 FPGA 赛道 AMD 选题一（RTL Track）的本地智能体工程。

> [!IMPORTANT]
> **共用的 `adapter.py` 要正常提交，不要忽略整个 `adapter/`。**

## 更新 main 后，每个人按这几步做

1. **先保存并提交自己手上的改动**，再把最新 `main` 合并到当前任务分支；下一项任务从最新 `main` 创建新分支。
2. **在当前终端配置 Vivado 路径**，具体步骤就在下面，不用改共用代码。
3. **提交前检查文件列表**，确认没有个人工具路径、测试资料和运行产物。

## 自己的 Vivado 配置写在哪里

**adapter 把 Windows、Linux 下调用工具的差别集中处理，大家共用一份代码。** 初期 Vivado 统一安装在 Windows 中：Windows 直接调用；WSL 通过互操作启动 Windows Python，由相同的 Agent 和 adapter 调用 Windows 工具链。迁移到目标 Linux 环境后，如果系统中存在可用的 Linux Vivado，adapter 应优先调用本地工具链。个人安装路径不要写进 `adapter/adapter.py`。

### Windows / PowerShell

在仓库根目录配置完整 Vivado 安装目录，然后运行内置计数器验证：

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

本例没有开发板引脚及电平约束，DRC 板级告警会保留在结果中；本流程不包含布局布线、位流生成或上板验证。详见 [adapter 使用说明](adapter/README.md) 和 [实测记录](skill/vivado-verify/references/validation.md)。

### AI 使用规则与错误经验

AI 进行任何 RTL 创建、修改、运行或纠错任务时，先读取 [RTL 总流程 Skill](skill/rtl-development-workflow/SKILL.md)，由它动态发现当前环境和项目内可用 Skill，并编排后续阶段。执行 Vivado 时再读取 [Vivado Skill](skill/vivado-verify/SKILL.md)，通过 Agent 获取真实执行证据；若流程失败，则使用 [Vivado 错误修复循环 Skill](skill/vivado-error-repair-loop/SKILL.md) 根据日志迭代修复。根目录 [AGENTS.md](AGENTS.md) 提供项目级宪法入口。
Agent 是确定性工具执行器，不包含模型推理或自动修改 RTL；外部 AI 负责按 Skill 分析和修复，Agent 负责执行检查和阻止失败结果被当作成功。

所有 Verilog 编写、运行、编译、仿真和综合任务都使用 [Verilog 错误经验 Skill](skill/verilog-error-memory/SKILL.md)。遇错时优先查询其 [经验库](skill/verilog-error-memory/references/error-memory.json)，输出匹配关键词、处理步骤和历史记录，再将本次现场保存在 `agent/error-memory/`。新经验只有在修复并重跑验证后才补入共享库；原始现场记录仅保存在本机并被该目录的 `.gitignore` 忽略。

## 项目目录

```text
Fodex/
├─ adapter/
│  ├─ __init__.py          # adapter 包入口
│  ├─ adapter.py           # Vivado 统一调用接口
│  ├─ vivado_flow.py       # 编译、仿真、综合及证据检查
│  └─ README.md            # adapter 配置与使用说明
├─ docs/
│  ├─ Git使用与协作流程.md  # Git 命令与团队协作步骤
│  ├─ 团队工作路线.md      # 阶段目标与开发路线
│  └─ 开发环境安装说明.md  # WSL 与 Docker 环境安装
├─ agent/
│  ├─ vivado_agent.py     # Vivado 工作流命令行入口
│  ├─ error_memory.py     # 错误经验检索与失败记录
│  ├─ test_vivado_agent.py # 基础与真实 Vivado 回归测试
│  └─ error-memory/       # 本机失败现场，记录文件不提交
├─ examples/
│  ├─ counter/            # 独立示例：计数器、测试台、时序约束
│  └─ wsl-validation/     # WSL 实测扩展测试、复现和本机证据
├─ model/                 # 模型说明与相关文件
├─ serve/                 # 模型推理服务
├─ skill/
│  ├─ git-review-merge-reminders/
│  │  └─ SKILL.md         # MR/PR 前审查提醒与合并后清理提醒
│  ├─ rtl-development-workflow/
│  │  ├─ SKILL.md         # RTL 全流程编排与 Skill 动态路由
│  │  ├─ references/      # 项目 Skill 同步登记
│  │  └─ scripts/         # Skill 新增或更新检查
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
├─ run.sh                 # 项目运行入口
├─ run_baseline.sh        # Baseline 运行入口
├─ AGENTS.md               # AI 项目指引
└─ README.md               # 项目总说明
```

Agent 业务代码放在根目录的 `agent/` 中，Skill 放在 `skill/` 中；Vivado 等外部工具的调用差异集中由 `adapter/` 处理；开发环境和团队流程记录在 `docs/` 中。

## 团队协作规则

从建分支到 PR 合并、清理的具体命令见 [Git 使用与协作流程](docs/Git使用与协作流程.md)。

1. `main` 是团队共享的集成分支。当前仅有项目骨架；形成首个可运行版本后，合并到 `main` 的改动不得破坏已有功能。
2. 每位成员（包括队长）从最新 `main` 建立自己的任务分支，在分支上开发、调试和提交，不直接向 `main` 提交。分支按 `<type>/<short-kebab-purpose>` 命名，合并完成后清理，再从最新 `main` 开始下一项任务。
3. 妥善保管自己电脑上的本地仓库，不要误删其中的 `.git` 文件夹；重要阶段可把整个项目文件夹（含 `.git`）另存一份。在自己的分支上分阶段提交（commit），不要只把进度留在未提交的文件里；提交时写清改了什么，方便以后查找和恢复。
4. 当天工作结束或完成阶段性成果后，及时把个人分支推送（push）到 GitHub，并确认远端显示最新提交。本地 commit 不会自动上传；push 到个人分支也不会自动合并到 `main`。
5. 一阶段工作完成并自行验证可用后，由用户在 GitHub 网页从自己的分支向 `main` 手动创建 Pull Request（PR）。AI 检查分支实际改动和每个 commit，提供可粘贴的中文 PR 标题与描述，写明改动内容、逐条 commit 简介以及实际验证方法和结果。尚未完成的内容继续留在自己的分支。
6. 合并前，作者检查 PR 中的改动和验证结果。涉及公共接口、容器构建或入口脚本等关键改动时，建议请任一队友再看一遍；不强制要求 GitHub 的正式 Review 或 Approve。
7. AI 在推送成功后、创建 MR/PR 前，提醒一次邀请其他人审查代码和验证结果；用户仍可自行合并，无需为了这条提醒等待回复或正式审查批准。合并确认成功后，提醒清理已合并的本地和远程源分支，并切换到 `main` 拉取最新代码。清理前保留未提交或未合并的工作，提醒本身不代表自动执行删除。具体流程见 [Git 协作提醒 Skill](skill/git-review-merge-reminders/SKILL.md)。
