# Fodex

2026 年全国大学生嵌入式芯片与系统设计竞赛 FPGA 赛道 AMD 选题一（RTL Track）的本地智能体工程。

队员接受邀请后，各自克隆（Clone）本仓库到自己的电脑。克隆会自动建立各自的本地 Git 仓库并连接 GitHub，无需再执行 `git init`。

## 每个人首次拉取后要自己准备

这三个目录不会随 GitHub 克隆或更新自动出现，请在自己的项目里创建：

```text
Fodex/
├── adapter/local/     自己的 Vivado 配置脚本
├── test/              自己下载、解压的测试资料
└── output/            Agent 最终代码，供本地 Windows 验证
```

在 Fodex 根目录的 PowerShell 终端执行以下命令可创建目录（已有目录不受影响）：

```powershell
New-Item -ItemType Directory -Force -Path adapter/local, test, output | Out-Null
```

Linux 在仓库根目录执行 `mkdir -p adapter/local test output`。

Windows 用户在 `adapter/local/setup.ps1` 写自己的工具路径，然后在每次运行程序前执行 `. .\adapter\local\setup.ps1`。Linux 用户使用 `adapter/local/setup.sh` 和 `source adapter/local/setup.sh`。文件内容和验证命令见 [个人配置操作步骤](adapter/README.md#个人配置文件写在哪里)。

测试资料由各人下载到 `test/`；`output/` 初始留空，用来存放 Agent 最终选定的代码，供队员手动取出，在自己的 Windows 电脑上用 Vivado 等工具验证效果。如果 Agent 在远程环境运行，由队员自行把最终代码下载或复制到本地；GitHub 不负责传输这些被忽略的文件。`output/` 保存最终代码；Agent 试错和验证过程产生的文件按临时文件处理，不作为最终产物保存到这里。这些文件不上传 GitHub，各人自行维护和备份，不会通过 push 保存，也不会被队友的更新补齐。

## 共用接口与个人配置

`adapter/adapter.py` 和 `adapter/__init__.py` 是团队共用接口，需要提交 GitHub。不要忽略整个 `adapter/`。它们没有写死个人电脑的 Vivado 安装路径；Windows 已完成真实编译验证，Linux 尚待实机验证。

每个人通过 `FODEX_XVLOG` 或自己的 `PATH` 配置工具位置，详细步骤见 [adapter 使用说明](adapter/README.md)。本机路径、启动脚本等个人内容可放在 `adapter/local/`，该目录已被忽略，各自维护，不上传。此目录只是个人文件存放约定，adapter 不会自动读取或执行里面的配置，需自行加载启动脚本或设置环境变量。

遇到路径、安装或权限问题，先修正自己的环境配置。共用代码的问题在个人分支修复后按团队流程合并，不要把个人路径写死进共用接口。

## 本地文件与提交范围

- 根目录 `test/`：各自存放公开自测题库，以及官方允许在本地使用的测试资料。
- 根目录 `output/`：存放 Agent 最终代码，供各人手动取出或复制到本地 Windows，用 Vivado 等工具验证实际效果。这些是待人工复验的最终产物，不表示已经通过验证。验证过程产生的中间文件、波形和日志使用临时工作目录，用完可清理，不要求放进 `output/`。当前 adapter 的 xvlog 中间文件会随临时目录自动清理；手动创建的 Vivado 验证工程由各人自行清理。Agent 自动多轮试错的候选和过程日志也不属于最终输出。最终代码的写入、下载或复制由后续程序或队员执行，不会因创建此目录而自动发生。
- 这两个目录已加入 `.gitignore`，仅由各人本地维护，不提交到 GitHub，也不放进最终参赛提交包。大家的存放内容可以不同，比较结果时须确认题库版本和测试条件一致。
- 克隆或更新仓库不会下载这些本地文件，各人自行准备并备份；Git commit/push 不会备份被忽略的内容。
- `.gitignore` 只控制 Git，不会自动控制 Docker 构建或手动打包范围，最终打包时仍须检查。

## 目录说明

- `solution/`：比赛方案，包含 `agent/`、`model/`、`serve/`、`skill/`、`Dockerfile`、`run.sh`、`run_baseline.sh` 和 `REPORT.md`。
- `docs/`：学习资料和讨论记录，现有 Agent 学习资料放在 `docs/agent了解/`。
- `adapter/`：共用的跨平台工具调用接口，配置方法见 [adapter 使用说明](adapter/README.md)。
- `test/`、`output/`：仅本地使用，详见上面的提交范围说明。
- 根目录 `README.md`：项目介绍、目录说明和团队协作规则。

比赛程序和配置放入 `solution/` 对应目录；学习资料放入 `docs/`。后续容器构建以 `solution/` 为构建上下文，入口脚本也从该目录运行；目前仍是骨架，待官方镜像和程序配置完成后验证。

## 团队协作规则

1. `main` 是团队共享的集成分支。当前仅有项目骨架；形成首个可运行版本后，合并到 `main` 的改动不得破坏已有功能。
2. 每位成员（包括队长）首次参与时，从最新 `main` 建立自己的长期工作分支。分支名直接用各自名字的拼音缩写：`lxm`、`lg`、`zyl`。以后一直在自己的分支开发、调试和提交，不直接向 `main` 提交。
3. 妥善保管自己电脑上的本地仓库，不要误删其中的 `.git` 文件夹；重要阶段可把整个项目文件夹（含 `.git`）另存一份。在自己的分支上分阶段提交（commit），不要只把进度留在未提交的文件里；提交时写清改了什么，方便以后查找和恢复。
4. 当天工作结束或完成阶段性成果后，及时把个人分支推送（push）到 GitHub，并确认远端显示最新提交。本地 commit 不会自动上传；push 到个人分支也不会自动合并到 `main`。
5. 一阶段工作完成并自行验证可用后，从自己的分支向 `main` 发起 Pull Request（PR），写明改动内容、验证方法和结果。尚未完成的内容继续留在自己的分支。
6. 合并前，作者检查 PR 中的改动和验证结果。涉及公共接口、容器构建或入口脚本等关键改动时，建议请任一队友再看一遍；不强制要求 GitHub 的正式 Review 或 Approve。
7. 每次合并后，把最新 `main` 的改动同步回自己的分支，再继续下一阶段工作；个人分支长期保留。
