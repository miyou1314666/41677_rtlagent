# Vivado adapter 使用说明

大家共用同一份 `adapter.py`。每台电脑只配置自己的工具路径，不要把个人安装路径写进源码后推送给队友。

## 本次改动

- `run_vivado(verilog_path)` 已接入实际的 `xvlog -sv` 单文件编译。
- 自动检查文件、处理路径分隔符，并将 UTF-8 RTL 文件的 CRLF/CR 换行写回为 LF。
- 工具优先使用 `FODEX_XVLOG` 指定的完整路径；未设置时从当前进程的 `PATH` 查找。
- 每次调用使用独立临时目录，收集标准输出、错误输出和退出码；编译超时为 120 秒。
- 原有 `solution/`、`docs/` 和根目录 README 未因 adapter 功能开发而修改。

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
