# 配置式测试台工具：技术说明与交付边界

状态：配置校验、参考求值、测试台生成和 Agent 接入已实现；通过
`AGENT_SELFTEST=config` 显式启用。模型填写当题缺少的字段，工具恢复组装请求并展开完整配置，
沿用既有冻结、验证与修复流程。本轮简化基于远端 `main@e8b150c`。
开发工作包、原始模型响应与运行日志保存在源码树外，不作为运行时输入。
候选声明错误的独立修复能力见 [RTL 修复工具](rtl-repair-tool.md)；它不修改冻结测试台。

## 1. 一项工具，三个内部步骤

核心实现与 schema 集中在 `agent/tools/testbench/` 包中；职责模块为
`form.py/assembly.py/validate.py/evaluate.py/build.py`，schema 归包内 `schemas/`。
`__init__.py` 不提前导入可选依赖；验证编排、测试、文档和运行日志按原职责存放。

宿主按题面和接口生成填空表，模型选择可用类型并填写剩余行为参数或端口语义。
宿主提供连接、激励与
检查，再校验完整配置、计算有限逐拍期望并生成自检 SystemVerilog。模型无需
编写组件连接图、逐拍向量、Python 或测试台程序。
候选 RTL 只进入真实验证，不能参与参考求值，避免以候选自身行为充当答案。

例如两级寄存器：配置两个 `reg`，第二级读第一级的 `prior` 输出；工具将独立
参考值写成逐拍比较。实际 DUT 若把两级接成零延迟，XSim 会报告检查编号、需求、
源周期、比较周期、端口和期望/实际值。

```mermaid
flowchart LR
    Spec[题面与接口] --> Form[宿主生成填空表]
    Form --> Reply[模型填写缺少字段]
    Reply --> Expand[宿主展开完整配置]
    Expand --> Validate[T03 配置校验]
    Validate --> Evaluate[T04 参考求值]
    Evaluate --> Build[T05 生成 SV]
    Build --> Freeze[T06 冻结产物]
    Freeze --> Run[既有 Vivado 验证]
    DUT[候选 RTL] --> Run
    Run --> Observation[既有诊断、归因与修复路由]
```

| 位置 | 职责与接口 | 状态 |
| --- | --- | --- |
| [form.py](../agent/tools/testbench/form.py) | `prepare_testbench_form` 裁剪候选类型与必填项；`complete_testbench_form` 恢复既有请求 | 已接入配置模型入口；纯计算，预填来源只有题面与接口 |
| [validate.py](../agent/tools/testbench/validate.py) | `validate_config(config, prompt_text)`，先 Draft-07 结构校验、后 85 条语义规则 | 已实现；失败短路，返回 `unknown` |
| [schema](../agent/tools/testbench/schemas/testbench_config.schema.json) | 按模块路径加载的自带结构资源 | 内部草案已按本轮裁决修订，不能再声称与旧版逐字节相同 |
| [evaluate.py](../agent/tools/testbench/evaluate.py) | `evaluate(config)`，纯计算：参考状态、激励、期望与条件窗口 | 已实现；不读 DUT、文件、模型或仿真器 |
| [build.py](../agent/tools/testbench/build.py) | `build_testbench(config, evaluation, *, tb_top)`，纯计算生成 SV | 已实现；不运行工具、不保存文件 |
| [selftest.py](../agent/verification/selftest.py) | `TESTBENCH_TOP`、`TestbenchArtifact` 与完整性检查；`check_testbench_source` 为两条冻结路径共用的源码安全检查 | 既有能力，T06 复用并扩展 `method/config_sha256/config_file_sha256/max_log_bytes` |
| [selftest_config.py](../agent/verification/selftest_config.py) | `generate_configuration`（模型只返回配置）与 `freeze_configured_testbench`（校验→求值→生成→冻结），单一入口 `generate_configured_testbench` | T06 新增；只在这一条路径按需导入 schema 与 `jsonschema` |
| [selftest_flow.py](../agent/verification/selftest_flow.py) | 执行编排、`max_log_bytes` 传递与按 `method` 区分的来源和归因 | 配置路径已接入；生成路径行为保持 |
| [vivado/flow.py](../agent/tools/vivado/flow.py)、[原生执行](../agent/tools/execution/native.py)、[Windows 适配层](../adapter/README.md) | 既有执行、超时、清理与判定 | 本轮真实验收复用；未新增生产执行器；桥请求与 worker 已支持可选 `max_log_bytes` |
| [solver/runtime.py](../agent/solver/runtime.py) | 调用时机、预算、候选修复与选择 | 新增显式 `config` 模式，沿用 `auto` 的静态后惰性时机；`off/auto/generate` 默认与行为不变 |

“打包为一项工具”指同一配置路径组合这三个内部步骤；无需把所有代码塞进一份
文件，也无需新增发布包、服务或插件框架。生产工具不得导入验证编排层、适配器、
开发脚本或测试。测试与证据不成为比赛 Agent 的运行时输入。

### 模型现在填什么

`config` 模式不再发送七类请求的完整 schema。宿主依据端口方向、数量和标量约束
保留兼容类型，并预填同名角色或方向上唯一剩余角色。两路算术输入的角色始终需要
填写，名称 `a/b` 和端口顺序都不能证明减法方向。明确的时钟边沿、复位语义和既有
字面参数识别复用题面信息；信号名 `rst_n` 不能代替低有效复位语义。

例如接口为 `clk/reset/d[7:0]/q[7:0]`，题面明确上升沿、同步高有效复位到 0，
且要求两级寄存器时，唯一类型的 `fill` 为 `{"stages":"integer"}`。模型只回复：

```json
{"stages":2}
```

多类型仍需 `type`，事实不明确时列为待填字段，不能覆盖已确认值；不支持时回复
`{"type":"unsupported"}`。完整行为是否适用仍需从题面判断，填空表不构成题意证明。
旧的 `type/ports/params/clock` 请求和完整 `schema_version:2` 配置仍经过原有完整门禁。
原始回复保存在 `selftest/request.json`；新增 `form.json` 记录当题填空表，
`form-completion.json` 记录恢复请求或拒绝依据，之后沿用展开、校验、求值、生成、冻结
归档。字段错误属于配置失败，继续原有 DUT 验证；不会因填空失败判候选错误。

2026-10-07 确定性两级寄存器案例：固定提示和表结构从 6536 字符降至 732 字符
（88.8%，不含题面）；最小回复从 172 字节降至 12 字节。七类填空请求与对应旧请求
逐项全等，展开的完整配置相同；数值 oracle 和 Runtime 修复复用另有独立断言。
这些是软件与接口尺寸验证，本轮未调用真实 14B 模型，不据此声明题集收益。

## 2. 返回值与数据所有权

三个入口沿用 [ToolResult](../agent/tools/types.py)。校验或构建失败为
`unknown, retryable=false`，不能判候选错误；此时尚未验证 DUT。`passed` 只表示
这一内部步骤成功，不是官方功能正确性证明。

调用方先通过 T03，再调用 T04、T05。T04 evidence 保留 `cycles/trace/expectations/
findings/port_bindings` 等既有字段，并提供：

- `config_sha256`：规范 JSON 的内容哈希；T05 拒绝与求值结果不一致的配置。
- `trace`：仅 schedule；`cycles` 仍为 schedule 拍数。
- `drain_trace`：额外排空拍；`schedule_cycles/drain_cycles` 分别记录长度。
- `expectations`：每项有源 `cycle`、真实 `compare_cycle`、`in_drain` 和期望值。
- `check_schedule`：冻结检查、while 条件和序列起点的真/未知窗口；T05 不重复解释模型 AST。
- `port_binding_notes/unbound_ports/event_windows`：绑定依据、缺失/冲突/延迟原因和事件披露。

T05 evidence 包含 `source/sha256/config_sha256/tb_top/watchdog_ns/check_plans/
emitted_assertions/max_log_bytes/estimated_diagnostic_bytes`。每份检查计划记录采样点、
实际生成的比较数量和是否被执行。必需 runtime 需求没有可执行检查则返回
`unknown(requirement_uncovered)`；未知稳定条件、无法观测的模型网等也不能产生空断言。

产物冻结及文件写入属于验证层；同一题的配置与测试台冻结一次供整条候选—修复序列复用。
生产调用入口只有一个：`Runtime` 在 `config` 模式下调用
`generate_configured_testbench`，仍不新增第二个 Artifact 家族或工具注册框架。
冻结记录同时保存 `config_sha256`（规范 JSON 的语义哈希）与 `config_file_sha256`
（实际写入字节哈希）；缩进或换行改动只改变后者。执行前后都会复核配置与 SV，
任一变化停止该冻结序列，不重算哈希放行。`coverage` 记为
`configured_requirements_unreviewed`，`functional_correctness` 仍为 `not_verified`。
结构需求与运行时需求在检查清单中分别标注，结构条目不谎称执行过动态断言。

运行时的配置模型现在只提交组装请求；完整配置的手工冻结入口仍保留。
`generate_configuration` 默认的完整 schema 回复视图也保留给已有调用方，运行时通过
`generate_configured_testbench` 显式选择组装视图。两者共用一次模型调用的记录与同一
冻结链，没有新增运行模式。完整回复视图仍只省去三个宿主 provenance 字段；历史
完整 JSON 响应仍可重放，不能绕过完整 schema 和 85 条规则。

### 模型组装入口

[组装器](../agent/tools/testbench/assembly.py) 复用已有组件。模型不再填写 model 图、
nets、常量 ID、逐拍激励、检查 AST、预算或来源引文；宿主从原题保存精确引文与哈希。
端口名称仍由模型映射到角色，位宽与方向来自共享接口读取器。复杂或不完整的接口
返回 unknown，不从候选 RTL 补答案。

| type | 模型需要填的行为参数 | 工具提供的测试 |
| --- | --- | --- |
| truth_table | 原题明确给出的 table，最多 256 行 | 全表枚举 |
| binary | add/sub/and/or/xor | 总输入宽度 ≤8 时穷举；其他用边界与固定种子向量 |
| segmented_carry | mode、break_mask，最多 6 位 | 控制组合、长进位与固定种子向量 |
| qualified_priority | polarity、order、inhibited，最多 8 路 | 小接口穷举；检查 index/valid/multiple |
| register | stages（1–16）、可选 enable 信号 | prior 级联、保持、中途复位与恢复 |
| counter | enable 信号、step、direction、low/high、on_limit | 有限的计数、保持、复位与边界向量 |
| qualified_filter | decode、mode | cmd=0 保持、1 装载、2 资格确认、3 强制；双向小阈值与 255 上升边界 |

顺序类型还须填 clock 的 port/edge/reset/polarity/mode/value；复位语义不设猜测默认值。
滤波支持 symmetric/rising_qualified/sticky_high/evidence_integrator，字变换支持 binary/
bit_reverse/gray_decode/gray_encode/nibble_swap。其他命令协议、额外输出等不能由
这些组装器表达时，模型应返回 `{"type":"unsupported","reason":"缺少的行为"}`；
工具 unknown 后仍按原流程验证候选，不回退让模型写测试台、不再次调用配置模型。
无 enable 的纯计数器尚不在组装入口内：现有配置 schema 要求至少一个非时钟/复位
激励源，不能伪造输入来满足它。手工完整配置能力没有被这份类型清单取代。

例如，六路优先级题只需：

```json
{"type":"qualified_priority","ports":{"req":"req","inhibit":"inhibit","index":"index","valid":"valid","multiple":"multiple"},"params":{"polarity":14,"order":[5,1,3,0,2,4],"inhibited":[3,2,0]}}
```

验证层归档 request.json、expansion.json、完整 config.json、各门禁结果与冻结 SV；
`coverage` 继续是未评审的配置需求。来源逐字匹配、结构通过或内部检查通过都不能
证明类型与参数完整符合题意。宿主核对已识别的掩码、优先级列表及滤波规则修饰语，
发现模型漏看“匹配样本递减而非清零”等明确条文则拒绝，不悄悄修正模型参数。
资格滤波测试当前不覆盖阈值 255 的完整下降序列，复位比较发生于活动边沿后，
也不证明全部边沿间行为。仍需独立 RTL 与错误对照验收。

T05 的 equality 检查共享一个过程式 void function，只复用诊断与比较代码，数值仍
由原求值器冻结为字面量。没有并发断言 action block 或 task；检查次数、失配日志
字段、fatal/count_and_suppress_marker、X/Z 比较和最终 PASS 门禁保持原契约，避免
重复的诊断文本撑爆原有 100000 字符源码预算。

## 3. 本轮已裁决的时序与配置接缝

这些是未发布内部契约的更正，不改变解题 API 或已有 Runtime 返回契约。

| 项目 | 生效语义与验证 |
| --- | --- |
| P-01 初始复位 | 初始复位在 `t<0`；schedule `t=0` 可以再次复位。中途复位仍不得互相重叠或越界 |
| P-02 initial:x | 相容的初始复位在 t=0 前定义状态；不能把 assert_cycles 当作 schedule 定义起点。无有效复位/写入的未知读取仍拒绝 |
| P-03 drain | 末拍输入保持、复位释放、模型继续推进；final_value 在 drain 结束采样。ex4 原“count=1”移到明确的 schedule c17 比较，值与六份旧 oracle 均未改 |
| P-C2c direction | schema 允许 left/right；语义层限定 shift_register 用 left/right，其余计数器用 up/down；移位完整夹具已补 |
| random | 带种子的确定性 LCG，展开计入预算；校验器原无条件拒绝与收尾实现冲突已消除。无 values 的宽端口拼接连续 31 位抽样，低块先放；≤31 位原序列不变，signed 转补码数值 |
| handshake 端口 | req/ack 可为输入或输出，必须声明且一位；T05 至少观察一个 DUT 输出。不能凭空要求请求、确认都为输出 |

独立复核修复了闭环激励污染其他 schedule 条目、FSM 高优先级 X 被跳过、初始
复位漏执行、计数方向 X 乐观选择、稀疏存储器越界、timer 重装/完成/脉冲、queue
延迟数据捕获及优先级、混合延迟绑定等错误。对应独立反例见
[T04 复核测试](../tests/unit/test_testbench_t04_review.py)；没有以旧测试全绿代替复核。

| T06-A synthetic 与 generated_by | `R-VAL-PROV-SYNTHETIC` 不再要求 `synthetic ⇒ actually_invoked=false`。T02 §2.3 的 `synthetic` 描述**题面**是否人工合成，`generated_by` 描述**配置**由谁生成；人工题面完全可以由模型配置。其余约束（不冒用 `ProbNNN_`、无 `set_id`/`dataset_delivery`、来源仅 `design_note`）与 `R-VAL-PROV-003`（未调用模型必须写 `NOT invoked`）保持；85 个规则 ID 数量不变 |
| T06-B 源码安全检查 | X/Z 判定提取为 `check_testbench_source` 供两条冻结路径共用，并接受显式 `$isunknown` 监视器；旧模型 JSON 的清单格式与每组 1..100 上限不变，配置路径的检查清单直接来自已校验配置，因此不会被该上限隐性缩减。外部调用、额外模块/DUT、无 watchdog、无 PASS 等拒绝规则全部保留 |

| T07-G 模型使用指导 | 真实 Groq 轮次出现两类可复现用法缺陷：sequential 配置漏 `clocking` 被结构拒绝（`sequential_without_clocking`），以及逐拍/逐值造命名常量把输出撑到未闭合或 `finish=length`。`CONFIG_SYSTEM` 因此补充三条：设计类必需块清单、用 schedule 的 pattern kind 覆盖成段周期并复用少量命名常量、回复必须是一个在输出预算内结束的完整 JSON 对象。未改 schema、85 规则、宿主投影与校验强度；投影仍只省去宿主填写的三项，宿主补齐后完整校验。实测该题输入 6,740（投影后）→ 加长版 7,022，故压缩到 +654 字符；schema 的 `description` 占投影 17%，承载模型实际违反的语义，未删除 |

## 4. 生成器如何验证 DUT

11 类检查均有实现与真实 XSim 对照：`output_equals/output_in_range/output_stable/
output_changed_by/never_unknown/pulse_count/sequence_next/handshake/queue_protocol/
fsm_path/final_value`。

- 数值比较使用固定宽度字面量与 `!==`；范围边界是数学整数，不能按端口宽度回绕。
- stable、增量、脉冲、握手和路径监视器读取 DUT 端口；队列协议比较可观测的 count/dout。
- 输出绑定必须由完整、无延迟的 net 检查消歧；不能猜内部信号或读取 DUT 层次。
- 激励在非活动边沿驱动，活动边沿后 1ps 采样，避开非阻塞赋值竞争。
- 延迟只移动比较点，期望仍取源周期；序列在 drain 中到期照常检查，不 clamp 末拍。
- 使用有限过程块和内联 `$fatal`，不使用 SVA action block/task 或 OVL 失败回调。
- count 模式记录错误，结束时 `$fatal` 并抑制 PASS；所有检查完成后才能打印 `FODEX_TB_PASS`。
- 仿真 watchdog 与有限时钟防止无限运行；源代码、比较数量和计数模式诊断受预算限制。

`run_stage/run_flow` 新增可选 `max_log_bytes`，默认行为兼容。配置后先扫描完整日志
决定错误/marker，再保存限长首尾及首条诊断，不能靠截断掩盖失败。该限制是执行后
保留的 console log 大小；实时日志增长仍靠超时约束，其他 EDA 产物不在此限额内。
Windows 桥已支持该可选字段：`bridge.invoke` 接收 `max_log_bytes`，仅在显式设置时写入
`request.json`（缺省即沿用旧的整日志语义），worker 再透传给 `run_flow`；桥的两端都
拒绝小于 1000 字节的值。截断前扫描得到的 `first_error/first_check/marker_found` 与
`retained_byte_intervals` 随 `result.json` 原样往返，因此被截掉中段的 FATAL 仍能报告，
不需要也不应该重新扫描已截断的日志。配置路径把 T05 的 1000000 字节预算传入。

验证层消费这些元数据，而不是重扫截断文本：`selftest_flow` 把保留窗口中已缺失的
`first_check/first_error` 原文并入诊断来源，因此中段失配仍可进入既有修复通道，并把
`expected/actual/requirement_ids` 交给 `verification_observation` 转发进修复上下文。
归因边界：只有已冻结配置声明的 check ID、且其 `req` 等于该 check 的 `requirement_id`、
七个字段齐全，才算候选失配；未知 ID、未知需求、配对错位或字段不全一律 `unknown` 且不可
重试，并在 `refused_findings` 中保留拒绝理由。`FODEX_CHECKS` 缺失只作为 simulate 阶段的
watchdog/marker 判据；compile、elaborate、synthesize 按诊断引用的 staged 输入角色判断——
指名 RTL 输入才保留候选修复，指名测试台归工具，证据不足不猜候选。
文件归属只取错误诊断里的引用，INFO 中的解析文件名不构成责任证据。截断前保留的
许可证错误继续归为 unavailable，并将诊断交给既有 observation 区分 license。
同一报告含任何不符合冻结配置的检查发现时，合法发现不能覆盖拒绝结果。

## 5. 验证范围与复现

真实环境：Windows Python 3.14.3、XSim/Vivado 2026.1、`xczu3eg-sbva484-1-e`。
40 个独立验收案例全部符合预期：**22 个正常对照通过、18 个错误对照被拒绝**。
其中 12 个正常对照为六份既有配置及六类新增状态组件；另外 20 个检查专项对照
逐项确认真实报错的检查编号，包括只在 drain 出错的序列。两份既有配置另完成
核心 full-flow 仿真与综合。40 个案例不是 40 道题，也不是 Agent/基线收益评测。

2026-10-06 T07 历史软件检查（不是本次融合回归的统计）：

| 本地软件检查 | 收集 / 跳过 / 失败 |
| --- | --- |
| unit | 556 / 1 / 0 |
| integration | 82 / 4 / 0 |
| contract | 89 / 5 / 0 |

上述统计包含跳过项。普通检查不会启动真实工具或调用模型。
T06 的真实后端验收走生产 `AGENT_SELFTEST=config` 链路（Windows Vivado 2026.1、
`xczu3eg-sbva484-1-e`、scripted Completion，不调用付费 API）：一条正确候选的
配置自测成功链与一条单处功能错误→修复成功链均通过；后者在首个候选上得到真实的
`FODEX_CHECK id=chk_q_all req=R8 ... expected=2b actual=2c` 失配，修复后五阶段全部
`rc=0` 并通过，两个候选复用同一测试台与配置哈希，配置调用恰为一次。冷启动时
`synthesize` 曾超过 `verify_selftest` 固定的 180 秒单阶段上限并如实记为
`unavailable`（非候选失败），热重跑在相同预算内通过。
新增软件链路与明确启用的 XSim 集成入口见
[test_testbench_pipeline.py](../tests/integration/test_testbench_pipeline.py)。
独立 DUT 来源及 memory 限制见 [夹具说明](../tests/fixtures/testbench_dut/README.md)。

```bash
python -B -m unittest discover -s tests/unit
python -B -m unittest discover -s tests/integration
python -B -m unittest discover -s tests/contract
python -B scripts/check_boundaries.py
python -B scripts/check_docs_links.py
```

真实集成需要调用方显式配置三个变量：`FODEX_TEST_WINDOWS_PYTHON` 为 WSL 下 Windows
Python 可执行路径，`FODEX_TEST_VIVADO_ROOT` 为 Windows Vivado 安装路径，
`FODEX_TEST_XSIM_SCRATCH` 为 Windows 本地临时目录；再运行：

```bash
python -B -m unittest tests.integration.test_testbench_pipeline.TestbenchPipelineTests.test_real_xsim_monitor_controls -v
```

worker 仅为 tests 夹具，复用生产 `discover_tools/run_stage`；日志、WDB/VCD 与结果留在
显式 scratch，输入先从 WSL 复制到 Windows 本地。不读取官方测试台、不付费调用模型。

T05 历史证据在源码树外 `~/fodex-task-artifacts/testbench-library/t05/`：
`T05-REPORT.md`、`acceptance-manifest.json`、`monitor-results.json`、`review/`。
保留首轮失败：BCD/Gray 的合成题面与新 DUT 漏写 en 端口已纠正并重新通过；Vivado
并发启动曾报 Common 17-1257，具体内部根因未定位，事故保持 unresolved。串行完整
流程与本轮 XSim 对照均通过，不能把这个环境问题改写成 RTL 错误。

## 6. 启用与证据边界

使用 Python 3.10 或更新版本，在运行 Agent 的环境安装配置路径依赖：

```bash
python -m pip install -r requirements.txt
AGENT_SELFTEST=config ./run.sh <input_dir> <output_dir>
```

`requirements.txt` 固定 jsonschema 4.26.0 及其依赖；只有 `config` 分支按需导入它。
自测默认 `off`；显式 `generate/auto/config` 保持各自原有语义。配置客户端使用同一端点、模型与鉴权，
请求关闭思考；配置调用最多 20 秒、1024 输出 token，并为后续验证保留 60 秒。
供应方是否执行关闭思考参数必须实测，不能由宿主参数推断。

2026-10-06 T08 组装接口验收：固定 11 道题的真实 AMD 27B 响应，在修正后的宿主
重放中 9 份成功冻结、2 份明确不支持；两道题另做真实模型重验。9 份独立参考 RTL
通过 Icarus，对应 19 个错误对照被拒绝。Windows XSim 检查专项 20 例及新组装
正常/错误对照 8 例均符合预期；这两组只执行编译、展开与仿真，不含综合。
固定提示部分由 27370 字节降至 6536 字节；可执行配置回复为 217–374 字节。
这些数据验证接口与有限检查的可用性，不证明官方功能等级或整套 Agent 收益。
原始响应、引用哈希及逐阶段日志保存在源码树外的 T08 证据目录。

配置可能误读题意，有限向量可能漏掉功能错误；未覆盖类型返回 unknown 后继续
原有 DUT 验证，不把工具不支持当作候选错误。memory 真实夹具验证了同步寄存读、
read_first、禁读保持与复位保留存储，没有证明边沿之间的组合读行为。
仍需在相同题集和固定候选上比较 config/off 的误杀、检错和修复收益，不能以内部
检查通过代替这项评估。历史 T05 Common 17-1257、T06 并发敏感故障保留各自记录，
未在本次融合中推定根因或改写状态。
