# Vivado 实测与复现

## 已验证环境

- 日期：2026-09-20。
- Windows，Python 3.11.9，Vivado 2026.1，SW Build 6511674。
- 安装目录：`D:/myapp/mycodeapp/vivado/2026.1/Vivado`。
- 演示器件：`xc7a35tcpg236-1`，由 `get_parts` 实际确认；不代表比赛指定器件。
- 原生 Linux 的工具选择有隔离测试，尚未在 Linux Vivado 实机运行。WSL 启动 Windows Python 调用 Windows 工具已于 2026-09-22 验证，见下文补充；Linux Python 自动回退仍未实现。

## 复现命令

在仓库根目录使用 PowerShell：

```powershell
$env:FODEX_VIVADO_ROOT = 'D:/myapp/mycodeapp/vivado/2026.1/Vivado'
python -B -m agent.vivado_agent --demo
```

标准输出默认是紧凑 JSON 摘要，保留成败与状态、当前/已完成阶段、器件与版本、告警和 DRC 数量、时序/位流结论及 `result_file`；失败时另保留错误、失败日志、命中经验 ID 和本次现场路径。完整阶段和输入证据始终写入 `result_file`，只在确需完整终端 JSON 时使用 `--full-output`。

也支持通过 `--vivado-root` 传入安装父目录，前提是其中只有一套匹配的完整工具链。
工具运行使用非图形批处理模式；不需要启动 Vivado GUI 或连接开发板。

示例输入独立存放于 `examples/counter/`，Skill 目录仅保留规范和参考资料：

- `counter.v`：4 位同步复位、带使能计数器。
- `tb_counter.sv`：67 次自检查，覆盖复位、使能关闭、连续计数、溢出和混合使能，带 2000 ns 看门狗。
- `counter.xdc`：10 ns 时钟及 1 ns 输入、输出延迟；没有开发板引脚、电平约束。

## 实测结果

`xvlog`、`xelab`、`xsim` 和 `synth_design` 均实际完成。
仿真在 676 ns 打印 `CHECKS=67`、`FODEX_TB_PASS` 并正常结束。
综合资源为 2 个 LUT、4 个寄存器、0 个锁存器。
实测综合阶段 WNS 为 2.546 ns；这不是布局布线后的时序闭合证明。

全流程成功证据目录（本机）：

```text
C:/Users/16692/AppData/Local/Temp/fodex-vivado-ucp5_8mm/
```

每次运行都会生成新的目录，终端摘要中的 `result_file` 指向当次完整证据；以上目录仅作为本次记录，可能被系统临时文件清理删除。
关键产物包括 `result.json`、各阶段 `*.console.log`、`simulation.wdb`、`synthesized.dcp`、`synthesized.v`、`utilization.rpt`、`timing_summary.rpt`、`drc.rpt`。

DRC 中保留三项板级问题：`NSTD-1`（未指定 I/O 电平）、`UCIO-1`（未绑定引脚）、`CFGBVS-1`（缺少配置电压信息）。
它们不阻止本例的行为仿真和综合，但阻止将本结果解释为“可以上板”。Agent 会输出 `passed_with_drc_findings`、`timing_closure=not_verified` 和 `bitstream_ready=false`。

## 失败经验与自动查询

共享经验由 [Verilog Error Memory Skill](../../verilog-error-memory/SKILL.md) 管理，保存在其
[error-memory.json](../../verilog-error-memory/references/error-memory.json)，包含关键词、原因、处理步骤和验证依据。
Agent 失败时使用当前日志对共享库做确定性 Top-K 匹配，不查询 `agent/error-memory/` 下的机器本地历史记录；`result.json` 的 `error_memory` 默认只写入 3 条共享经验摘要，完整经验按 ID 展开。
新失败会生成 `incident-*.json`，保存关键词、匹配经验、首批强诊断及其有限上下文组成的因果诊断窗口，以及完整日志证据位置，初始状态为 `unreviewed`。该记录仅用于本次失败的本机审计，不参与后续经验匹配。
这些实际运行记录被该目录自己的 `.gitignore` 忽略；共享经验库正常提交。

修复成功后，AI 应把本次成功证据和明确的处理步骤补回共享经验库，并更新对应现场记录的解决状态。
库中没有匹配项时应如实记录未知错误，通过日志排查后再总结，不能凭关键词自动宣称修复成功。

本次遇到的启动问题：将已经加引号的 `cmd /c` 命令作为 Python 参数列表传入，会生成字面反斜杠与引号，导致 `is not recognized as an internal or external command`。
修复为由 adapter 构造一条正确的 Windows 命令行并单独引用每个参数后，完整流程通过。
另外，当前安装的 `vivado -version` 虽然输出了版本信息，退出码为 1；预检查改为在批处理 Tcl 中调用 `version -short`、`get_parts` 并显式 `exit 0`，不把版本输出本身当作成功证据。

## 报错驱动修复闭环实测

使用 `examples/error-repair/repair_counter.v` 和
`examples/error-repair/tb_repair_counter.sv` 进行了真实故障注入与修复：

1. 初始 RTL 漏写分号。Vivado 编译输出 `[VRFC 10-4982] syntax error near 'end'`、
   `[VRFC 10-8549]` 和 `[VRFC 10-8530]`，流程在编译阶段停止。失败证据为
   `C:/Users/16692/AppData/Local/Temp/fodex-vivado-3z6zzcjd/result.json`。
2. 仅补充分号后，预检查、编译和展开通过；仿真报告
   `count mismatch: expected=2 actual=3`。根因是测试台任务在两次检查之间
   留出了额外时钟周期，使 `en` 多保持了一个上升沿。
3. 保留断言和期望值，将测试台调整为下降沿驱动、下一上升沿非阻塞赋值完成后
   采样。新一轮完整流程通过，成功证据为
   `C:/Users/16692/AppData/Local/Temp/fodex-vivado-vba6xrnr/result.json`。

最终结果为 `success=true`、`status=passed_with_drc_findings`，5 项行为检查
通过并完成综合。未提供板级 XDC，因此仍保留 `NSTD-1`、`UCIO-1` 和
`CFGBVS-1`，且结果仍为 `timing_closure=not_verified`、
`bitstream_ready=false`。

本次还观察到受限沙箱中 Vivado 预检查报 `[Common 17-356] Failed to install
all user apps` 和 `[Common 17-39]`。相同命令在允许访问用户应用缓存后通过，
因此该故障归类为执行环境权限问题，不能通过修改 RTL 解决。

## 回归验证

基础测试不启动 Vivado：

```powershell
python -B -m unittest tests.contract.test_vivado_agent -v
```

真实工具集成测试会运行实际工具并注入故障：

```powershell
$env:FODEX_TEST_VIVADO_ROOT = 'D:/myapp/mycodeapp/vivado/2026.1/Vivado'
python -B -m unittest tests.integration.test_vivado_real -v
```

真实工具用例覆盖正常全流程、无效器件、语法错误、先打印通过标志再触发 `$fatal`、直接 `$finish` 却没有完成标志。
基础用例覆盖默认摘要/显式完整输出、失败导航字段、超时终止、零退出码但日志含 Fatal、Linux 原生优先、DRC 格式验证、共享经验 Top-K 匹配和因果诊断窗口。机器本地历史现场不参与经验查询。
真实 Vivado 用例覆盖上述 5 类场景；完整 Agent 最终复跑成功。

当前统一收尾命令为 `python -B -m agent.closeout run`：控制台默认只打印测试数量、状态和跳过/失败摘要，完整输出保存在命令报告的日志中；需要逐项流式输出时使用 `--verbose`。测试失败会生成带因果诊断窗口的待处理现场记录，随后检查本地现场、共享经验关联与归档 Vivado 失败记录。仅检查现有记录可运行 `python -B -m agent.closeout check`。
需要把真实 Vivado 用例纳入收尾时，先设置 `FODEX_TEST_VIVADO_ROOT`，再运行
`python -B -m agent.closeout run --require-vivado`。未设置该变量时真实工具用例
会跳过，不能据此宣称已完成 Vivado 实机回归。

Skill 格式校验初次因缺少 `yaml` 失败；将 PyYAML 6.0.3 安装到独立临时目录，并仅为校验进程设置 `PYTHONPATH` 后通过。
该依赖只用于 Skill 校验，Agent 运行和回归测试仍只需要 Python 标准库与 Vivado。

## 2026-09-22 VCD 阶梯波形验证

使用 `mod10_pulse` 同一份 RTL、模型测试台和 XDC 重新运行 Vivado 2026.1，
新归档证据为 `runs/mod10_pulse_codex_20260922/attempts/attempt_003/verification/`。
预检查、编译、展开、仿真、综合均成功；测试台输出 `CHECKS=111` 与
`FODEX_TB_PASS`。仿真脚本先 `open_vcd simulation.vcd`，对测试台顶层执行
`log_vcd -level 1 /tb_mod10_pulse/*`，`run all` 后 `close_vcd`。
VCD 含 `clk`、`rst`、`clear`、`en`、`count` 和 `tick` 的实际变化，
终点为 1116 ns；`adapter.visualize` 使用这些事件生成阶梯波形，来源和哈希记录在
`runs/mod10_pulse_codex_20260922/visualizations/manifest.json`。
结果为 `passed_with_drc_findings`，仍保留 `NSTD-1`、`UCIO-1`、`CFGBVS-1`；
布局布线时序和上板未验证。受限环境首次预检查因已知用户应用缓存权限问题失败，
允许 Vivado 正常访问用户缓存后，同一输入和脚本的完整复跑通过。

## 2026-09-22 Vivado 原生电路图验证

先用第 3 轮归档验证导出命令，再按 `final/selection.json` 选中的第 2 轮重新导出。
当前图片与清单均关联第 2 轮 RTL 和 `synthesized.dcp`。Vivado 2026.1 GUI
脚本分别打开展开后的 RTL 视图和综合后的网表视图，并以
`write_schematic -format svg` 导出至
`runs/mod10_pulse_codex_20260922/visualizations/`：

- `rtl_schematic.svg`：包含 `RTL_EQ`、`RTL_MUX` 等展开逻辑及连线。
- `synthesis_schematic.svg`：包含 LUT、FDRE、IBUF/OBUF 等综合单元及连线。

`schematic_manifest.json` 记录 RTL、DCP、导出脚本和 SVG 的 SHA-256；
`schematic_export.tcl` 与 `schematic_export.console.log` 保留了实际执行过程。
第 2 轮 RTL 哈希与 `final/rtl/0_mod10_pulse.v` 一致，DCP 哈希与第 2 轮验证归档一致。
使用相同输入和选项再次调用 `adapter.schematic_export` 返回 `cached`。
官方命令依据：[synth_design -rtl](https://docs.amd.com/r/en-US/ug835-vivado-tcl-commands/synth_design)、
[show_schematic](https://docs.amd.com/r/en-US/ug835-vivado-tcl-commands/show_schematic)、
[write_schematic](https://docs.amd.com/r/en-US/ug835-vivado-tcl-commands/write_schematic)。

## 2026-09-22 Windows 超时清理契约

`tests.contract.test_vivado_agent.ContractTests.test_timeout_kills_process` 最初失败：
配置 1 秒超时，`duration_seconds=30.047`。独立探针确认受限环境中的
`taskkill /T /F` 返回 `ERROR: Access denied`；原适配器忽略该返回值，
又通过 `cmd.exe` 启动普通 Python `.exe`，导致等待子进程自然结束。
仅终止 `cmd.exe` 的首轮修改使临时日志仍被子进程占用，触发 `WinError 32`。

修复后仅 `.bat`/`.cmd` 使用 `cmd.exe`；超时清理记录 `cleanup_error`，
系统树清理失败时终止直接进程。8 项契约测试通过，独立探针在 1.063 秒结束
并清理临时目录；契约、可视化、归档合计 17 项回归通过，日志见
`agent/error-memory/verification-20260922-timeout-cleanup.log`。
若批处理工具的进程树清理仍被拒绝，直接进程回退不能证明所有后代已终止；
必须保留并报告 `cleanup_error`。经验已写入共享库
`windows-timeout-wrapper-cleanup`，现场记录保存在 `agent/error-memory/`。
真实 Vivado 的非法器件负例也已重跑：预检查按预期失败，测试通过；
`result.json` 的错误经验字段关联了自动生成的现场记录、
`part-not-installed` 经验和 `intentional_fault_injection=true` 测试上下文。

## 官方依据

- [AMD UG900：XSim 可执行选项](https://docs.amd.com/r/en-US/ug900-vivado-logic-simulation/xsim-Executable-Options)
- [AMD UG939：综合、检查点与报告](https://docs.amd.com/r/en-US/ug939-vivado-designing-with-ip-tutorial/Step-6-Run-Synthesis)

命令行为以本机实测为依据；不同版本或目标环境仍需重新验证。

## 2026-09-22：WSL 发起 Windows 工具链全量验证

WSL2 Ubuntu 22.04 中的仓库通过 Windows Python 3.11 启动相同 Agent；Windows Vivado 2026.1 实际执行全部 EDA 阶段。路径配置与可复制命令见 [WSL 指南](../../../docs/WSL调用Windows-Vivado.md)，用例与需求映射见 [测试记录](../../../examples/wsl-validation/README.md)。

- Windows 侧全套回归 12/12 通过（7 合同测试、5 真实工具用例），129.950 秒；WSL Linux Python 合同测试 7/7 通过。
- 扩展测试 1,957 次检查通过，64/64 状态/控制组合覆盖；预检查、编译、展开、仿真、综合全部通过。
- 演示器件 `xc7a35tcpg236-1`；2 LUT、4 寄存器、0 锁存器，综合 WNS=2.546 ns。
- `success=true`、`status=passed_with_drc_findings`；保留 NSTD-1、UCIO-1、CFGBVS-1。未运行实现、位流或硬件验证，`timing_closure=not_verified`、`bitstream_ready=false`。
- 无效器件、语法错误、通过标志后 Fatal、缺少完成标志四类故障均按预期拦截，未修改 RTL 或降低验收条件。
- 扩展完整流程原始证据：`C:/Users/16692/AppData/Local/Temp/fodex-vivado-whptfjev/result.json`；既有计数器：`C:/Users/16692/AppData/Local/Temp/fodex-vivado-d9538fxt/result.json`。
- 本机副本位于 `examples/wsl-validation/evidence/`，含日志、源文件快照/哈希、报告、WDB 和 DCP；该目录被 Git 忽略，其他成员需要复跑生成自己的证据。

此结果验证的是 WSL interop + Windows Python + Windows Vivado，不代表 Linux Python 自动调用 Windows 批处理、Linux 原生 Vivado或 Docker 工具链已通过实测。
