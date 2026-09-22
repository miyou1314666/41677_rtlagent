# Vivado adapter 使用说明

## 完整编译、仿真和综合流程

在仓库根目录执行，先将尖括号占位符替换为自己的实际安装路径：

```powershell
$env:FODEX_VIVADO_ROOT = '<盘符>:/<Vivado 安装目录>'
python -B -m agent.vivado_agent --demo
```

`run_flow()` 位于 `vivado_flow.py`，按顺序执行版本/器件预检查、`xvlog`、`xelab`、`xsim`、`synth_design`。
任意阶段失败即停止，进程退出码、错误日志、完成标志及必要产物共同决定成功，超时会终止进程树。
默认每阶段 180 秒，可通过 `--timeout` 调整到 1～3600 秒。

工具从 `--vivado-root`、`FODEX_VIVADO_ROOT` 或 `PATH` 定位，四个工具必须来自同一安装目录。
Windows Python 使用 `.bat`，Linux Python 使用原生可执行文件；没有 Linux 原生工具时会明确失败。WSL 已实测通过显式启动 Windows Python 运行同一 Agent，四个工具均由 Windows 进程调用；Linux Python 到 Windows 的自动回退仍未实现。完整步骤见 [WSL 调用 Windows Vivado](../docs/WSL调用Windows-Vivado.md)。
完整流程不读取旧接口的 `FODEX_XVLOG`。

自定义设计使用以下形式，替换为真实文件和器件；多个输入可重复传入 `--rtl`、`--tb`、`--xdc`：

```powershell
python -B -m agent.vivado_agent --rtl design.v --tb tb_design.sv --top design --tb-top tb_design --part ACTUAL_PART --xdc timing.xdc
```

RTL 和测试台分别传入，综合只读取 RTL。当前支持独立 `.v`/`.sv` 文件，不自动收集 include、内存初始化、IP 或自定义库依赖。
测试台必须有参考检查和有限看门狗，失败使用 `$fatal`，所有检查通过后才打印 `FODEX_TB_PASS`。

每次运行复制源码到独立系统临时目录并记录 SHA-256，不修改原文件。目录默认保留，终端 JSON 的 `result_file` 指向当次结果。
产物包括波形 `simulation.wdb`、`synthesized.dcp`、`synthesized.v`、资源/时序/DRC 报告和各阶段日志。

`success=true` 仅表示行为仿真和综合通过。`NSTD-1`、`UCIO-1`、`CFGBVS-1` 板级告警会保留在 `drc_findings`，不能解释为 DRC 全通过。
其他严重 DRC 问题、无法解析的 DRC 报告都会阻止成功。综合时序报告是估计值，结果中的 `timing_closure=not_verified`、`bitstream_ready=false`。

Agent 失败时先查 `skill/verilog-error-memory/references/error-memory.json`，再查 `agent/error-memory/` 的历史现场。
结果的 `error_memory` 包含关键词、解决步骤、历史记录和本次记录位置。新现场为 `unreviewed`，修复并重跑验证后再补充共享经验。
需要根据 Vivado 日志反复修改并验证代码时，遵循 [Vivado 错误修复循环 Skill](../skill/vivado-error-repair-loop/SKILL.md)；同一阻塞最多进行三次未经验证的修复尝试。

实测过程见 [验证记录](../skill/vivado-verify/references/validation.md)，AI 使用规范见 [Skill](../skill/vivado-verify/SKILL.md)。

## 原有单文件编译接口

以下说明针对 `run_vivado()`；该旧接口仍只支持单文件 `xvlog`，不应替代上面的完整流程。

**共享代码提交 GitHub；个人配置和数据只留本地。** `adapter.py` 与 `__init__.py` 是共用接口，不忽略；每台电脑通过 `FODEX_XVLOG` 或 `PATH` 配置 Vivado 路径，不需要改 Agent 业务代码。初期 Vivado 安装在 Windows 中；WSL 已验证的调用路线使用上文完整 Agent，而非本节旧接口。迁移后的 Linux 使用 Linux 本地工具链。

个人 Vivado 路径通过当前终端的环境变量配置，不在仓库中创建个人配置目录或脚本。遇到个人环境问题先调整环境变量；共用接口有问题就在个人分支修复，再按团队流程共享。正式参赛打包必须同时保留根目录的 `agent/` 和程序运行依赖的适配代码，并验证导入和完整流程。

## 本次改动

- `run_vivado(verilog_path)` 已接入实际的 `xvlog -sv` 单文件编译。
- 自动检查文件、处理路径分隔符，并将 UTF-8 RTL 文件的 CRLF/CR 换行写回为 LF。
- 工具优先使用 `FODEX_XVLOG` 指定的完整路径；未设置时从当前进程的 `PATH` 查找。
- 每次调用使用独立临时目录，收集标准输出、错误输出和退出码；编译超时为 120 秒。
- 运行逻辑集中在 adapter 内部；`agent/` 中的业务代码调用统一接口。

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

本节旧单文件接口尚未实现 Linux Python 到 Windows `.bat` 的互操作启动。仅把 `FODEX_XVLOG` 设置成 `/mnt/.../xvlog.bat` 无法完成跨系统调用。

WSL 用户应使用前文完整流程，通过 Windows Python 启动 `agent.vivado_agent`；这条路线已通过编译、展开、仿真和综合实测，配置见 [WSL 指南](../docs/WSL调用Windows-Vivado.md)。不要把完整流程的验证结果归到旧接口上。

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

### 迁移后的 Linux / Bash

若迁入的 Linux 或官方环境已经安装 Linux Vivado，adapter 应优先使用本地 `xvlog`。可将示例路径替换成实际路径：

```bash
export FODEX_XVLOG="/path/to/Vivado/bin/xvlog"
"$FODEX_XVLOG" -version
```

同样在这个终端启动程序；新终端需要重新设置，或按该环境的说明配置启动脚本。Linux 工具本身须有执行权限，所需运行依赖也须已安装，adapter 不负责安装 Vivado。没有显式配置时，应先从 Linux 的 `PATH` 查找本地 `xvlog`；本地工具不可用时，才考虑回退到 Windows 工具链。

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
- Linux/WSL 调用 Windows `xvlog.bat` 所需的路径转换和 Windows 互操作启动逻辑尚待实现及实机验证。
- 迁移后“Linux 本地 Vivado 优先、Windows Vivado 回退”的工具选择顺序尚待实现及验证。
- 本节旧接口不调用 `xelab`、`xsim` 或综合流程；需要这些能力时使用上面的 `run_flow()` / Vivado Agent。
- 当前接口仅接收单个 RTL 文件，不自动收集其他源码、头文件或 IP 依赖。
- 相对路径以 Python 进程的当前工作目录为准。当前版本不会自动把 Windows 盘符路径映射成 Linux/WSL 路径。
- 输入须为可读写的 UTF-8 文本；发现混合换行时会改写原文件。读取、解码或写入异常当前仍可能直接抛出。
- 正式打包时必须同时包含根目录的 `agent/`、`adapter/` 及其运行依赖，并验证导入方式和整个调用流程。
