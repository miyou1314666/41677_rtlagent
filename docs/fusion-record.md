# 架构融合记录

路径维护说明：下文经验目录路径已更新为当前错误经验目录，方便定位；这次路径更新
不改变当时的验证结论。2026-10-03 后续维护已删除旧 `matched_lessons()` 入口和八条
旧 `verified` 运行时记录；当前双目录严格快照及解题外发布机制见
[skill 归属](skills.md)。下文提及旧入口和八条记录时只是在保留当时的历史事实。

本次融合在 `refactor/agent-foundation` 分支上继续扩展
[第一批基础迁移](migration-plan.md)，远端 `main` 基线为
`46b790676dfb678e5df685458ae198e6145c58bc`。源码参考工作区
`/home/yl/Fodex` 固定在 `f0e1ce1b7aa081119a589486a02b3ca3efc0a83a`，
全程只读。其未提交文件作为实现来源，但没有被整体合并或覆盖到目标工作区。
最终架构见[系统架构](architecture.md)。

## 源文件与职责归属映射

| 来源文件与符号 | 当前归属 | 活跃调用方与验证 |
| --- | --- | --- |
| `adapter/adapter.py` 中的 `run_vivado`、`_find_xvlog` | `agent/tools/vivado/single_file.py` | `adapter.run_vivado` 薄转发；单文件契约测试 |
| `adapter/process.py` 的执行行为 | 第一批基础迁移中的 `agent/tools/execution/native.py`，扩展为可选的独立标准错误日志 | Vivado 完整流程、仅 DUT 流程和单文件流程；超时/中断测试与真实 Windows 桥接 |
| `adapter/chat.py` 中的 `Model`、`Completion`、`ModelError`、`ChatClient`、`MockModel` | `agent/models/base.py`、`chat.py` | 启动组合、求解器和健康检查；模型传输/响应/错误测试 |
| `agent/context.py` 中的 `messages`、`matched_lessons` | `agent/context/prompts.py` | 求解器；上下文与反馈测试；只读取 `skill/rtl-error-memory-retrieval/experiences/lessons.json` |
| `agent/runtime.py` 中的 `Limits`、`Runtime` | `agent/solver/runtime.py` | 经启动组合连接 `agent.main`；生成、修复、重复候选与预算测试 |
| `adapter/rtl.py` 的提取、顶层推断和文本检查 | `agent/solver/candidates.py`、`agent/context/prompts.py`、`agent/tools/rtl.py`；由 `agent/verification/rtl.py` 组织审查 | 求解器与自测；RTL 契约测试 |
| `adapter/workspace.py`、`agent/events.py` | `agent/run/workspace.py`、`events.py` | 命令行、求解器、服务和自测；根目录约束文件与脱敏测试 |
| `agent/artifacts.py` | `agent/run/artifacts.py`（保留第一批基础实现） | 求解器；归档完整性契约与自测证据测试 |
| `agent/selftest.py`、`agent/verification.py` | `agent/verification/selftest.py`、`selftest_flow.py` | 求解器通过注入的验证器调用；冻结/完整性与仿真测试 |
| `adapter/candidate_flow.py` | `agent/tools/vivado/candidate.py`，结果边界为 `agent/verification/candidate.py` | 启动组合与 Windows worker；仅 DUT 和真实 Vivado 测试 |
| `agent/main.py` | `agent/main.py`、`bootstrap.py`、`config.py` | `run.sh`、服务 worker；命令行取消与复用测试 |
| `adapter/health.py`、`adapter/job.py`、`agent/service.py`、`serve/api.py` | `serve/health.py`、`job.py`、`service.py`、`api.py` | HTTP 服务；鉴权、消息分帧、隔离、截止时间与进程组测试 |
| `adapter/windows_bridge.py`、`bridge_protocol.py`、`windows_job.py`、`agent/windows_worker.py` | `adapter/windows/bridge.py`、`protocol.py`、`job.py`、`worker.py` | 启动组合与 Windows worker；传输/哈希/租约/取消测试，以及真实 Linux→Windows→Vivado 链路 |
| `scripts/batch_eval.py`、`run_bridge_benchmark.py` | 保持现有 `scripts/` 入口 | 评估命令；用量、证据与报告测试 |

来源工作区还包含未被引用的独立原型 `agent/llm_client.py`。其中第二套 HTTP
传输采用不同的响应与异常结构，可以重命名生成模块，还会序列化任意异常文本。
生产代码和维护中的命令均未调用它。现用 `ChatClient` 保留有界 OpenAI 兼容请求、
禁止重定向和错误净化规则；RTL 提取继续由求解器负责。未使用原型没有被复制成
第二个需要维护的客户端。模型选择与 GPU 部署不在本次融合范围内。

## 依赖与行为决策

`agent.main` 调用 `bootstrap`，由后者创建具体模型并选择原生或 Windows 验证
函数。`solver` 导入模型与验证接口、上下文和运行状态；`verification` 调用核心
RTL 与 Vivado 工具；工具使用原生执行层。Windows 传输只在独立 worker 进程中
导入核心工具代码，不参与 RTL 结论判定。只有选中 Windows 后端时，`bootstrap`
才加载 Windows 桥接，因此原生安装可以完全不包含 `adapter/windows/`。
`serve` 管理 HTTP，以及运行公共命令行入口或未修改基线的子进程。`scripts` 只
消费生产公共 API，生产代码从不导入它。`scripts.check_boundaries` 检查上述依赖
方向和包循环，包括包初始化文件。

以下必要行为变更独立于文件移动：

| 变更 | 原因与影响 | 验证 |
| --- | --- | --- |
| 候选失败留在运行证据中，不自动创建开发故障 | 失败的 RTL 候选是解题数据，不是编码智能体缺陷。开发命令行仍可通过 `scripts.incident_memory` 显式记录；只有存在明确故障链接时，收尾检查才审计它。 | Windows 失败→修复完整流程；开发故障与收尾契约 |
| 运行时经验读取经整理的 `skill/rtl-error-memory-retrieval/experiences/lessons.json` | 防止开发故障与 `.agents/skills/` 成为比赛输入。 | 上下文反馈测试与读取路径扫描 |
| Windows worker 通过 `python -m adapter.windows.worker` 启动 | 移除 `sys.path.insert`；模块解析以明确的仓库工作目录为根。 | 真实 WSL worker 探针与完整桥接测试 |
| 单文件编译使用共享进程清理和可选 `EDA_TMP` | 保留标准输出/错误分离及旧版返回字典，同时报告后代进程清理失败。 | 成功/失败/超时契约、原生中断、真实 Windows 执行路径 |
| 完整流程接受 `required_version`，并显式使用 `xelab -timescale 1ps/1ps` | 保留来源自测要求，而不替换基础 Vivado 实现。 | 完整流程与真实 Windows 自测 |
| 桥接基准输出默认放在源码树外 | 避免把生成的轨迹、EDA 包和报告混入代码。 | 批量/评估测试与忽略文件审计 |
| 仅 Windows 后端加载 Windows 桥接 | 保持平台适配器可移除，且不破坏原生启动。 | 不含 Windows 代码的副本运行公共模拟/原生命令行；完整目标运行覆盖真实桥接 |

| 兼容入口 | 调用方与保留原因 | 移除条件 |
| --- | --- | --- |
| 经 `adapter/adapter.py` 暴露的 `adapter.run_vivado` | 已公开的单文件 Python API；`adapter.__init__` 转发到核心工具 | 清点外部导入，并迁移到 `agent.tools.vivado.single_file.run_vivado` |
| 经 `adapter.__init__` 暴露的 `adapter.run_flow` | 既有包 `__all__` 和文档化导入 | 清点下游导入，并迁移到 `agent.tools.vivado.flow.run_flow` |
| `agent.vivado_agent` 命令行入口 | `scripts.vivado_verify`、README 和 WSL 指南依赖其参数契约 | 将调用方迁移到维护中的替代入口，并确认外部命令行使用者 |

以上兼容入口都没有保留第二套工具实现。`scripts.vivado_verify` 是显式添加故障
记录的开发命令行入口。旧原型和仅存在于来源工作区的模块路径在本分支均无活跃
调用方。

## 测试清单与验证

迁移基线收集到来源工作区 164 个实际测试 ID 和基础分支 35 个测试 ID。来源套件
155 项通过、9 项因环境明确跳过；基础套件 29 项通过、6 项跳过。当前测试 ID
映射保存在 `/tmp/fodex-fusion-validation` 下的外部验证产物
`after/source-to-target-test-ids.csv`。全部 164 个来源 ID 都映射到实际存在的当前
ID。其中一个来源进程测试映射到已有基础执行器测试，避免重复断言。Windows
路由和开发收尾测试更名，是因为后端选择现归启动组合所有，任务候选失败也不再
要求创建开发故障；其他 ID 只改变模块路径。当前测试发现最初包含 177 个 ID，
包括基础截止时间/执行测试和新增编译器/检查器测试。下文审计跟进又增加 4 个
回归 ID，同时保留所有原有 ID，共 181 项。

验证命令和原始输出保存在外部验证目录，不提交到仓库。真实 API/模型部署、Linux
原生 Vivado、本次融合后的 GUI 导出、容器打包和官方比赛评分均不在本任务已验证
范围内。

## 融合验证（2026-09-29）

以下命令均设置 `PYTHONDONTWRITEBYTECODE=1`、不设置 `PYTHONPATH`，并将
`TMPDIR`、`EDA_TMP`、故障目录和运行根目录指向
`/tmp/fodex-fusion-validation`。Windows 测试还显式接收 Windows Python 与
Vivado 路径，并把 Windows EDA 临时数据写入 Windows 用户临时目录。完整命令、
环境记录和原始日志与测试 ID CSV 一同保存在该外部验证目录。

| 检查 | 退出码 | 结果 |
| --- | ---: | --- |
| 目标工作区以 Windows 桥接测试配置运行 `python3 -B -m scripts.closeout run` | 0 | 收集 177 项；171 项通过、6 项跳过；收尾 `pending=0` |
| 干净代码副本运行 `python3 -B -m scripts.closeout run` | 0 | 收集 177 项；168 项通过、9 项跳过；收尾 `pending=0` |
| Windows Python 直接运行 `tests.contract.test_vivado_agent.RealVivadoTests` | 0 | 5 个真实用例通过，包括完整流程和 4 条负向路径 |
| Windows Python 对外部正确/错误 RTL 直接调用 `adapter.run_vivado` | 0 | 工具返回码为 0/1，并与成功状态一致 |
| `python3 -B -m scripts.check_boundaries` | 0 | 检查 79 个模块；无禁止导入或循环 |
| `python3 -B -m scripts.check_docs_links` | 0 | 检查 11 份指南；无损坏的本地链接 |
| 编码 Skill 同步检查器 | 0 | 9 个编码 Skill；路由和链接通过 |
| 干净副本中的生产导入冒烟测试 | 0 | 导入 44 个模块，未创建进程、套接字或运行目录 |
| 不含 Windows 代码的副本以模拟/原生配置运行 `python3 -B -m agent.main` | 0 | 缺少适配器包时，公共命令行返回 `mock_contract_only` |
| 基线哈希与测试 ID 比较 | 0 | `baseline.py`、`run_baseline.sh` 与 main 相同；全部 164 个来源 ID 已映射 |

目标工作区第一次全量运行发现 Windows 取消**测试夹具**存在竞态：PID 文件在
JSON 写入完成前已经可见。原始失败日志和故障记录仍保存在 `incidents/`。夹具
改用已有原子协议写入器后，真实取消测试重跑通过，随后得到上表中的目标全量
通过结果。最终运行使用新的故障目录，没有删除该失败证据。最终测试前后的目标
Git 状态（包括被忽略路径）完全一致。

目标工作区跳过的 6 项包括 5 项需要 Windows Python 原生调用的真实 Vivado 测试
（已按上表另行运行）和 1 项可选 Matplotlib 测试。干净副本还额外跳过 3 项真实
Windows 桥接测试；这些测试已在目标工作区全量运行中执行。没有调用真实模型
API：未配置模型 URL、模型名或 API 凭据。GUI 导出已在第一批基础迁移中验证，
且不受本次融合影响。

## 审计跟进（2026-09-30）

独立审计发现两个残留集成缺陷。经整理的运行时目录丢失了全部八条历史验证字段，
导致读取器面对 `syntax error`、`wall clock timeout` 等诊断时无法返回经验。现在
八条记录都具有明确的 `verification.status: "verified"` 和非空
`verification.basis`；这些字段从原始证据整理而来，并保留真实工具、故障注入或
进程测试的实际范围。上下文检索要求两个字段同时存在。运行时知识 README 现已
说明活跃只读加载器和准入规则；开发目录没有变化，也不会被运行时扫描。

`agent.tools.types` 是 `ToolResult` 和 `Status` 的唯一所有者。
`agent.verification.base` 向求解器调用方暴露同一轻量类型。原生验证直接转发核心
结果而不重建对象，Windows 结果也已使用该核心类型。字段名、序列化、判定、
可重试性和证据均未改变；执行与传输行为也没有变化。

两个新增运行时/后端回归用例先在被审计代码上失败，确认两个诊断分支都缺少经验，
并且结果类身份不同。修复后，63 项聚焦测试通过。测试发现现收集 181 个 ID：
保留此前全部 177 个 ID，并增加 4 项，分别覆盖真实下一轮生成经验、全部八条整理
经验、排除未验证证据，以及共享后端结果类型身份。因此原有 164 项来源映射仍然
有效。

目标工作区和独立干净副本的全量收尾运行都以 0 退出：181 项测试中 172 项通过、
9 项因环境跳过、`pending=0`。依赖检查器覆盖 80 个模块，无违规或循环；Skill
路由和本地链接通过。失败复现、聚焦/全量日志、清单差异和准确验证命令保存在
源码树外的 `/tmp/fodex-fusion-closeout-20260930`。上文已有的真实 Windows/Vivado
证据继续保留；本次跟进既未改变进程执行或线协议，也未重复运行这些工具。

## 最终系统审查（2026-09-30）

审查依据架构和编码 Skill 指令，追踪了命令行/服务组合、求解器与模型接口、
验证/工具调用、Windows worker 归属、运行证据和开发命令。当前未发现禁止导入
或循环，但检查器有两处遗漏，可能放过未来违规：包初始化文件不在职责规则中，
直接导入包根目录也可以绕过规则。现在两者都遵循与普通模块相同的职责规则；
测试同时保留一个合法的包内公共重导出。

另一个发布缺陷也已复现：验证器返回 `failed` 且 `retryable=False` 时会停止循环，
但仍保留被拒候选。现在求解器先将其失效，再决定停止或重试。其他 unavailable/
unknown 发布行为和工具判定逻辑保持不变。

维护中的 Skill 归属和团队路线文档现已反映实际加载器与服务。开发错误经验 Skill
也改为说明真实收尾契约：未链接的任务候选失败不是开发故障，显式故障链接才接受
审计。其注册表哈希与路由审查已同步，历史开发目录未被编辑。架构扩展点现明确
模型、工具、后端、解题策略和开发工作的实现归属、组合函数与验证范围。本地链接
检查涵盖 AGENTS、本融合记录和全部现行指南。

新增回归先在保存的修复前实现上运行：共 4 项，3 个缺陷用例失败，合法重导出
通过。修正后的独立代码副本随后运行 `scripts.closeout run`：185 项测试、176 项
通过、9 项环境跳过、退出码 0、`pending=0`。此前 181 个 ID 和原始 164 项来源
映射全部保留。边界检查覆盖 80 个模块，违规/循环均为 0；16 份指南没有损坏的
本地链接；9 个编码 Skill 全部通过同步检查。命令、修复前证据、清单和准确变更
保存在 `/tmp/fodex-architecture-final-a88qow50`。

核心工具、原生执行、Windows 传输、模型传输和 HTTP 代码与此前审查副本逐字节
一致。既有真实工具证据保留其记录范围；没有重跑实时工具或模型 API。官方基线
保持不变，生成的验证数据也始终位于源码目录之外。本次没有执行提交或发布。
审查期间，来源工作区同时出现 README/基线文档状态变化；本次审查没有写入该
工作区，也没有覆盖这些变化。
