# Fodex

AMD 选题一本地智能体赛道的 RTL Agent。模型生成或修复 Verilog/SystemVerilog，Agent 调用 Vivado 检查候选，依据反馈继续修复，并提交选定代码。

## 当前进度

更新日期：2026-10-17。历史开发测试以 Qwen3-14B 为主；当前云端模型为
Qwen3.8-27B-Q4_K_M，启动配置见下文。

| 内容 | 已完成 | 下一步 |
| --- | --- | --- |
| 解题闭环 | 单题入口、题目解析、候选生成、静态检查、Vivado 验证、反馈修复和答案发布已接通 | 按 14B 失败记录验证修复效果 |
| 接口检查 | 支持受限 ANSI/非 ANSI 声明；明确接口差异进入修复，解析不支持时可进入编译/展开诊断 | 检查历史拒绝与合法语法对照 |
| 工具错误归属 | 根据失败阶段、进程状态和源码诊断，区分候选错误、环境问题、取消和原因未确定 | 结合真实修复过程检查误判 |
| 时间与候选输出 | 总截止、验证预留、候选保留、选择和原子输出已实现；软件回归覆盖超时与取消 | 在 Linux 离线环境联合验收 |
| 模型客户端 | 支持 OpenAI 兼容端点、流式/非流式、思考开关和可配置采样；已修正流式字节计量 | 评估长思考控制；调整未配置采样时的处理 |
| 修复反馈 | 补充诊断保留各自位置，上限 2000 字符；上轮修改摘要优先保留当前报错附近的完整差异块，上限 1200 字符；历史修复请求重放通过 | 验证多轮修复的实际效果，补完 010/151 实测 |
| Runtime Skill | 按阶段加载；生成/修复投影模型执行段，检索已晋升经验；由 `AGENT_SKILLS` 控制 | Agent 核心改进验证后再优化 Skill |
| 服务与部署 | HTTP 服务、任务隔离、原生工具后端和开发用 Windows 桥接已实现 | 本地模型、Linux 原生 Vivado、离线镜像与完整评测 |

main整合后的UTF-8软件回归共1220项：1192项通过，27项按平台或外部依赖条件跳过，1项Windows超时清理测试遇到临时日志占用错误。该单项复跑通过，但进程清理警告仍待核对。诊断、Skill和状态型RTL专项测试132项通过。历史开发记录：已检查原三组 14B Agent 的 468 个运行记录，重放 100 份已归档修复请求、34 次格式恢复和 200 次上下文预算回退。014/155 两次真实修复均通过编译、展开和综合，独立功能判题均为 L1（0.2）；最新一轮约 254 秒完成并正常输出，功能仍未通过。010/151 的真实回复未完整接收。

## 待完成任务

1. 完成 010/151 历史候选的真实修复验证，并实测多轮修复摘要的效果。
2. 分析 014/155 残余功能错误，区分模型实现错误与 Agent 反馈缺口。
3. 完成长思考参数与首轮思考预算对照；采样设置随模型和后端配置。
4. 继续统一 dataset 中的测试入口和归档流程；批量对照配置现已记录实际采样与阶段预算。
5. 在目标 Linux 环境验证模型、Vivado、截止时间和答案输出，完成离线镜像。

测试结果存放在独立的 dataset。每次单题开发测试在 `test/` 下使用一个独立短目录，当前为 `015-005-feedback`、`015-006-feedback`；旧记录保留在原目录。

## 运行单题

安装依赖：

使用 Python 3.11 或以上；固定的 `pyslang 12.0.0` 安装到启动 Agent 的同一个
Python 环境。比赛离线运行前完成依赖安装，运行时不联网下载。

```sh
python -m pip install -r requirements.txt
```

输入目录包含 `prompt.txt`，接口文件 `interface.txt` 可选。运行前配置模型和 Vivado：

| 配置 | 用途 |
| --- | --- |
| `MODEL_NAME` / `LLM_MODEL` | 覆盖 manifest 的模型名；前者优先 |
| `LLM_BASE_URL` | 覆盖按 manifest 推理端口构造的本地端点，可用于开发 API |
| `LLM_API_KEY` | API 鉴权，安全输入后传给进程 |
| `LLM_STREAM` | `on` / `off`；默认读取manifest的`generation.stream=true`，Agent默认流式 |
| `LLM_ENABLE_THINKING` | `on` / `off`；未设置时使用 manifest 的思考设置，当前为 `on`，思考强度声明为 `medium` |
| `LLM_THINKING_FORMAT` | `top_level` / `chat_template_kwargs`，按后端接口选择 |
| `LLM_TEMPERATURE`、`LLM_TOP_P`、`LLM_TOP_K`、`LLM_MIN_P` | 本轮采样参数 |
| `FODEX_VIVADO_ROOT` | 本机 Vivado 安装目录 |
| `FODEX_REQUIRED_VIVADO_VERSION`、`FODEX_TARGET_PART` | 工具版本与目标器件；当前使用 `2026.1`、`xczu3eg-sbva484-1-e` |
| `AGENT_SKILLS` | `on` / `off`，默认 `on` |
| `AGENT_DEADLINE_S`、`AGENT_MAX_ROUNDS` | 覆盖 manifest 的整题预算与候选轮次，当前为 900 秒、3 轮 |
| `AGENT_DYNAMIC_BUDGET` | 默认开启；每次调用前按剩余时间、上下文和完整正文预留计算思考额度 |
| `AGENT_INITIAL_OUTPUT_TOKENS` | 首轮正文预留，默认8192 token |
| `AGENT_REPAIR_OUTPUT_GROWTH`、`AGENT_REPAIR_OUTPUT_MARGIN` | 修复正文预留：当前完整代码token × 1.25＋512，向上取整 |
| `AGENT_DECODE_TOKENS_PER_S`、`AGENT_PREFILL_ALLOWANCE_S` | 初始50 token/秒，后续按本题已完成调用的总生成token/总调用耗时更新；额外输入处理预留0秒 |
| `AGENT_MAX_TOKENS`、`AGENT_INITIAL_TIMEOUT_S` | 仅在关闭动态预算时限制总输出和首轮时长；首轮额外上限默认0，不恢复540秒限制 |
| `AGENT_VERIFICATION_RESERVE_S`、`AGENT_VERIFICATION_TIMEOUT_S` | 模型后检查估计71秒；Vivado超时默认0，使用剩余工作时间，保留5秒提交 |

CLI、HTTP worker 和容器共用 `agent/config.py` 的启动解析：**显式环境变量优先，
其余从 `manifest.json` 读取**。模型客户端只接收启动层传入的配置，不自行读仓库文件。
Skill 默认开启。Agent 执行 slang、接口检查和 DUT 的 Vivado 编译、展开、综合。

动态预算顺序执行，不提前给后续轮次划时间。完整候选保存后检查，需要修复时重新计算；
已耗时间由截止时钟扣除，不再重复扣初始化预留。思考额度每轮动态计算，最多16384 token，
低于 `min_thinking_budget_tokens` 时跳过调用并选择已有候选；下限在 `agent/solver/runtime.py` 的 `Limits` 中统一赋值1024，调整该值即可。显式关闭思考时不应用下限。旧20480总输出和阶段时限不参与动态计算。算法与参数见[模型调用资源分配](docs/模型调用资源分配算法.md)，
旧部署测速记录见[生成预算](docs/generation-budget.md)。云端服务配置保持原样。

2026-10-24 曾按归档恢复 hard30 首次完整对照的运行快照（历史 Off 18.0/30、On 22.1/30），
随后按要求合入 `feat/rtl-agent-integration` 的动态预算、RTL提取和诊断反馈更新。
当前工作树不再等同于该历史快照；既有实验归档不变，历史得分不代表整合后的代码成绩。
后续公开需求自检等独立工程试验没有因此恢复；模型、预算与采样仍以各轮冻结配置为准。

端点、模型、思考和采样由每次运行配置选择。历史 Qwen3-14B 思考测试使用
`temperature=0.6`、`top_p=0.95`、`top_k=20`、`min_p=0`；这些是历史实验的显式设置。
当前未覆盖时 temperature/top_p 为 `0/1`，stream 为 `off`，不额外发送 top_k/min_p。
批量测试记录实际解析参数；外层等待默认 930 秒，Agent 内部硬截止仍为 900 秒。

在配置好的终端执行：

```sh
python -B -m agent.main --input /path/to/task --output /path/to/output --experience-review-root /path/to/experience-review
```

Linux 也可使用 `./run.sh <task_dir> <out_dir>`。模型调用、候选、逐轮检查和最终选择保存在运行输出中；结构见[运行产物](docs/运行产物结构.md)。

当前 Agent 不含自测台，Agent 的 Vivado 检查包含编译、展开和综合；功能等级由解题结束后的独立判题器给出。

## 本地推理服务与官方基线

基础文件已按官方仓库 `f7a8bd4` 同步（2026-10-17）：`baseline.py` 原样使用
官方版本，`run_baseline.sh` 保持官方原样；`run.sh` 保留现有 Agent 入口，并在没有
外部配置时设置平台的 `XILINXD_LICENSE_FILE` 和 `FLEXLM_TIMEOUT`。

新增的 [manifest.json](manifest.json) 对齐已运行的云端实例：模型
`Qwen3.8-27B-Q4_K_M`，后端 `llama.cpp ROCm 0.4.0-dev f114f91`。
权重来源、revision、文件大小和 SHA-256 已从既有部署记录及实例配置核对；
本地新试验沿用每槽上下文 `32768`，默认单并发、总 KV 上下文 `32768`，MTP 关闭；
服务端增加 `--reasoning-budget 8196`。此前两槽配置保留为历史部署记录。
核查时分配卡显存快照为约 `22.48 GB`，不代表最终题集峰值。
详细声明见 [model/MODEL.md](model/MODEL.md)。Dockerfile 已补齐，真实镜像构建与完整部署验收仍待完成。

在已有 ROCm/llama.cpp 的实例中，复用下载好的 GGUF 权重和推理栈：

```sh
export PATH=/opt/python/bin:$PATH
export MODEL=/workspace/models/qwen3.8-27b-q4_k_m/Qwen3.8-27B-Q4_K_M.gguf
export LLAMA_SERVER=/opt/llamacpp/llama-server
export AGENT_TMP=/var/tmp EDA_TMP=/var/tmp/eda
./serve/llamacpp.sh --check                    # 只打印配置，不启动模型
./serve/start.sh
./run.sh /path/to/task /path/to/agent-output
./run_baseline.sh /path/to/task /path/to/baseline-output
```

本地推理服务不设置 API key；基线不发送鉴权头。请在干净终端中配置，避免继承开发 API 的
`LLM_API_KEY`、`SILICONFLOW_API_KEY` 或 `AMD_API_KEY`。开发 API 用法仍按上节配置。

`serve/start.sh` 在服务未就绪时启动仓库中的 `serve/llamacpp.sh` 和显存监管器，
等待 `/v1/models` 中出现声明的模型后返回；
重复执行会复用已就绪的服务，并用锁串行处理并发启动。常驻进程通过 `setsid` 脱离
单题进程组，日志写入 `$AGENT_TMP/serve-logs`，也可用 `SERVE_LOG_DIR` 指定。
它同时启动官方示例的 EDA 空闲目录清理循环，只应把 `EDA_TMP` 指向专用临时目录。
详细参数和失败排查见 [服务启动说明](serve/README.md)。

基线从 `manifest.json` 的 `generation` 读取思考设置；当前试验默认开启思考，
`reasoning_effort=medium`，与 Agent 共用。此前云端核查的关闭思考快照仍属历史记录，
修改本地 manifest 不会自动修改已运行的云端服务或评测快照。
Agent 启动层读取同一份声明并注入客户端，也支持声明中的 `reasoning_effort`。
直接运行 `python -m agent.main` 开发时可覆盖思考变量；正式 `run.sh` 与 HTTP 服务
会拒绝与 manifest 不同的思考设置、思考参数格式或显式固定思考预算覆盖。
动态预算按每次请求发送思考额度，不改共用服务的默认思考配置。
要改变正式思考模式，应修改 manifest，使方案与基线一起生效。
官方基线保持原样，其固定采样、输出上限和请求超时不受 Agent 变量覆盖。
基线输出上限固定为 `16384`，请求超时为 `840` 秒。详见[基线说明](docs/baseline.md)。

HTTP 默认请求时限和接收上限均为 900 秒。服务上限按命令行 `--max-deadline-s`、
`FODEX_MAX_DEADLINE_S`、`AGENT_DEADLINE_S`、manifest 的顺序确定；未给请求时限时
取 Agent 默认时限与服务上限的较小值，显式请求时限必须在上限内。服务启动后使用
该配置快照。若修改推理端口，直接调用官方基线前须显式导出同一个 `LLM_BASE_URL`。

`start.sh` 启动常驻推理服务；随后用 `FPGACHINA_TOKEN` 启动投题服务：

```sh
# 在本机安全设置赛事令牌后执行，不把令牌写入仓库。
python3 -B -m serve.api --port 7860
```

`POST /v1/solve` 立即返回 `202` 和 `job_id`，通过带鉴权的
`GET /v1/jobs/<job_id>` 查询 `queued / running / done`；只有 `done` 带结果。
相同 nonce 始终返回同一任务，不重新解题。队列串行执行，等待时间计入题目预算。
服务默认实时读取分配 GPU 的 sysfs 显存；采样失败或超过 32 GB 时健康检查不就绪。
HTTP worker 调用原有 shell 入口，复用授权默认值，并回收整题进程组及孤儿子孙进程。
HTTP 工作根默认 `$AGENT_TMP/service`（未配置时为 `/var/tmp/fodex/service`），保留查询
结果和运行证据，题后删除 EDA 临时目录。协议已补齐，真实云端隧道和 GPU/Vivado
全链路仍需部署验收，详见[服务说明](serve/README.md)。

## 容器构建

[Dockerfile](Dockerfile) 默认使用现有云端镜像的固定 digest，复用 ROCm、llama.cpp、
Vivado 和 Python，在构建期间安装固定的软件依赖。应用放在 `/opt/agent`；
模型权重通过只读挂载提供，运行时不下载。`.dockerignore` 排除权重、开发流程、
测试和运行产物，官方 `baseline.py` 与两种单题入口一起打包。

在可以访问平台镜像仓库、且有 Docker 的构建主机上执行：

```sh
docker build -t fodex:rtl-agent-local .
```

GPU 设备、权重和题目挂载，以及容器内的启动与单题运行命令见
[容器指南](docs/container.md)。本轮本地 WSL 与云端 notebook 均无可用 Docker 构建环境，
尚未完成真实构建与 GPU/Vivado 容器验收；已有模型服务保持运行。

## 开发验证

PowerShell 开发模型配置和Skill对照入口：[configure_siliconflow_qwen3.ps1](scripts/configure_siliconflow_qwen3.ps1)、[run_qwen3_skill_ablation.ps1](scripts/run_qwen3_skill_ablation.ps1)。测试模型和参数以实验配置为准，本地Rubric与独立判题结果分开报告。


软件检查：

```sh
python -B -m unittest discover -s tests -p 'test_*.py'
python -B -m scripts.check_boundaries
python -B -m scripts.check_docs_links
```

开发故障审计和已审查经验种子同步使用 `python -B -m scripts.closeout run`。真实 Vivado 回归由 `FODEX_TEST_VIVADO_ROOT` 显式启用；命令和结果解释见[Vivado 工具指南](docs/vivado-tools.md)。

候选时序报告按需在解题外生成：

```sh
python -B -m agent.vivado_agent --candidate-only --rtl /path/to/solution.v --top TopModule --timing-report --out /path/to/new-report --timeout 180
```

## 代码与资料入口

| 路径 | 职责 |
| --- | --- |
| `agent/` | 模型交互、上下文、求解控制、核心工具与运行证据 |
| `serve/` | HTTP 服务、启动和任务进程监管 |
| `adapter/` | 可替换的平台集成与 Windows 桥接 |
| `skill/` | 比赛运行时 Skill 和已审查知识 |
| `.agents/skills/` | 开发这个项目的 coding-agent 工作流 |
| `tests/`、`examples/` | 软件测试与公开 RTL 示例 |
| `scripts/` | 开发验证、评测和维护命令 |

- [开发规则](AGENTS.md) · [整体架构](docs/architecture.md) · [Skill 归属](docs/skills.md)
- [基线运行](docs/baseline.md) · [Windows/WSL 工具配置](docs/WSL调用Windows-Vivado.md)
- [迁移记录](docs/migration-plan.md) · [融合记录](docs/fusion-record.md)
- [团队协作](docs/Git使用与协作流程.md) · [正式报告](REPORT.md)
- 报告素材：[lxm](docs/report-materials/lxm积累的report.md)、[zyl](docs/report-materials/zyl积累的report.md)、[lg](docs/report-materials/lg积累的report.md)

项目仓库：[GitHub](https://github.com/miyou1314666/Fodex)。赛事接口与评分：[官方仓库](https://gitee.com/Vickyiii/rtlagent2026)、[API 契约](https://gitee.com/Vickyiii/rtlagent2026/blob/main/docs/API_CONTRACT.md)、[评分规则](https://gitee.com/Vickyiii/rtlagent2026/blob/main/SCORING.md)。
