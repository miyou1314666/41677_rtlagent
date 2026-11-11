# 第一批基础迁移

路径维护说明：下表中的历史经验文件已迁到当前错误经验目录，路径随迁移更新；
表中实施阶段和验证范围仍描述当时状态。2026-10-03 后续维护已删除八条旧
`verified` 运行时记录和旧检索入口；当前严格加载及解题外发布机制见
[skill 归属](skills.md)。下表中的“整理为 8 条”仅表示第一批迁移时的历史状态。

本节按当时范围记录已经完成的*第一批基础迁移*。后续模型、求解器、服务与
Windows 能力的融合另见[架构融合记录](fusion-record.md)。下文把这些组件称为
“后续工作”的表述只描述第一批迁移当时的状态，不代表当前代码树现状。

这是已批准[系统架构](architecture.md)的第一批实现，不是全项目重构。工作从
远端 `main` 的 `46b790676dfb678e5df685458ae198e6145c58bc` 开始，目标工作区为
`/home/yl/Fodex-agent-foundation`，分支为 `refactor/agent-foundation`。原始
`/home/yl/Fodex` 工作区继续作为含未提交改动的来源参考。`main` 前进后，基于
`8ef5d9f` 的旧方案已被替代；其中较早的阶段计数只属于历史证据，不是本批次的
验收依据。

## 范围与系统流程

当时的 `main` 已有确定性 Vivado 命令行入口和旧版单文件 xvlog 适配器，但没有
模型驱动求解器、HTTP 服务或可替换的 Windows 桥接。迁移后，命令行调用
`agent.tools.vivado.flow`。该流程发现原生工具链，通过核心执行边界运行各阶段，
并把日志与结果保存在 `EDA_TMP` 或系统临时目录。
`agent.run.artifacts.RunArtifacts` 管理逐题独立快照和经过哈希校验的验证归档。
`scripts/` 中仅供开发使用的命令消费这些核心公共 API；生产代码从不导入
`scripts/`。本批没有从本地来源工作区复制模型、服务或 Windows 实现。来源中的
`adapter.process` 清理行为，以及 `adapter.vivado_flow` 的总截止时间和临时目录
行为，只用于指导直接相关迁移。

| 原文件或符号 | 新归属 | 处理方式 | 更新后的调用方 | 行为变化 | 验证 |
| --- | --- | --- | --- | --- | --- |
| `adapter/vivado_flow.py` 中的 `discover_tools`、`read_drc`、`run_flow`、`run_stage` | `agent/tools/vivado/flow.py` | 移动实现；抽取进程启动与参数引用 | `agent.vivado_agent`、电路图导出器、契约测试 | 增加 `EDA_TMP`、可选总截止时间和执行器注入 | Vivado 契约与截止时间测试 |
| `adapter.__init__.run_flow` 和 `agent.vivado_agent.main` | 保持为薄兼容入口 | 必要的接口调整 | 已公开 Python 导入、命令行和开发包装器 | `adapter.run_flow` 转发到核心；核心命令行不再创建开发故障 | 导入身份和命令行检查 |
| `adapter/vivado_flow.py` 中的 `_command`、进程等待/清理；本地 `adapter/process.py` 中的 `execute`、`ProcessResult` | `agent/tools/execution/native.py`、`base.py` | 合并确认重复的执行路径 | Vivado 流程、执行测试 | 取消和超时时终止子进程；保留受管进程组模式 | 原生执行与中断测试 |
| `agent/artifacts.py` 中的 `RunArtifacts` | `agent/run/artifacts.py` | 移动原实现 | 归档测试，以及通过归档格式工作的开发可视化工具 | 无 | 归档契约测试 |
| `agent/closeout.py` 中的 `audit`、`run_suite`、`default_tests` | `scripts/closeout.py` | 移动并更新测试发现 | 开发命令行、收尾测试和指南 | 发现 `tests/`；开发故障/运行根目录默认位于源码外且可配置 | 收尾集成测试和命令行 |
| `agent/error_memory.py` 中的 `consult_error_memory`、`remember_failure` | `scripts/incident_memory.py` | 移动开发故障处理 | 开发 Vivado 命令行、真实工具测试和收尾检查 | 候选命令行不再创建全局开发故障；开发命令仍会显式记录 | 故障契约与收尾测试 |
| 开发目录 `skill/verilog-error-memory/references/error-memory.json` | `.agents/skills/verilog-error-memory/references/error-memory.json` | 移动原有 14 条目录 | `scripts.incident_memory`、`scripts.closeout`、编码 Skill | 保留历史证据；运行时从不读取开发目录 | 读写路径扫描与故障测试 |
| 从开发目录选出的已验证 RTL/工具经验 | `skill/rtl-error-memory-retrieval/experiences/lessons.json` | 整理为 8 条只读记录 | 仅供后续上下文集成 | 本批没有运行时加载器或写入器 | JSON 与边界检查 |
| `adapter/visualize.py`、`adapter/schematic_export.py` | `scripts/visualize.py`、`scripts/schematic_export.py` | 移动原有开发实现 | 开发命令与测试 | 清单记录改为指向新的渲染器/导出器路径 | 可视化与电路图测试 |
| 9 个 `skill/*/SKILL.md` 及注册表/检查器 | `.agents/skills/` | 移动并修正路由、引用与检查器 | 编码智能体、README、Git/EDA 指南 | Git Skill 与 RTL 工作流解耦；检查本地链接 | 编码 Skill 检查器 |
| `main` 中 5 个 `test_*.py` 模块 | `tests/unit`、`contract`、`integration` | 移动并调整导入/补丁目标 | `scripts.closeout.default_tests` | 测试 ID 只改变模块路径；实时测试接受显式安装器件和超时；一个 Windows 路径断言比较解析后路径 | 下文清单映射和 Windows 重跑 |
| 本地 `adapter.test_agent_tools.FoundationTests.test_process_timeout_and_literal_arguments` | `tests/unit/test_execution.py` | 从来源提取测试 | 原生执行器 | 无 | 完整保留原行为 |
| 既有 README、架构、Skill、WSL、Git 和归档指南 | `docs/`、README 和编码 Skill 下的维护路径 | 更新命令、链接、归属与历史标签 | 开发者 | 无运行时行为 | `scripts.check_docs_links` |
| 原先没有包边界或维护文档链接检查器 | `scripts/check_boundaries.py`、`scripts/check_docs_links.py` | 增加范围明确、仅依赖标准库的检查 | 开发验证命令 | 无生产行为 | 在工作区和干净副本中运行检查器 |

`adapter.run_vivado` 和 `adapter/adapter.py` 继续保留独立的旧版单文件 xvlog
能力，但不会复制完整流程。`adapter.run_flow` 仍是 `adapter.__init__` 的薄重导出，
因为它列在旧包的公共 `__all__` 中；只有清点并迁移下游导入后才能移除。保留的
`agent.vivado_agent` 命令行用于主 README 的历史接口和 WSL 示例。它调用新的
核心流程，并在外部使用者完成迁移、另行作出兼容性决策前继续保留。开发命令为
`python -B -m scripts.vivado_verify`，在调用同一命令行流程时增加故障记录。旧的
`agent.closeout`、`adapter.visualize` 和 `adapter.schematic_export` 模块命令在仓库
中已无活跃调用方；维护中的命令和测试均使用 `scripts.*`。带日期的历史记录仍
保留原路径作为来源证据。

必要行为变化仅限于：`EDA_TMP` 临时目录选择、可选总超时 `total_timeout`、取消时
原生进程清理、服务管理的进程组、外部开发故障存储和测试选择。归档算法、DRC
发现、通过门禁、异常到结果的转换语义和可视化输出语义均保持不变。可视化清单
现在记录新脚本路径，因此旧缓存派生产物在首次使用时会重新生成，但其来源证据
不变。

真实工具测试原默认器件 `xc7a35tcpg236-1` 未安装在这台 Windows 主机。迁移后
第一次正向运行在预检查阶段失败，原始结果保存在源码树外。测试现在接受
`FODEX_TEST_VIVADO_PART` 和 `FODEX_TEST_VIVADO_TIMEOUT`，因此该主机可以显式
使用已安装的 `xczu3eg-sbva484-1-e` 运行内置计数器，并把每阶段时限设为 300 秒。
生产器件匹配和默认超时均未改变。另一个 Windows 契约测试比较解析后的路径，
因为 Windows 可能对在 8.3 短路径下创建的临时目录返回长路径；这仍保持“同一
可执行文件”的原断言。

## 依赖方向与延后接口

第一批实际导入链为 `agent.vivado_agent → agent.tools.vivado.flow →
agent.tools.execution.native/base`；`agent.run.artifacts` 不导入仓库内其他模块。
其他导入链为 `scripts.vivado_verify → agent.vivado_agent +
scripts.incident_memory`、`scripts.closeout → scripts.incident_memory`，以及
`scripts.schematic_export → agent.tools.vivado.flow + scripts.visualize`。旧适配器
不会导入新核心。仅依赖标准库的 `python -B -m scripts.check_boundaries` 检查这些
模块是否存在禁止依赖和循环；交接前也实际导入模块。

后续求解器可以依赖模型与验证接口；启动层负责构造具体模型和平台客户端。未来
HTTP 层需要公共解题 API 与请求监管器；Windows 传输可以实现核心
`CommandExecutor` 契约。这些集成、批量评估、模型托管和 GPU 采样均不在本批
范围。官方基线继续保持隔离且不变。

## 测试清单与一一映射

迁移前，`main` 从 5 个模块收集 30 个 ID：24 项通过、6 项因环境明确跳过（5 项
真实 Vivado、1 项可选 Matplotlib）。来源工作区收集 47 个相关 ID；第一次运行
有 2 项本地 HTTP 传输失败，原因是代理变量把回环请求重定向到 502 响应。清除
代理变量后重跑同样 47 项，41 项通过、6 项跳过。本批只纳入来源执行器测试；
其中 RTL 候选、模型传输和工作区测试属于后续批次。最终清单如下；另外 4 项行为
测试覆盖执行失败、中断、工具缺失、总截止时间和临时目录隔离。没有拆分、合并、
删除或弱化任何测试。Windows 重跑发现两个仅存在于测试中的可移植性缺陷：一处
比较短/长路径拼写，另一处 5 毫秒墙钟截止时间在 Windows 文件暂存期间耗尽。
前者现比较解析后的路径；后者在第一个模拟阶段后推进注入时钟。两个断言都保留
原行为要求，并在 Linux 和 Windows 上通过。

| 原收集测试 ID | 新收集测试 ID |
| --- | --- |
| `agent.test_artifacts.RunArtifactsTests.test_changed_archive_snapshot_cannot_be_selected` | `tests.contract.test_artifacts.RunArtifactsTests.test_changed_archive_snapshot_cannot_be_selected` |
| `agent.test_artifacts.RunArtifactsTests.test_changed_verification_evidence_cannot_be_selected` | `tests.contract.test_artifacts.RunArtifactsTests.test_changed_verification_evidence_cannot_be_selected` |
| `agent.test_artifacts.RunArtifactsTests.test_failed_attempt_cannot_be_selected` | `tests.contract.test_artifacts.RunArtifactsTests.test_failed_attempt_cannot_be_selected` |
| `agent.test_artifacts.RunArtifactsTests.test_repair_attempt_preserves_failure_after_reopening_archive` | `tests.contract.test_artifacts.RunArtifactsTests.test_repair_attempt_preserves_failure_after_reopening_archive` |
| `agent.test_artifacts.RunArtifactsTests.test_source_order_is_part_of_candidate_identity` | `tests.contract.test_artifacts.RunArtifactsTests.test_source_order_is_part_of_candidate_identity` |
| `agent.test_artifacts.RunArtifactsTests.test_verified_candidate_and_testbench_origin_reach_final` | `tests.contract.test_artifacts.RunArtifactsTests.test_verified_candidate_and_testbench_origin_reach_final` |
| `agent.test_artifacts.RunArtifactsTests.test_wrong_source_hash_cannot_be_linked_to_candidate` | `tests.contract.test_artifacts.RunArtifactsTests.test_wrong_source_hash_cannot_be_linked_to_candidate` |
| `agent.test_closeout.CloseoutTests.test_archived_failed_vivado_result_requires_incident` | `tests.integration.test_closeout.CloseoutTests.test_archived_failed_vivado_result_requires_incident` |
| `agent.test_closeout.CloseoutTests.test_expected_fault_injection_needs_post_assertion_evidence` | `tests.integration.test_closeout.CloseoutTests.test_expected_fault_injection_needs_post_assertion_evidence` |
| `agent.test_closeout.CloseoutTests.test_failed_unittest_is_logged_and_blocks_closeout` | `tests.integration.test_closeout.CloseoutTests.test_failed_unittest_is_logged_and_blocks_closeout` |
| `agent.test_closeout.CloseoutTests.test_real_test_marks_expected_result_after_assertions` | `tests.integration.test_closeout.CloseoutTests.test_real_test_marks_expected_result_after_assertions` |
| `agent.test_closeout.CloseoutTests.test_resolved_incident_requires_explicit_verified_lesson` | `tests.integration.test_closeout.CloseoutTests.test_resolved_incident_requires_explicit_verified_lesson` |
| `agent.test_vivado_agent.ContractTests.test_drc_summary_preserves_board_findings` | `tests.contract.test_vivado_agent.ContractTests.test_drc_summary_preserves_board_findings` |
| `agent.test_vivado_agent.ContractTests.test_error_memory_matches_lesson_and_previous_incident` | `tests.contract.test_vivado_agent.ContractTests.test_error_memory_matches_lesson_and_previous_incident` |
| `agent.test_vivado_agent.ContractTests.test_fatal_text_blocks_zero_exit` | `tests.contract.test_vivado_agent.ContractTests.test_fatal_text_blocks_zero_exit` |
| `agent.test_vivado_agent.ContractTests.test_native_linux_precedes_windows_install` | `tests.contract.test_vivado_agent.ContractTests.test_native_linux_precedes_windows_install` |
| `agent.test_vivado_agent.ContractTests.test_timeout_cleanup_diagnostic_reaches_incident` | `tests.contract.test_vivado_agent.ContractTests.test_timeout_cleanup_diagnostic_reaches_incident` |
| `agent.test_vivado_agent.ContractTests.test_timeout_kills_process` | `tests.contract.test_vivado_agent.ContractTests.test_timeout_kills_process` |
| `agent.test_vivado_agent.ContractTests.test_unknown_error_stays_unreviewed` | `tests.contract.test_vivado_agent.ContractTests.test_unknown_error_stays_unreviewed` |
| `agent.test_vivado_agent.ContractTests.test_unrecognized_drc_cannot_be_treated_as_clean` | `tests.contract.test_vivado_agent.ContractTests.test_unrecognized_drc_cannot_be_treated_as_clean` |
| `agent.test_vivado_agent.RealVivadoTests.test_bad_part_stops_before_compilation` | `tests.contract.test_vivado_agent.RealVivadoTests.test_bad_part_stops_before_compilation` |
| `agent.test_vivado_agent.RealVivadoTests.test_counter_full_flow` | `tests.contract.test_vivado_agent.RealVivadoTests.test_counter_full_flow` |
| `agent.test_vivado_agent.RealVivadoTests.test_fatal_even_after_pass_marker_blocks_synthesis` | `tests.contract.test_vivado_agent.RealVivadoTests.test_fatal_even_after_pass_marker_blocks_synthesis` |
| `agent.test_vivado_agent.RealVivadoTests.test_finish_without_checks_cannot_pass` | `tests.contract.test_vivado_agent.RealVivadoTests.test_finish_without_checks_cannot_pass` |
| `agent.test_vivado_agent.RealVivadoTests.test_syntax_error_stops_before_simulation` | `tests.contract.test_vivado_agent.RealVivadoTests.test_syntax_error_stops_before_simulation` |
| `adapter.test_schematic_export.SchematicExportTests.test_changed_rtl_or_checkpoint_is_rejected_before_launching_vivado` | `tests.unit.test_schematic_export.SchematicExportTests.test_changed_rtl_or_checkpoint_is_rejected_before_launching_vivado` |
| `adapter.test_visualize.VisualizeTests.test_archive_render_cache_and_invalidation` | `tests.unit.test_visualize.VisualizeTests.test_archive_render_cache_and_invalidation` |
| `adapter.test_visualize.VisualizeTests.test_archive_render_rejects_cross_attempt_and_changed_evidence` | `tests.unit.test_visualize.VisualizeTests.test_archive_render_rejects_cross_attempt_and_changed_evidence` |
| `adapter.test_visualize.VisualizeTests.test_trace_accepts_other_signals_and_unknowns` | `tests.unit.test_visualize.VisualizeTests.test_trace_accepts_other_signals_and_unknowns` |
| `adapter.test_visualize.VisualizeTests.test_vcd_reads_changes_and_rejects_ambiguous_leaf` | `tests.unit.test_visualize.VisualizeTests.test_vcd_reads_changes_and_rejects_ambiguous_leaf` |
| `adapter.test_agent_tools.FoundationTests.test_process_timeout_and_literal_arguments`（本地来源） | `tests.unit.test_execution.NativeExecutionTests.test_process_timeout_and_literal_arguments` |

新增独立用例：`tests.unit.test_execution.NativeExecutionTests.test_execution_failure_retains_log`、
`test_interrupt_kills_descendant`；以及
`tests.contract.test_vivado_deadline.VivadoDeadlineTests.test_missing_tool_keeps_result_in_eda_scratch`、
`test_total_deadline_stops_before_next_stage`。

## 验证记录（2026-09-29）

验证产物根目录为 `/home/yl/fodex-foundation-validation`。第一次代理失败的原始记录
保存在 `source-before/tests.log`，受控的无代理重跑记录为
`source-before/tests-no-proxy.log`。迁移前 `main` 的 ID 和输出位于
`main-before/`。最终工作区结果、显式故障审计，以及前后 Git 状态（包括忽略项）
位于 `final-verified/`。来源工作区始终停留在
`f0e1ce1b7aa081119a589486a02b3ca3efc0a83a`；没有在那里执行 reset、clean、stash
或覆盖操作。

| 检查或准确入口命令 | 退出码 | 结果 |
| --- | ---: | --- |
| 在下方隔离环境中运行 `python3 -B -m scripts.closeout run` | 0 | 收集 35 项、29 项通过、6 项跳过；开发审计 `pending=0`、`archived_failures=0` |
| 使用相同故障/运行根目录执行 `python3 -B -m scripts.closeout check` | 0 | 独立故障审计：`resolved=0`、`expected_fault_injection=0`、`pending=0`、`archived_failures=0` |
| `python3 -B -m scripts.check_boundaries` | 0 | 检查 19 个模块，禁止依赖或循环均为 0 |
| `python3 -B .agents/skills/rtl-development-workflow/scripts/check_skill_sync.py` | 0 | 9 个编码 Skill、8 条显式路由，本地 Skill 链接有效 |
| `python3 -B -m scripts.check_docs_links` | 0 | 11 份维护文档，本地损坏链接为 0 |
| `git diff --check` | 0 | 跟踪差异中没有空白错误 |
| `for m in agent.vivado_agent scripts.vivado_verify scripts.closeout scripts.visualize scripts.schematic_export; do python3 -B -m "$m" --help; done` | 各为 0 | 命令行解析器均可导入并返回帮助 |
| 未安装 Vivado、隔离 `EDA_TMP`/故障目录时运行 `python3 -B -m scripts.vivado_verify --demo` | 符合预期的 1 | `success=false`，缺少原生安装，结果和开发故障保存在源码外 |
| 未安装 Vivado、隔离 `EDA_TMP` 时运行 `python3 -B -m agent.vivado_agent --demo` | 符合预期的 1 | 同一核心失败；开发故障数量不变 |
| 设置 `FODEX_INCIDENTS_DIR=/home/yl/fodex-foundation-validation/cli/incidents` 后运行 `python3 -B -m scripts.closeout check` | 0 | 刻意制造的工具缺失在断言后分类：`expected_fault_injection=1`、`pending=0` |
| 从重建的 `clean-copy-verified/` 使用隔离的 `clean-run-verified/` 根目录运行 `python3 -B -m scripts.closeout run` | 0 | 同样 35 项测试，29 项通过、6 项跳过；审计通过 |
| 从最终 `clean-copy-windows-final/` 使用隔离的 `clean-run-windows-final/` 根目录运行 `python3 -B -m scripts.closeout run` | 0 | 收集 35 项、29 项通过、6 项环境跳过；审计 `pending=0` |
| 在下方隔离 Windows 环境中，用 Windows Python 3.14.3 运行 `-B -m scripts.closeout run --require-vivado` | 0 | 收集 35 项、34 项通过，1 项仅适用于 Linux 的 `/proc` 测试跳过；5 项真实 Vivado 测试全部在 Vivado 2026.1 上运行；审计 `expected_fault_injection=4`、`pending=0` |
| 从 `clean-copy-windows-final/` 使用 `clean-copy-real` 外部根目录执行同一 Windows 命令 | 0 | 收集 35 项、34 项通过，1 项仅 Linux 测试跳过；5 项真实工具测试再次运行；审计 `expected_fault_injection=4`、`pending=0` |
| 使用最终 Windows 故障/运行根目录执行 Windows Python `-B -m scripts.closeout check` | 0 | 独立审计：`expected_fault_injection=4`、`pending=0`、`archived_failures=0` |
| Windows Python 运行 `-B -m scripts.visualize --run-dir ... --attempt 1 --signal tb_counter.clk --signal tb_counter.rst --signal tb_counter.en --signal tb_counter.count` | 0 | 从经过哈希校验的归档生成真实 VCD 波形和综合原语统计图 |
| Windows Python 运行 `-B -m scripts.schematic_export --run-dir ... --attempt 1 --vivado-root ... --timeout 300` | 0 | 真实 Vivado GUI 从经过哈希校验的归档导出并验证 RTL 与综合 SVG |
| 对同一归档重复运行绘图和电路图命令 | 各为 0 | 两者均返回 `cached`；输出哈希仍与清单一致 |

全量套件使用的准确环境前缀如下：

```sh
env -u HTTP_PROXY -u HTTPS_PROXY -u ALL_PROXY \
    -u http_proxy -u https_proxy -u all_proxy \
    TMPDIR=/home/yl/fodex-foundation-validation/final-verified/tmp \
    EDA_TMP=/home/yl/fodex-foundation-validation/final-verified/eda \
    FODEX_INCIDENTS_DIR=/home/yl/fodex-foundation-validation/final-verified/incidents \
    FODEX_RUNS_DIR=/home/yl/fodex-foundation-validation/final-verified/runs \
    PYTHONDONTWRITEBYTECODE=1 \
    XDG_CACHE_HOME=/home/yl/fodex-foundation-validation/final-verified/tmp \
    MPLCONFIGDIR=/home/yl/fodex-foundation-validation/final-verified/tmp \
    python3 -B -m scripts.closeout run
```

独立代码副本先执行 `cd /home/yl/fodex-foundation-validation/clean-copy-verified`，
再运行同一命令；上方所有 `final-verified` 路径均替换为 `clean-run-verified`，并在
`env` 中增加 `-u PYTHONPATH`。该副本由 `git archive HEAD`、工作区补丁和未被
忽略的未跟踪源码构建，因此包含完整未提交改动，但不携带运行输出。

最终 Windows 命令从本工作区的 WSL 中运行，临时目录和开发记录位于 Windows
本地。`WSLENV` 把这些显式配置值传给 Windows Python，其测试子进程继续继承：

```sh
FODEX_TEST_VIVADO_ROOT='D:\AMD_software\2026.1\Vivado' \
FODEX_TEST_VIVADO_PART='xczu3eg-sbva484-1-e' \
FODEX_TEST_VIVADO_TIMEOUT='300' \
EDA_TMP='C:\Users\Administrator\AppData\Local\Temp\FodexFoundation20260929\final-real-fixed\eda' \
FODEX_INCIDENTS_DIR='C:\Users\Administrator\AppData\Local\Temp\FodexFoundation20260929\final-real-fixed\incidents' \
FODEX_RUNS_DIR='C:\Users\Administrator\AppData\Local\Temp\FodexFoundation20260929\final-real-fixed\runs' \
WSLENV='FODEX_TEST_VIVADO_ROOT:FODEX_TEST_VIVADO_PART:FODEX_TEST_VIVADO_TIMEOUT:EDA_TMP:FODEX_INCIDENTS_DIR:FODEX_RUNS_DIR' \
/mnt/c/Users/Administrator/AppData/Local/Programs/Python/Python314/python.exe \
    -B -m scripts.closeout run --require-vivado
```

第一次正向失败（缺少旧演示器件）的原始记录仍保存在
`C:\Users\Administrator\AppData\Local\Temp\FodexFoundation20260929\eda` 和
`...\incidents`。第一次 Windows 全量运行的两个软件测试失败及其收尾故障仍位于
`...\final-real`；它们没有被删除或重新分类为通过。通过的重跑结果单独位于
`...\final-real-fixed`。最终干净代码副本依据 Git 跟踪文件与未忽略未跟踪文件
清单，在工作区外重新构建，并且只复制实际存在的文件。副本包含 81 个源码或
文档文件，不含 `.git`、缓存或生成的工具输出。其 Linux 套件将 `TMPDIR`、
`EDA_TMP`、`FODEX_INCIDENTS_DIR`、`FODEX_RUNS_DIR`、`XDG_CACHE_HOME` 和
`MPLCONFIGDIR` 指向 `/home/yl/fodex-foundation-validation/clean-run-windows-final`，
并清除代理变量。独立 Windows 真实工具重跑从该副本执行上方准确 Windows 命令，
把每个 `final-real-fixed` 路径段替换为 `clean-copy-real`。日志与故障审计位于
`C:\Users\Administrator\AppData\Local\Temp\FodexFoundation20260929\clean-copy-real`。

若要从 `/home/yl/fodex-foundation-validation/clean-copy-windows-final` 直接复现，
最终使用的准确测试命令如下：

```sh
env -u PYTHONPATH -u HTTP_PROXY -u HTTPS_PROXY -u ALL_PROXY \
    -u http_proxy -u https_proxy -u all_proxy \
    TMPDIR=/home/yl/fodex-foundation-validation/clean-run-windows-final/tmp \
    EDA_TMP=/home/yl/fodex-foundation-validation/clean-run-windows-final/eda \
    FODEX_INCIDENTS_DIR=/home/yl/fodex-foundation-validation/clean-run-windows-final/incidents \
    FODEX_RUNS_DIR=/home/yl/fodex-foundation-validation/clean-run-windows-final/runs \
    PYTHONDONTWRITEBYTECODE=1 \
    XDG_CACHE_HOME=/home/yl/fodex-foundation-validation/clean-run-windows-final/tmp \
    MPLCONFIGDIR=/home/yl/fodex-foundation-validation/clean-run-windows-final/tmp \
    python3 -B -m scripts.closeout run

FODEX_TEST_VIVADO_ROOT='D:\AMD_software\2026.1\Vivado' \
FODEX_TEST_VIVADO_PART='xczu3eg-sbva484-1-e' \
FODEX_TEST_VIVADO_TIMEOUT='300' \
EDA_TMP='C:\Users\Administrator\AppData\Local\Temp\FodexFoundation20260929\clean-copy-real\eda' \
FODEX_INCIDENTS_DIR='C:\Users\Administrator\AppData\Local\Temp\FodexFoundation20260929\clean-copy-real\incidents' \
FODEX_RUNS_DIR='C:\Users\Administrator\AppData\Local\Temp\FodexFoundation20260929\clean-copy-real\runs' \
WSLENV='FODEX_TEST_VIVADO_ROOT:FODEX_TEST_VIVADO_PART:FODEX_TEST_VIVADO_TIMEOUT:EDA_TMP:FODEX_INCIDENTS_DIR:FODEX_RUNS_DIR' \
/mnt/c/Users/Administrator/AppData/Local/Programs/Python/Python314/python.exe \
    -B -m scripts.closeout run --require-vivado
```

绘图与 GUI 命令使用 `RunArtifacts` 归档；该归档由第一个迁移成功的计数器结果
创建，位于同一个外部 Windows 验证根目录。导出器已校验归档的输入哈希和验证
证据。准确导出命令如下：

```sh
WIN_PY='/mnt/c/Users/Administrator/AppData/Local/Programs/Python/Python314/python.exe'
ARCHIVE='C:\Users\Administrator\AppData\Local\Temp\FodexFoundation20260929\gui-archive\counter_real'
MPLCONFIGDIR='C:\Users\Administrator\AppData\Local\Temp\FodexFoundation20260929\gui-archive\mpl' \
WSLENV='MPLCONFIGDIR' "$WIN_PY" -B -m scripts.visualize \
    --run-dir "$ARCHIVE" --attempt 1 --signal tb_counter.clk \
    --signal tb_counter.rst --signal tb_counter.en --signal tb_counter.count
TEMP='C:\Users\Administrator\AppData\Local\Temp\FodexFoundation20260929\gui-archive\scratch' \
TMP='C:\Users\Administrator\AppData\Local\Temp\FodexFoundation20260929\gui-archive\scratch' \
WSLENV='TEMP:TMP' "$WIN_PY" -B -m scripts.schematic_export \
    --run-dir "$ARCHIVE" --attempt 1 \
    --vivado-root 'D:\AMD_software\2026.1\Vivado' --timeout 300
```

归档包含 `waveform_full.png`（43,830 字节）、`synthesis_summary.png`（32,344
字节）、`rtl_schematic.svg`（4,161 字节）和 `synthesis_schematic.svg`（17,181
字节），另有两个清单以及保留的 GUI Tcl/控制台证据。GUI 导出器验证了两份 SVG
文档及其标签。GUI 执行与全部派生文件始终位于工作区之外。

最终 `git status --short --ignored` 快照为
`/home/yl/fodex-foundation-validation/final-after-windows/status-before-final.txt`
和 `status-after-final.txt`；`cmp` 返回 0，且两个快照都不包含忽略项。在最终文档
与 Skill 更新后，独立干净代码副本中的 81 个文件与工作区 Git 文件清单逐字节
一致。

完整工作区测试使用 `tests/` 发现；旧 `main` 的全部 30 个测试 ID 均映射到上表
新 ID，缺失为 0。新增 5 个 ID 包括 1 项从本地来源提取的执行器测试和 4 项新
行为测试。干净副本在工作区外由 `git archive HEAD`、工作差异和未忽略未跟踪
源码重建；其中没有 `.git`、Python 缓存、运行目录或生成的 EDA 文件。
`final-verified` 的 `git status --short --ignored` 执行前后快照逐字节一致，且均未
显示忽略文件。原始日志、临时数据、刻意制造的工具缺失结果和故障注入证据保留
在外部产物根目录，不在源码目录中。原始未分类工具缺失故障保存为
`cli/missing-tool-original-incident.json`；审计后的故障记录增加断言证据，但没有
修改原始结果或控制台输出。

Linux 套件跳过的 6 项包括 5 项未显式配置的真实 Vivado 测试和 1 项可选
Matplotlib 绘图测试（模块不可用）。Windows 套件运行了全部 5 项真实工具测试；
只有不适用于 Windows 的 Linux `/proc` 取消测试被跳过。成功计数器结果记录全部
5 个阶段、`CHECKS=67`、`success=true` 和 `bitstream_ready=false`。模型/API、
HTTP、WSL 到 Windows 桥接适配器、批量评估和部署属于后续批次。套件通过不能
证明官方 L2/L3 成绩。

已读取官方仓库提交 `afd135e7ba5f6ec4c6d77e7c927c894327537801` 中的
[接口契约](https://gitee.com/Vickyiii/rtlagent2026/blob/master/docs/API_CONTRACT.md)
和[评分规则](https://gitee.com/Vickyiii/rtlagent2026/blob/master/SCORING.md)。
本批不新增任何评分声明。`baseline.py` 和 `run_baseline.sh` 均与官方文件逐字节
一致，其 SHA-256 分别为
`537783e39db22079c33c19af475dbdb760a29ff1656a48c481d434131f84fb51`
和 `5c46c40d32c0cf4c4e1dc52ae12e60f8396a0deccafaa4e6f69d7316a3482e75`。
