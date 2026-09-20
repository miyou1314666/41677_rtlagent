# Fodex

2026 年全国大学生嵌入式芯片与系统设计竞赛 FPGA 赛道 AMD 选题一（RTL Track）的本地智能体工程。

> [!IMPORTANT]
> **自己的配置、测试集和输出文件不要传到 GitHub，记得用 `.gitignore` 忽略。**
>
> 根目录的 **`test/`、`output/`** 和 **`adapter/local/`** 已经加好了，更新 main 后就会生效，不用重复添加。自己的文件放进对应目录，各自维护和备份。
>
> **共用的 `adapter.py` 要正常提交，不要忽略整个 `adapter/`。**

## 更新 main 后，每个人按这几步做

1. **先保存并提交自己手上的改动**，再把最新 `main` 合并到自己的 `lxm`、`lg` 或 `zyl` 分支，继续在个人分支干活。
2. **自己创建下面三个本地目录**。它们被 Git 忽略，克隆或更新仓库不会自动带下来。
3. **填写自己的 Vivado 配置并加载**，具体步骤就在下面，不用改共用代码。
4. **提交前看一眼文件列表**，确认没有个人配置、测试集和输出结果。额外新建的个人文件或目录，也要自行在根目录 `.gitignore` 添加对应规则。

| 自己创建的目录 | 放什么 | 上传 GitHub 吗 |
| --- | --- | --- |
| `adapter/local/` | 自己的 Vivado 路径、启动脚本等个人配置 | **不上传** |
| `test/` | 自己下载、解压的公开题库或官方允许本地使用的测试资料 | **不上传** |
| `output/` | Agent 最终选定的代码，供自己拿到 Windows 上验证效果 | **不上传** |

在 **Fodex 根目录**的 PowerShell 终端执行，可一次创建目录；已存在的目录和文件会保留：

```powershell
New-Item -ItemType Directory -Force -Path adapter/local, test, output | Out-Null
```

Linux 使用：

```bash
mkdir -p adapter/local test output
```

首次加入的队员先克隆仓库，再按上面准备。克隆会自动建立本地 Git 仓库，无需再执行 `git init`。

## 自己的 Vivado 配置写在哪里

**adapter 把 Windows、Linux 下调用工具的差别集中处理，大家共用一份代码。** 每个人只需告诉它自己电脑的 Vivado 在哪里，不要把个人安装路径写进 `adapter/adapter.py`。

### Windows：写 setup.ps1

新建 **`adapter/local/setup.ps1`**，填写自己的 `xvlog.bat` 完整路径。下面只是队长电脑的例子，其他人按自己的实际安装位置改：

```powershell
$env:FODEX_XVLOG = 'E:\AMD\vivado\2026.1\Vivado\bin\xvlog.bat'
```

每次准备运行程序时，在 **Fodex 根目录**的 PowerShell 终端执行：

```powershell
. .\adapter\local\setup.ps1
& $env:FODEX_XVLOG -version
```

**第一个点后面有空格。** 看到 Vivado 版本信息后，在同一个终端启动 Python 或 Agent。新开终端要重新加载；如果系统不允许运行 ps1，直接把脚本里的 `$env:FODEX_XVLOG = ...` 那行粘贴到终端执行也可以。

### Linux：写 setup.sh

新建 **`adapter/local/setup.sh`**，填写该环境实际的 `xvlog` 路径：

```bash
export FODEX_XVLOG="/path/to/Vivado/bin/xvlog"
```

在 **Fodex 根目录**的 Bash 终端执行：

```bash
source adapter/local/setup.sh
"$FODEX_XVLOG" -version
```

然后在同一终端启动程序，新开终端要重新加载。`xvlog` 本身必须有执行权限。

> [!NOTE]
> **这些个人脚本不会自动加载，也不会通过 GitHub 同步。** 若环境已经把 `xvlog` 加入 `PATH`，也可以直接使用；显式设置的 `FODEX_XVLOG` 优先于 `PATH`。路径或安装问题先调整自己的配置，共用代码的问题在个人分支修复后再共享。

## test、output 和临时文件怎么用

- **`test/` 自己准备**：把测试资料下载、解压到这里。大家比较结果时，先确认题库版本和测试条件一致。
- **`output/` 一开始留空**：后续放 Agent 最终选定的代码，自己手动拿到 Windows 上用 Vivado 验证。最终选定不代表一定通过验证。
- **多轮试错和验证文件临时处理**：候选代码、报错日志、波形等不作为最终代码放进 `output/`。目前 adapter 会清理自己运行 xvlog 的临时目录，手动创建的验证工程由各人清理。
- **创建目录不会自动搬文件**：后续程序要明确把最终代码写到 `output/`；如果在远程生成，就自己下载或复制到本地。

> [!IMPORTANT]
> **Git commit/push 不会备份被忽略的文件，个人配置、测试资料和结果记得自己备份。**
>
> `.gitignore` 对已经被 Git 跟踪的文件不会自动取消跟踪；如果发现个人文件之前已经上传，先检查再处理。
>
> Git 忽略不等于 Docker 或手动打包自动排除。最终提交包不要混入这些本地文件，但必须包含程序运行所需的适配代码。按约定把适配代码移入 `solution/agent` 后，还要验证导入和完整流程。

## 目前做到哪一步

目前 adapter 支持单个 RTL 文件的 **xvlog 编译检查**，已用 Windows + Vivado 2026.1 实测；Linux 还未做实机验证，仿真和综合也还没接完。赛题版本以组委会最新通知为准。详细改动、调用方式和返回字段见 [adapter 使用说明](adapter/README.md)。

## 项目目录

- `solution/`：比赛方案，含 Agent、模型说明、推理服务、技能包、容器配置、入口脚本和报告。
- `adapter/`：共用工具调用接口和说明；其中 `local/` 是各人自己的配置。
- `docs/`：学习资料和讨论记录。
- `test/`、`output/`：各人自行创建、维护的本地目录，已被 Git 忽略。

## 团队协作规则

1. `main` 是团队共享的集成分支。当前仅有项目骨架；形成首个可运行版本后，合并到 `main` 的改动不得破坏已有功能。
2. 每位成员（包括队长）首次参与时，从最新 `main` 建立自己的长期工作分支。分支名直接用各自名字的拼音缩写：`lxm`、`lg`、`zyl`。以后一直在自己的分支开发、调试和提交，不直接向 `main` 提交。
3. 妥善保管自己电脑上的本地仓库，不要误删其中的 `.git` 文件夹；重要阶段可把整个项目文件夹（含 `.git`）另存一份。在自己的分支上分阶段提交（commit），不要只把进度留在未提交的文件里；提交时写清改了什么，方便以后查找和恢复。
4. 当天工作结束或完成阶段性成果后，及时把个人分支推送（push）到 GitHub，并确认远端显示最新提交。本地 commit 不会自动上传；push 到个人分支也不会自动合并到 `main`。
5. 一阶段工作完成并自行验证可用后，从自己的分支向 `main` 发起 Pull Request（PR），写明改动内容、验证方法和结果。尚未完成的内容继续留在自己的分支。
6. 合并前，作者检查 PR 中的改动和验证结果。涉及公共接口、容器构建或入口脚本等关键改动时，建议请任一队友再看一遍；不强制要求 GitHub 的正式 Review 或 Approve。
7. 每次合并后，把最新 `main` 的改动同步回自己的分支，再继续下一阶段工作；个人分支长期保留。
