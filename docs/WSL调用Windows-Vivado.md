# 在 WSL 中调用 Windows Vivado

本项目在 2026-09-22 从 WSL2 Ubuntu 22.04 成功调用 Windows Vivado 2026.1，完成编译、展开、行为仿真、综合和当时的回归测试。第一批迁移后于 2026-09-29 用同一 Windows 安装再次完成真实工具回归；下面的命令已更新到迁移后的路径。

架构融合还加入了**显式** Linux Python → Windows worker 桥接，真实测试在
2026-09-29 通过：候选 DUT 编译/展开/综合、失败反馈修复后的完整仿真与综合，
以及 Windows Job Object 对取消和心跳租约失效时的子进程回收。证据见
[融合记录](fusion-record.md)。下文原有的“直接启动 Windows Python”路线仍可用；
两种路线不能混为自动回退。

## 项目中的调用关系

```text
WSL Bash（仓库根目录）
  → Windows python.exe（WSL interop）
  → scripts.vivado_verify → agent.vivado_agent（相同仓库代码）
  → agent/tools/vivado/flow.py → agent/tools/execution/native.py
  → Windows Vivado / xvlog / xelab / xsim
  → Windows 临时目录中的日志、波形、检查点和报告
```

`scripts.vivado_verify` 在确定性核心结果之外记录开发故障；保留的
`agent.vivado_agent` 入口只执行核心流程。两者都不调用模型或自动修改 RTL。
技能归属见 [技能说明](skills.md)，模块边界见 [整体架构](architecture.md)。

显式桥接的调用关系是 `run.sh` → Linux `agent.main` → `agent.bootstrap` →
`adapter.windows.bridge` → Windows `python -m adapter.windows.worker` →
`agent.tools.vivado` → Vivado。桥接打包输入并校验 SHA-256，worker 在
Job Object 中运行工具并用心跳/取消文件约束生命周期，结果包回传后再次
核对哈希与输入来源。开发故障审计仍由 `scripts/` 显式执行。

```bash
export FODEX_VIVADO_BACKEND=windows
export FODEX_WINDOWS_PYTHON='/mnt/<盘符>/<Windows Python>/python.exe'
export FODEX_WINDOWS_VIVADO_ROOT='<盘符>:/<Vivado 安装目录>'
export TMPDIR='/tmp/<本次验证专用目录>'
python3 -B -m adapter.windows.bridge
```

工作目录由桥接保存在 `TMPDIR`，Windows EDA scratch 保存在 Windows 本地
临时目录；两者都应在源码目录之外。真实任务还需显式配置模型服务，再运行
`./run.sh <task_dir> <out_dir>`。上述探针仅发现工具，不证明器件、许可证或
完整流程通过。

Windows Python 通过 WSL 的 UNC 路径读取仓库。Agent 将输入复制到 Windows 本地临时目录后启动工具，避免 `cmd.exe` 把 UNC 当前目录重置到 Windows 目录。无需把整个仓库再复制到 Windows 盘。

| 运行方式 | 验证状态 |
| --- | --- |
| Windows Python + Windows Vivado | 2026-09-29 由 WSL 启动实测通过 |
| WSL 启动 Windows Python + Windows Vivado | 2026-09-29 迁移后完整回归 34 通过、1 项 Linux 专属跳过；此前 2026-09-22 的扩展测试另属历史记录 |
| Linux Python + Linux Vivado | 工具选择逻辑有合同测试，尚无原生工具实测 |
| Linux Python 显式桥接到 Windows worker/Vivado | 2026-09-29 候选、完整流程与取消路径实测通过 |
| Linux Python 自动回退到 Windows Vivado | 尚未实现 |
| Docker 容器调用 Windows Vivado | 本次未验证 |

本批实测使用 Windows Python 3.14.3、Vivado 2026.1 和明确指定的已安装器件
`xczu3eg-sbva484-1-e`。35 项回归中 34 项通过，唯一跳过的是 Linux
`/proc` 进程组测试；五项真实 Vivado 用例均执行。开发绘图从真实 VCD
生成波形与统计图，Vivado GUI 从已归档的检查点导出两份 SVG。原始结果、
故障注入和命令见 [第一批迁移记录](migration-plan.md)。

## 1. 配置当前终端

以下命令都从 WSL 中的 Fodex 仓库根目录执行。下面尖括号内容是占位符，必须替换成自己的实际安装路径后再执行。这些变量只在当前终端使用，不需要修改共用代码。

```bash
WIN_PY='/mnt/<盘符>/<Windows Python 安装目录>/python.exe'
VIVADO_WIN='<盘符>:/<Vivado 安装目录>'
TEST_PART='<本机已安装的演示器件>'
"$WIN_PY" --version
```

`WIN_PY` 使用 WSL 路径，因为 Bash 要启动它；`VIVADO_WIN` 使用 Windows 盘符路径，因为接收它的是 Windows Python。不要把 `/mnt/d/...` 直接作为 Windows 进程的安装路径。两者有空格时仍须保留双引号。

Windows 中需要同一套完整安装下的 `vivado.bat`、`xvlog.bat`、`xelab.bat`、`xsim.bat`，以及目标器件支持。当前 Agent 只依赖 Python 标准库。Windows Python 的可执行文件名是 `python.exe`；WSL 自带的 `python3` 不会自动获得 Windows 调用能力。

## 2. 先运行内置例子

```bash
"$WIN_PY" -B -m scripts.vivado_verify --vivado-root "$VIVADO_WIN" --demo --part "$TEST_PART"
```

该命令实际执行：器件/版本预检查 → `xvlog` 编译 → `xelab` 展开 → `xsim` 仿真 → `synth_design` 综合。任一阶段失败即停止；结果不能只看某一条成功提示。

`--demo` 原默认演示器件为 `xc7a35tcpg236-1`，但本机 Vivado 2026.1 未安装该型号；本批计数器实测明确传入 `xczu3eg-sbva484-1-e`。真实设计须明确传入实际目标器件，不能为通过测试而替换目标。每阶段默认超时 180 秒，可依据实际工作量用 `--timeout` 调整。

## 3. 运行完整回归及本次生成的测试

迁移前回归包含 7 项合同测试和 5 项真实工具测试。当前测试模块路径如下；在 Windows Python 内设置测试变量，避免依赖 Bash 环境变量跨系统传递。`TEST_PART` 必须是本机实际安装的器件；只对内置计数器演示使用合适的演示器件，不改变真实任务的目标器件：

```bash
"$WIN_PY" -B -c 'import os,runpy,sys; os.environ["FODEX_TEST_VIVADO_ROOT"]=sys.argv.pop(1); os.environ["FODEX_TEST_VIVADO_PART"]=sys.argv.pop(1); os.environ["FODEX_TEST_VIVADO_TIMEOUT"]=sys.argv.pop(1); runpy.run_module("unittest",run_name="__main__")' "$VIVADO_WIN" "$TEST_PART" 300 tests.contract.test_vivado_agent -v
```

如果没有设置 `FODEX_TEST_VIVADO_ROOT`，真实工具测试会被跳过，不能把这种结果称为全量通过。`FODEX_TEST_VIVADO_PART` 未设置时保留原演示默认值 `xc7a35tcpg236-1`；`FODEX_TEST_VIVADO_TIMEOUT` 未设置时每阶段默认 180 秒。负向测试会故意制造无效器件、语法错误、Fatal 和缺失通过标志；预期是工具流程失败、对应 unittest 用例通过。

新增扩展测试复用项目现有计数器 RTL，单独传入测试台：

```bash
"$WIN_PY" -B -m scripts.vivado_verify \
  --vivado-root "$VIVADO_WIN" \
  --rtl examples/counter/counter.v \
  --tb examples/wsl-validation/tb_counter_extended.sv \
  --top counter --tb-top tb_counter_extended \
  --part "$TEST_PART" \
  --xdc examples/counter/counter.xdc
```

测试覆盖同步复位、复位优先级、禁止计数时保持、全部 16 个状态与 4 种复位/使能组合、溢出、256 周期连续计数、64 周期保持以及 1,024 周期固定种子随机序列。测试台使用独立整数参考模型、可捕获 X/Z 的比较和 100 μs 看门狗，所有检查完成后才输出 `FODEX_TB_PASS`。

WSL 原生 Python 还可独立运行不需要 Vivado 的合同测试：

```bash
python3 -B -m unittest tests.contract.test_vivado_agent.ContractTests -v
```

## 4. 查看结果和证据

终端输出 JSON，其中 `result_file` 是当次结果路径。`stages` 应包含五个通过的阶段，`inputs` 记录原文件位置与 SHA-256。成功还要求相应日志、完成标志及非空产物满足检查。

| 文件 | 用途 |
| --- | --- |
| `result.json` | 状态、器件、版本、命令、源文件哈希和 DRC |
| `*.console.log` | 每阶段真实标准输出和错误输出 |
| `simulation.wdb` | 仿真波形 |
| `synthesized.dcp` / `synthesized.v` | 综合检查点与网表 |
| `utilization.rpt` | 资源统计 |
| `timing_summary.rpt` | 综合阶段时序估计 |
| `drc.rpt` | 保留原始 DRC 发现 |

例如 Windows 的 `C:/Users/<用户名>/AppData/Local/Temp/fodex-vivado-.../result.json`，在 WSL 中对应 `/mnt/c/Users/<用户名>/AppData/Local/Temp/fodex-vivado-.../result.json`。临时目录可能被系统清理；需要长期保留时复制证据。2026-09-22 的历史副本在 `examples/wsl-validation/evidence/`，已忽略提交，克隆仓库后不会自动获得这些文件。本批 2026-09-29 的验证产物位于工作树外，路径见 [迁移记录](migration-plan.md)。

## 5. 本次实测结论

| 项目 | 2026-09-22 结果 |
| --- | --- |
| Windows 工具链 | Vivado 2026.1，由 WSL 发起 Windows Python 3.11 进程 |
| 全套回归 | 12/12 通过，未跳过真实工具测试 |
| Linux 合同测试 | 7/7 通过 |
| 新增测试 | 1,957 次检查通过，64/64 状态/控制组合覆盖 |
| 扩展完整流程 | 预检查、编译、展开、仿真、综合全部通过 |
| 综合资源 | 2 LUT、4 寄存器、0 锁存器 |
| 综合时序估计 | WNS = 2.546 ns |
| 状态 | `success=true`，`passed_with_drc_findings` |

保留 `NSTD-1`（I/O 电平）、`UCIO-1`（引脚）和 `CFGBVS-1`（配置电压）。现有 XDC 只包含 10 ns 时钟及 1 ns 输入/输出延迟，没有实际板卡约束。本次“完整流程”指项目已有的行为仿真与综合流程；未运行布局布线、位流生成和硬件验证，`timing_closure=not_verified`、`bitstream_ready=false`。

需求到用例映射、实测日志入口见 [扩展测试记录](../examples/wsl-validation/README.md)；早期 Windows 运行及错误修复证据见 [Vivado 实测记录](../.agents/skills/vivado-verify/references/validation.md)。

## 6. 排障入口

| 现象 | 检查与处理 |
| --- | --- |
| Windows Python 无法启动 | 检查 `WIN_PY` 文件是否存在，以及当前 WSL 是否能执行 Windows `.exe`；不要转而用 Linux Python 执行 `.bat` |
| `No module named agent` | 在仓库根目录执行，确认当前解释器能读取 `agent/` 与 `adapter/` |
| `No complete native Vivado installation` | 检查是否误用了 Linux Python；本指南要求显式启动 Windows Python |
| `Requested part is not installed` | 检查所选器件及安装的器件支持，保留真实设计的目标要求 |
| cmd 提示 UNC 当前目录不受支持 | 不要直接在 WSL 仓库目录用 cmd 执行工具；使用 Agent，让工具在 Windows 临时目录运行 |
| 仿真无通过标志或出现 Fatal | 先查看仿真日志和波形，检查断言、参考模型与采样时间，不增加虚假通过标志 |
| 只有版本文字，但命令返回非零 | 使用 Agent 的批处理器件/版本预检查，不以 `vivado -version` 的文字判定可用性 |

开发 CLI 的失败记录保存在工作树外的 `FODEX_INCIDENTS_DIR`。真实工具
unittest 直接调用 `run_flow()`，并在测试中显式记录故障注入现场。判定规则见
[Vivado 工具指南](vivado-tools.md)。
