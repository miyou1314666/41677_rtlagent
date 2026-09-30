# 平台适配与原有单文件接口

完整 Vivado 流程、绘图和原生电路图的维护命令见
[开发工具指南](../docs/vivado-tools.md)。本文件保留旧 `adapter.run_vivado`
的单文件 xvlog 兼容说明；实现已移至
`agent/tools/vivado/single_file.py`。Linux Python 到 Windows worker 的完整
流程由 `adapter/windows/` 提供，见 [WSL 指南](../docs/WSL调用Windows-Vivado.md)。

## 原有单文件编译接口

以下说明针对 `run_vivado()`；该旧接口仍只支持单文件 `xvlog`，不应替代上面的完整流程。

**共享代码提交 GitHub；个人配置和数据只留本地。** `adapter.py` 与 `__init__.py` 只保留旧单文件入口；每台电脑通过 `FODEX_XVLOG` 或 `PATH` 配置它。完整流程及 WSL 操作见 [Vivado 工具指南](../docs/vivado-tools.md)。

个人 Vivado 路径通过当前终端的环境变量配置，不在仓库中创建个人配置目录或脚本。遇到个人环境问题先调整环境变量；共用接口有问题就在个人分支修复，再按团队流程共享。正式参赛打包必须同时保留根目录的 `agent/` 和程序运行依赖的适配代码，并验证导入和完整流程。

## 本次改动

- `run_vivado(verilog_path)` 已接入实际的 `xvlog -sv` 单文件编译。
- 自动检查文件、处理路径分隔符，并将 UTF-8 RTL 文件的 CRLF/CR 换行写回为 LF。
- 工具优先使用 `FODEX_XVLOG` 指定的完整路径；未设置时从当前进程的 `PATH` 查找。
- 每次调用使用独立临时目录，收集标准输出、错误输出和退出码；编译超时为 120 秒。
- 进程启动与中断清理由 `agent/tools/execution/native.py` 执行；`EDA_TMP` 可指定外部 scratch。
- 这里只说明旧 `adapter.run_vivado`；完整验证由 `agent/tools/vivado/` 执行。

## 工具路径如何配置

不要将个人安装路径写入共用的 `adapter.py`。直接在启动 Python 或 Agent 的终端中设置环境变量。

### Windows / PowerShell

将 `FODEX_XVLOG` 设置为自己安装的 `xvlog.bat` 完整路径。下面是队长电脑的示例，其他人必须按实际位置替换：

```powershell
$env:FODEX_XVLOG = 'E:\AMD\vivado\2026.1\Vivado\bin\xvlog.bat'
```

检查工具：

```powershell
& $env:FODEX_XVLOG -version
```

接下来在这个终端启动 Python 或 Agent；新开终端需再次设置。

### Linux / WSL

本节旧单文件接口仍不将 Linux Python 直接连到 Windows `.bat`。仅把 `FODEX_XVLOG` 设置成 `/mnt/.../xvlog.bat` 无法完成跨系统调用。需要 Linux Python 调 Windows 工具时，显式选择 `FODEX_VIVADO_BACKEND=windows` 并使用 `adapter/windows/` 完整流程。

WSL 用户应按 [WSL 指南](../docs/WSL调用Windows-Vivado.md) 显式启动 Windows Python；历史完整流程结果不属于本节旧接口。

## 每个人需要配置什么

先将最新 `main` 合并到自己的工作分支，再配置本机环境。以下操作在自己机器上完成，环境变量不会通过 GitHub 自动同步。

需要可用的 Python 和 Vivado。旧接口只用 Python 标准库；可选绘图工具另需 `matplotlib`。比赛版本以组委会更正后的 2026 系列通知为准，具体小版本按通知统一；本次 Windows 实测用的是 Vivado 2026.1。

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

### 迁移后的 Linux / Bash

若迁入的 Linux 或官方环境已经安装 Linux Vivado，adapter 应优先使用本地 `xvlog`。可将示例路径替换成实际路径：

```bash
export FODEX_XVLOG="/path/to/Vivado/bin/xvlog"
"$FODEX_XVLOG" -version
```

同样在这个终端启动程序；新终端需要重新设置，或按该环境的说明配置启动脚本。Linux 工具本身须有执行权限，所需运行依赖也须已安装，adapter 不负责安装 Vivado。没有显式配置时，应先从 Linux 的 `PATH` 查找本地 `xvlog`；本地工具不可用时报告缺失；此旧接口没有 Windows 回退。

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
- 旧单文件接口不经 Windows bridge；完整桥接已经实机验证，使用独立后端配置。
- 原生 Linux 与 Windows 互操作是不同执行方式，选择方式需显式配置，不能把回退当成已支持能力。
- 本节旧接口不调用 `xelab`、`xsim` 或综合流程；需要这些能力时使用上面的 `run_flow()` / Vivado Agent。
- 当前接口仅接收单个 RTL 文件，不自动收集其他源码、头文件或 IP 依赖。
- 相对路径以 Python 进程的当前工作目录为准。当前版本不会自动把 Windows 盘符路径映射成 Linux/WSL 路径。
- 输入须为可读写的 UTF-8 文本；发现混合换行时会改写原文件。读取、解码或写入异常当前仍可能直接抛出。
- 正式打包时必须同时包含根目录的 `agent/`、`adapter/` 及其运行依赖，并验证导入方式和整个调用流程。
