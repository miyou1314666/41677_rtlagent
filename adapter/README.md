# Vivado adapter 使用说明

本文记录现有实现的可执行接口，不规定新增代码的位置。核心工具与平台机制的
目标边界见 [整体架构](../docs/architecture.md)，当前迁移安排见
[迁移计划](../docs/migration-plan.md)。绘图与 GUI 导出属于开发工具。

## 完整编译、仿真和综合流程

在仓库根目录执行，先将尖括号占位符替换为自己的实际安装路径：

```powershell
$env:FODEX_VIVADO_ROOT = '<盘符>:/<Vivado 安装目录>'
python -B -m agent.vivado_agent --demo
```

Agent 默认打印紧凑 JSON 摘要，并始终把完整证据写入摘要中 `result_file` 指向的 `result.json`。需要把完整结果打印到终端时显式添加 `--full-output`；一般诊断先读摘要，只有判定阶段细节或追查失败时再打开完整结果和对应日志。

`run_flow()` 位于 `vivado_flow.py`，按顺序执行版本/器件预检查、`xvlog`、`xelab`、`xsim`、`synth_design`。
任意阶段失败即停止，进程退出码、错误日志、完成标志及必要产物共同决定成功，超时会终止进程树。
默认每阶段 180 秒，可通过 `--timeout` 调整到 1～3600 秒。

工具从 `--vivado-root`、`FODEX_VIVADO_ROOT` 或 `PATH` 定位，四个工具必须来自同一安装目录。
Windows 使用 `.bat`，Linux 优先使用原生可执行文件；没有 Linux 原生工具时会明确失败，目前尚未实现 WSL 到 Windows 自动回退。

自定义设计使用以下形式，替换为真实文件和器件；多个输入可重复传入 `--rtl`、`--tb`、`--xdc`：

```powershell
python -B -m agent.vivado_agent --rtl design.v --tb tb_design.sv --top design --tb-top tb_design --part ACTUAL_PART --xdc timing.xdc
```

RTL 和测试台分别传入，综合只读取 RTL。当前支持独立 `.v`/`.sv` 文件，不自动收集 include、内存初始化、IP 或自定义库依赖。
测试台必须有参考检查和有限看门狗，失败使用 `$fatal`，所有检查通过后才打印 `FODEX_TB_PASS`。

每次运行复制源码到独立系统临时目录并记录 SHA-256，不修改原文件。目录默认保留，终端 JSON 的 `result_file` 指向当次结果。
产物包括波形 `simulation.wdb` 和 `simulation.vcd`、`synthesized.dcp`、`synthesized.v`、资源/时序/DRC 报告和各阶段日志。仿真脚本从测试台顶层记录一级信号变化到 VCD；WDB 保留 Vivado 的完整波形数据。

## 从归档生成辅助图片

Agent 执行这一流程时使用 [波形与资源统计图 Skill](../skill/verification-plots/SKILL.md)。

归档完成后，可选装 `matplotlib` 并从仓库根目录运行通用绘图工具：

```powershell
python -m pip install matplotlib
python -B -m adapter.visualize --run-dir runs/mod10_pulse_codex_20260922 --attempt 3 --signal tb_mod10_pulse.clk --signal tb_mod10_pulse.rst --signal tb_mod10_pulse.clear --signal tb_mod10_pulse.en --signal tb_mod10_pulse.count --signal tb_mod10_pulse.tick --zoom-end-ns 260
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

Agent 执行这一流程时使用 [Vivado 原生电路图 Skill](../skill/vivado-schematic-export/SKILL.md)。

Vivado 验证结果归档后，在有图形桌面的机器上运行：

```powershell
python -B -m adapter.schematic_export --run-dir runs/mod10_pulse_codex_20260922 --vivado-root '<盘符>:/<Vivado 安装目录>'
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

Agent 失败时通过 `python -B -m agent.error_memory search`，基于当前错误日志查询 Git 跟踪的共享经验库；不查询机器本地的历史现场。
结果的 `error_memory` 默认只包含排序后的 3 条共享经验摘要和本次记录位置；用 `python -B -m agent.error_memory show --id ID` 展开一条完整经验。本次现场仅作为本机审计证据，初始状态为 `unreviewed`，不会参与后续经验匹配；修复并重跑验证后再补充共享经验。
需要根据 Vivado 日志反复修改并验证代码时，只加载自包含的 [Vivado 错误修复循环 Skill](../skill/vivado-error-repair-loop/SKILL.md)，不同时加载需求、验证或错误经验兄弟 Skill；同一阻塞最多进行三次未经验证的修复尝试。

实测过程见 [验证记录](../skill/vivado-verify/references/validation.md)，AI 使用规范见 [Skill](../skill/vivado-verify/SKILL.md)。
