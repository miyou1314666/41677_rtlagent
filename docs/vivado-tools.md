# Vivado 工具与开发操作

核心 Vivado 验证属于 `agent/tools/vivado/`，原生执行属于
`agent/tools/execution/`。本指南的命令用于开发验证；绘图和 GUI 导出在
`scripts/`，不属于比赛求解循环。职责见 [整体架构](architecture.md)。

## 完整编译、仿真和综合流程

在仓库根目录执行，先将尖括号占位符替换为自己的实际安装路径：

```powershell
$env:FODEX_VIVADO_ROOT = '<盘符>:/<Vivado 安装目录>'
python -B -m scripts.vivado_verify --demo --part '<已安装演示器件>'
```

`run_flow()` 位于 `agent/tools/vivado/flow.py`，按顺序执行版本/器件预检查、`xvlog`、`xelab`、`xsim`、`synth_design`。
任意阶段失败即停止，进程退出码、错误日志、完成标志及必要产物共同决定成功，超时会终止进程树。
默认每阶段 180 秒，可通过 `--timeout` 调整到 1～3600 秒。

工具从 `--vivado-root`、`FODEX_VIVADO_ROOT` 或 `PATH` 定位，四个工具必须来自同一安装目录。
Windows Python 使用 `.bat`，Linux Python 使用原生可执行文件；没有 Linux 原生工具时会明确失败。WSL 已实测通过显式启动 Windows Python 运行同一 Agent，四个工具均由 Windows 进程调用；Linux Python 到 Windows 的自动回退仍未实现。完整步骤见 [WSL 调用 Windows Vivado](WSL调用Windows-Vivado.md)。
Linux Python 也可显式配置 `FODEX_VIVADO_BACKEND=windows`，由
`agent.bootstrap` 选择 `adapter.windows.bridge` 调 Windows worker；该模式
已经完成真实工具与取消路径验证，不是原生工具缺失时的自动回退。
完整流程不读取旧接口的 `FODEX_XVLOG`。

旧 `adapter.run_vivado` 单文件接口只转发到
`agent.tools.vivado.single_file.run_vivado`。它保留原字典返回值和分离的
标准输出/错误，使用同一原生执行清理能力；不代表完整验证。

自定义设计使用以下形式，替换为真实文件和器件；多个输入可重复传入 `--rtl`、`--tb`、`--xdc`：

```powershell
python -B -m scripts.vivado_verify --rtl design.v --tb tb_design.sv --top design --tb-top tb_design --part ACTUAL_PART --xdc timing.xdc
```

RTL 和测试台分别传入，综合只读取 RTL。当前支持独立 `.v`/`.sv` 文件，不自动收集 include、内存初始化、IP 或自定义库依赖。
测试台必须有参考检查和有限看门狗，失败使用 `$fatal`，所有检查通过后才打印 `FODEX_TB_PASS`。

每次运行复制源码到 `EDA_TMP`（未设置时为系统临时目录）并记录 SHA-256，不修改原文件。目录默认保留，终端 JSON 的 `result_file` 指向当次结果。
产物包括波形 `simulation.wdb` 和 `simulation.vcd`、`synthesized.dcp`、`synthesized.v`、资源/时序/DRC 报告和各阶段日志。仿真脚本从测试台顶层记录一级信号变化到 VCD；WDB 保留 Vivado 的完整波形数据。

失败结果的 `report.diagnostic` 是面向修复的结构化视图，不代替原始日志。它优先保留
首个 `ERROR/FATAL`、错误码、错误附近行、源码文件与行号、expected/actual；warning
只保留与失败信号或错误码相关的至多两条。DUT-only 检查从当前失败阶段提取，
DUT 候选验证不会把已通过阶段的 warning 混入摘要。需要复核或重新诊断时始终以
各阶段 `*.console.log` 为准。

Windows 下把 `EDA_TMP` 设为短英文路径，例如 `E:/Fodex-work/eda`。
Vivado 2026.1 的本机对照中，同一份 RTL 在英文工作目录综合通过，在中文工作目录
以 `0xC0000374` 异常退出。工具工作目录与结果归档目录分开配置，归档目录仍可使用中文名称。

工具进程异常退出时，核心验证器保留退出码和日志，返回 `unavailable`，求解器停止
本轮 RTL 修复。正常的许可证 `INFO` 信息不作为错误主因；带明确
`ERROR/FATAL/CRITICAL WARNING` 的普通工具失败仍按候选错误处理。

## 从归档生成辅助图片

Agent 执行这一流程时使用 [波形与资源统计图 Skill](../.agents/skills/verification-plots/SKILL.md)。

归档完成后，可选装 `matplotlib` 并从仓库根目录运行通用绘图工具：

```powershell
python -m pip install matplotlib
python -B -m scripts.visualize --run-dir <external_run_root>/<task_id> --attempt 3 --signal tb_mod10_pulse.clk --signal tb_mod10_pulse.rst --signal tb_mod10_pulse.clear --signal tb_mod10_pulse.en --signal tb_mod10_pulse.count --signal tb_mod10_pulse.tick --zoom-end-ns 260
```

默认读取 `final/selection.json` 指向的轮次；未选最终版本时用 `--attempt 1` 指定轮次。
输出到该运行目录的 `visualizations/`：完整波形 `waveform_full.png`、可选局部波形
`waveform_zoom.png`、综合网表单元数量图 `synthesis_summary.png`、来源和 SHA-256
记录 `manifest.json`。更换题目时只需更换运行目录、信号和缩放时间，不创建新的 Python 脚本。
输入和选项未变且输出哈希一致时会显示 `cached`，跳过绘图。

工具优先读取该轮 `verification/sim/` 中唯一的 `.vcd`，此时必须用重复的
`--signal` 指定要画的信号；同名信号有歧义时用完整层级名。多个 VCD 时用
`--vcd <本轮 verification/sim 内文件>` 明确选择。绘图前会对照本轮
`verification/files.json` 校验 VCD、TRACE 日志和综合网表，拒绝跨轮次或被改写的来源。
新运行的 Vivado 流程会自动导出 VCD；旧归档没有 VCD 时，工具从 `simulate.console.log` 读取测试台打印的
`TRACE time_ns=... signal=value ...` 行。TRACE 图片仅显示采样点，不代表
完整信号变化；没有 TRACE 行时会明确报错。WDB、网表和 DCP 仍以 Vivado 原件为准。
不带 `--zoom-end-ns` 重绘时会移除旧的 `waveform_zoom.png`，避免把过期局部图
误认为当前清单的输出。
综合网表图片只统计识别出的 Xilinx 单元实例，不显示真实连线，也不等同于
Vivado GUI 导出的 RTL 图。

VCD 导出命令采用 AMD [Vivado 2026.1 仿真文档](https://docs.amd.com/r/en-US/ug900-vivado-logic-simulation/Using-the-Value-Change-Dump-Feature)中的 `open_vcd`、`log_vcd`、`close_vcd` 流程。

## 导出 Vivado 原生 RTL 和综合电路图

Agent 执行这一流程时使用 [Vivado 原生电路图 Skill](../.agents/skills/vivado-schematic-export/SKILL.md)。

Vivado 验证结果归档后，在有图形桌面的机器上运行：

```powershell
python -B -m scripts.schematic_export --run-dir <external_run_root>/<task_id> --vivado-root 'D:/myapp/mycodeapp/vivado/2026.1/Vivado'
```

工具先用本轮归档 RTL 执行 `synth_design -rtl`，导出 `visualizations/rtl_schematic.svg`；
再打开同轮 `synthesized.dcp`，导出 `visualizations/synthesis_schematic.svg`。
默认使用 `final/selection.json` 选中的轮次；也可用 `--attempt <number>` 指定其他成功轮次。
两张 SVG 都由 Vivado IDE 的 `show_schematic` 和 `write_schematic` 生成，包含真实连线。
`schematic_manifest.json` 记录来源及哈希，`schematic_export.tcl` 和
`schematic_export.console.log` 保留执行证据。输入、工具脚本和输出均未变化时显示
`cached`，不再启动 Vivado。导出前会校验本轮 RTL 和 DCP 与归档哈希一致。

该导出步骤需要 Vivado GUI 环境；纯批处理模式不能创建示意图窗口。
`synthesis_summary.png` 仍是单元数量统计图，不能代替上述 Vivado 原生电路图。
详见 AMD [show_schematic](https://docs.amd.com/r/en-US/ug835-vivado-tcl-commands/show_schematic)
和 [write_schematic](https://docs.amd.com/r/en-US/ug835-vivado-tcl-commands/write_schematic) 文档。

`success=true` 仅表示行为仿真和综合通过。`NSTD-1`、`UCIO-1`、`CFGBVS-1` 板级告警会保留在 `drc_findings`，不能解释为 DRC 全通过。
其他严重 DRC 问题、无法解析的 DRC 报告都会阻止成功。综合时序报告是估计值，结果中的 `timing_closure=not_verified`、`bitstream_ready=false`。

开发验证失败由 `scripts.vivado_verify` 查询开发经验库并写入
`FODEX_INCIDENTS_DIR`。参赛任务的候选失败保留在自己的运行归档，不进入
全局开发故障队列。
需要根据 Vivado 日志反复修改并验证代码时，遵循 [Vivado 错误修复循环 Skill](../.agents/skills/vivado-error-repair-loop/SKILL.md)；同一阻塞最多进行三次未经验证的修复尝试。

实测过程见 [验证记录](../.agents/skills/vivado-verify/references/validation.md)，AI 使用规范见 [Skill](../.agents/skills/vivado-verify/SKILL.md)。
