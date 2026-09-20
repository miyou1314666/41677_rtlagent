# Vivado adapter 使用说明

**共享代码提交 GitHub；个人配置和数据只留本地。** `adapter.py` 与 `__init__.py` 是共用接口，不忽略；每台电脑通过 `FODEX_XVLOG` 或 `PATH` 配置自己的 Vivado 路径，不需要改源码。

个人启动脚本、机器路径说明等可放在已忽略的 `adapter/local/`，自己维护并备份。adapter 不会自动加载该目录，需自行运行脚本或设置环境变量。根目录 `test/` 和 `output/` 也已忽略，分别用于本地测试资料和 Agent 最终代码。队员手动从 `output/` 取出最终代码，在本地 Windows 上用 Vivado 等工具验证效果；远程生成的最终文件需自行下载或复制，GitHub 不同步它们。`output/` 保存最终代码；验证中间文件、波形和日志临时处理，用完可清理，不作为最终产物。当前 adapter 会自动清理 xvlog 的临时工作目录，手动创建的 Vivado 验证文件由各人自行清理。Agent 自动多轮试错的候选和过程日志不放在 `output/`。

遇到个人环境问题先调整配置；共用接口有问题就在个人分支修复，再按团队流程共享。正式参赛打包不带这些个人文件，但必须保留程序运行依赖的适配代码；按约定移入 `solution/agent` 后还需验证导入和完整流程。

## 本次改动

- `run_vivado(verilog_path)` 已接入实际的 `xvlog -sv` 单文件编译。
- 自动检查文件、处理路径分隔符，并将 UTF-8 RTL 文件的 CRLF/CR 换行写回为 LF。
- 工具优先使用 `FODEX_XVLOG` 指定的完整路径；未设置时从当前进程的 `PATH` 查找。
- 每次调用使用独立临时目录，收集标准输出、错误输出和退出码；编译超时为 120 秒。
- 运行逻辑集中在 adapter 内部；`solution/` 的业务代码调用统一接口。

## 个人配置文件写在哪里

以下路径都相对于 Fodex 仓库根目录。先手动创建 `adapter/local/`，它已加入 `.gitignore`，不会上传 GitHub。这里只保存个人设置，不要修改共用的 `adapter.py`。

### Windows：创建 setup.ps1

新建 `adapter/local/setup.ps1`，填入自己安装的 `xvlog.bat` 完整路径。下面是队长电脑的示例，其他人必须按实际位置替换：

```powershell
$env:FODEX_XVLOG = 'E:\AMD\vivado\2026.1\Vivado\bin\xvlog.bat'
```

每次准备运行时，在 Fodex 根目录的 PowerShell 终端加载配置并检查工具：

```powershell
. .\adapter\local\setup.ps1
& $env:FODEX_XVLOG -version
```

第一个点后面有一个空格，表示把配置加载到当前终端。接下来在这个终端启动 Python 或 Agent；新开终端需再次加载。若电脑策略禁止运行 ps1，直接在当前终端粘贴脚本里的 `$env:FODEX_XVLOG = ...` 那行也可以。

### Linux：创建 setup.sh

新建 `adapter/local/setup.sh`，填入该环境里实际的 `xvlog` 路径：

```bash
export FODEX_XVLOG="/path/to/Vivado/bin/xvlog"
```

每次准备运行时，在 Fodex 根目录的 Bash 终端执行：

```bash
source adapter/local/setup.sh
"$FODEX_XVLOG" -version
```

然后在同一终端启动 Python 或 Agent。使用 `source` 加载配置脚本不要求它自身有执行权限，但 `xvlog` 必须可执行。

adapter 不会自动读取这些脚本。每个人只维护自己本地的脚本；下面直接设置环境变量的方式是另一种选择，不需要两套都配置。

## 每个人需要配置什么

先将最新 `main` 合并到自己的工作分支，再配置本机环境。以下操作在自己机器上完成，环境变量不会通过 GitHub 自动同步。

需要可用的 Python 和 Vivado。adapter 只用 Python 标准库，无需额外 pip 安装。比赛版本以组委会更正后的 2026 系列通知为准，具体小版本按通知统一；本次 Windows 实测用的是 Vivado 2026.1。

### Windows / PowerShell

在打开 Fodex 项目的终端里设置。下面是队长电脑的路径，其他人替换成自己安装目录下实际的 `xvlog.bat` 路径：

```powershell
$env:FODEX_XVLOG = 'E:\AMD\vivado\2026.1\Vivado\bin\xvlog.bat'
& $env:FODEX_XVLOG -version
```

看到工具版本信息后，在同一个终端启动 Python 或 Agent。这条设置仅对当前终端及其子进程生效；新开终端需要重新设置。

如果要保存为当前 Windows 用户的配置，在确认上述路径正确后执行：

```powershell
[Environment]::SetEnvironmentVariable('FODEX_XVLOG', $env:FODEX_XVLOG, 'User')
```

之后重新启动 VS Code，让新进程读到配置。先用同一终端运行命令验证；已有的调试进程不一定能读到刚设置的变量。

### Linux / Bash（含之后的官方环境）

将示例路径替换成环境中实际的 `xvlog` 路径：

```bash
export FODEX_XVLOG="/path/to/Vivado/bin/xvlog"
"$FODEX_XVLOG" -version
```

同样在这个终端启动程序；新终端需要重新设置，或按该环境的说明配置启动脚本。Linux 工具本身须有执行权限，所需运行依赖也须已安装，adapter 不负责安装 Vivado。

如果官方环境已经将 `xvlog` 加入 `PATH`，可以不设置 `FODEX_XVLOG`。无效的显式路径不会自动回退到其他版本：先修正它，或用 `unset FODEX_XVLOG` 取消设置。Windows 对应命令为 `Remove-Item Env:FODEX_XVLOG`（当前终端）。

## 如何调用与判断结果

从 Fodex 仓库根目录运行，确保 Python 能找到根目录的 `adapter` 包。把示例参数换成真实 RTL 文件路径：

```powershell
python -c "from adapter import run_vivado; print(run_vivado('your_design.sv'))"
```

Linux 若 Python 命令名为 `python3`，使用：

```bash
python3 -c "from adapter import run_vivado; print(run_vivado('your_design.sv'))"
```

业务代码使用同一个入口：

```python
from adapter import run_vivado

result = run_vivado(verilog_path)
```

| 字段 | 含义 |
| --- | --- |
| `success` | `True` 仅表示这次 xvlog 编译退出码为 0 |
| `returncode` | 工具退出码；文件/工具缺失、启动失败或超时时为 `None` |
| `stdout` | 标准输出，Vivado 的报错也可能出现在这里 |
| `stderr` | 标准错误或 adapter 返回的错误说明 |

Agent 应结合 `success`、`stdout` 和 `stderr` 使用反馈。不要仅检查 `stderr` 是否为空。

## 当前范围与待完成项

- 已实测：Windows + Vivado 2026.1，对正确 RTL 返回成功，对语法错误 RTL 返回失败和真实日志。
- Linux 目前仅检查过模拟调用的参数组装；尚未在真实 Linux/ROCm 官方镜像中验证。
- 当前未调用 `xelab`、`xsim` 或综合流程，编译成功不等于功能正确或可综合。后续须补充顶层模块、测试台和相关调用。
- 当前接口仅接收单个 RTL 文件，不自动收集其他源码、头文件或 IP 依赖。
- 相对路径以 Python 进程的当前工作目录为准。Windows 的盘符绝对路径不会自动映射成另一台 Linux 机器上的路径。
- 输入须为可读写的 UTF-8 文本；发现混合换行时会改写原文件。读取、解码或写入异常当前仍可能直接抛出。
- 正式打包时必须将 adapter 包含在提交物中，并验证新的导入方式和整个调用流程；不能只打包当前 `solution/` 而漏掉根目录 `adapter/`。
