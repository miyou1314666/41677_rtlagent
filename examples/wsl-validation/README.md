# WSL 调用 Windows Vivado 验证

本次使用 WSL interop 启动 Windows Python，再由现有 Agent 调用同一套 Windows Vivado 的四个工具。未将 `.bat` 作为 Linux 可执行文件运行，也未修改适配器。Windows Python 可以读取 WSL 仓库 UNC 路径；Vivado 工作目录由 Agent 建在 Windows 本地临时目录，以避开 cmd 不支持 UNC 当前目录的限制。

## 验收范围与用例映射

测试对象为项目已有 4 位计数器，演示器件为 `xc7a35tcpg236-1`，不是比赛目标器件。时钟约束使用已有 `examples/counter/counter.xdc`（10 ns 时钟、1 ns 输入/输出延迟）。

| ID | 要求 | 实现/验证 | 状态 |
| --- | --- | --- | --- |
| R1 | 从 WSL 调用 Windows 工具链 | Windows Python interop + 项目 Agent | 已验证 |
| R2 | 预检查、编译、展开、仿真、综合完整执行 | 原计数器及扩展测试各运行完整流程 | 已验证 |
| R3 | 同步复位、复位优先于使能、禁用保持 | 扩展测试穷举 16 状态 × 4 控制组合，并检查两时钟边沿间复位不生效 | 已验证 |
| R4 | 模 16 计数与溢出、长序列正确性 | 独立整数模型、256 连续计数、64 保持周期、1024 固定种子随机周期 | 已验证 |
| R5 | 测试可检测 X/Z、不挂起、有完成证据 | case inequality、100 us 看门狗、最终通过标志及 64/64 覆盖检查 | 已验证 |
| R6 | 全部既有回归与故障拦截 | 7 个合同测试 + 5 个真实工具测试 | 已验证 |

完整流程指项目支持的行为仿真和综合；不包含布局布线、位流生成、板级时序闭合或硬件验证。未提供板卡引脚/电平信息，保留相应 DRC。

## 团队复现（WSL 仓库根目录）

以下命令使用迁移后的路径；下方 2026-09-22 结果仍对应当时的旧入口，
本批尚未在 Windows 实机重跑。

先将尖括号占位符替换为自己的实际安装路径，再执行：

```bash
WIN_PY='/mnt/<盘符>/<Windows Python 安装目录>/python.exe'
VIVADO_WIN='<盘符>:/<Vivado 安装目录>'
"$WIN_PY" -B -c 'import os,runpy,sys; os.environ["FODEX_TEST_VIVADO_ROOT"]=sys.argv.pop(1); runpy.run_module("unittest",run_name="__main__")' "$VIVADO_WIN" tests.contract.test_vivado_agent -v
"$WIN_PY" -B -m scripts.vivado_verify \
  --vivado-root "$VIVADO_WIN" \
  --rtl examples/counter/counter.v \
  --tb examples/wsl-validation/tb_counter_extended.sv \
  --top counter --tb-top tb_counter_extended --part xc7a35tcpg236-1 \
  --xdc examples/counter/counter.xdc
```

安装路径由各成员在自己的终端配置，不写入共享代码。Agent 结果中的源文件 SHA-256、各阶段日志及 Windows 临时目录构成当次运行证据。

## 2026-09-22 实测结果

- Windows Vivado 2026.1，WSL2 Ubuntu，Windows Python 3.11；工具阶段由 Windows 原生进程执行，命令由 WSL 发起。
- Windows 回归：12/12 通过（7 项合同测试、5 项真实工具测试），129.950 秒；Linux 合同回归：7/7 通过。
- 新增测试：1,957 次自检查，64/64 状态控制组合覆盖，仿真到 19,566 ns 正常结束。
- 扩展测试预检查、编译、展开、仿真、综合均通过；`success=true`，`status=passed_with_drc_findings`。
- 综合资源：2 LUT、4 寄存器、0 锁存器。综合时序估计 WNS=2.546 ns；`timing_closure=not_verified`，`bitstream_ready=false`。
- 保留 NSTD-1（I/O 电平）、UCIO-1（引脚）、CFGBVS-1（配置电压）三项板级 DRC；没有降低检查级别。
- 故障注入均正确被拦截：无效器件停在预检查；语法错误停在编译；先报通过再触发 Fatal、未输出完成标志均停在仿真，未运行综合。这些是预期的负向用例，不是未解决的正常流程故障。
- 错误经验匹配：`part-not-installed`、`rtl-syntax-error`、`simulation-assertion-failed`、`simulation-no-completion-proof`；负向用例的原始失败通过 `remember_failure` 补记到本机 `agent/error-memory/`，保留其未修复状态，不将故意损坏的输入称为已修复。
- 本次使用 RTL 工作流、需求保真、Vivado 验证、错误经验与修复闭环技能。正常流程没有需要修复的 RTL 或工具失败，也未更改现有 RTL 和适配器。

本机证据副本在 [evidence/](evidence/)，被本目录 `.gitignore` 排除提交：包含全部六次真实流程的结果、源文件快照与哈希、控制台日志、Tcl、报告，以及成功运行的 WDB、DCP 和综合网表。Windows 原始路径仍记录在 JSON 中；可用该目录下同名文件查看复制后的证据。

- 扩展测试：[result.json](evidence/fodex-vivado-whptfjev/result.json)、[仿真日志](evidence/fodex-vivado-whptfjev/simulate.console.log)、[综合时序](evidence/fodex-vivado-whptfjev/timing_summary.rpt)。
- 原例完整流程：[result.json](evidence/fodex-vivado-d9538fxt/result.json)。
- [完整回归日志](evidence/regression.log)、[Linux 合同回归](evidence/linux-contract.log)、[各流程摘要](evidence/summary.json)。
