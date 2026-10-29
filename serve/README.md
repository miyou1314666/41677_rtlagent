# 推理与投题服务启动

`start.sh` 是常驻进程启动入口：启动本地推理服务、确认模型就绪后返回，
单题仍由根目录的 `run.sh` / `run_baseline.sh` 执行。当前使用 llama.cpp ROCm 后端，
启动与显存监管逻辑适配自本地已有的 `cloud-qwen38/serve_qwen38.py`。
脚本不会下载权重、安装推理后端、启动 HTTP 投题服务或创建容器。

## 准备与执行

本版本默认使用 `dense-q4-unroll2` 优化 HIP 库。源码部署时，先在仓库根目录执行
`python3 -B -m serve.operators.build`；Dockerfile 会在构建阶段完成同一离线安装。
完整源码、固定产物、校验值和对照说明见[优化算子交付](operators/README.md)。
Agent 与 baseline 共用这份后端；`start.sh` 会检查实际加载的库，拒绝把已有 stock
服务当成优化服务复用。若仅做 stock 对照，须对整套服务显式设置 `FODEX_OPERATOR_PROFILE=stock`。

需要 Bash、Python 3.11+、curl、`setsid`、`flock`、兼容 GPU 的 llama.cpp/ROCm，
以及本地 GGUF 权重。项目的 `requirements.txt` 只安装 Agent 软件依赖，不包含 llama.cpp；
推理栈由目标平台镜像或部署环境提供。

使用根目录 Dockerfile 构建时，这些软件依赖和启动文件会一起打包；权重通过
外部只读挂载提供。

先按根目录 [README](../README.md) 配置同一个终端中的模型和 Agent 环境变量，再运行：

```sh
export PATH=/opt/python/bin:$PATH
export MODEL=/workspace/models/qwen3.8-27b-q4_k_m/Qwen3.8-27B-Q4_K_M.gguf
export LLAMA_SERVER=/opt/llamacpp/llama-server
export AGENT_TMP=/var/tmp EDA_TMP=/var/tmp/eda
./serve/llamacpp.sh --check
./serve/start.sh
```

服务绑定 `127.0.0.1`。`start.sh` 默认读取 [manifest.json](../manifest.json)
中的模型名和端口；`llamacpp.py` 还读取上下文长度、并发槽和 MTP 配置。已有服务的 `/v1/models` 必须包含
同名模型才视为就绪。并发启动通过日志目录中的 `start.lock` 串行执行；同一个服务
应使用同一日志目录。新服务提前退出或启动等待超时，脚本返回非零状态。

| 环境变量 | 默认值或作用 |
| --- | --- |
| `MODEL` | manifest 的 `model.local_path`，必须是已存在、大小匹配的 GGUF 文件 |
| `LLAMA_SERVER` | `/opt/llamacpp/llama-server` |
| `FODEX_PYTHON` | `python3`，可改为目标平台的 `/opt/python/bin/python` |
| `MODEL_NAME` | manifest 的模型名，也是 `/v1/models` 返回的模型标识 |
| `PORT` | manifest 的推理端口，当前为 `8000` |
| `MAX_LEN` | manifest 的上下文长度，当前为 `32768` |
| `LLAMA_RUNTIME_DIR` | `$AGENT_TMP/fodex-llamacpp`，存放 PID、运行配置和显存记录 |
| `START_TIMEOUT_S` | `900`，启动等待秒数，必须为正整数 |
| `SERVE_LOG_DIR` | `$AGENT_TMP/serve-logs`；未设 `AGENT_TMP` 时为 `/var/tmp/serve-logs` |
| `EDA_TMP` | `/var/tmp/eda`，专用 EDA 临时根目录 |

覆盖模型名、端口或上下文长度时，同步更新 manifest、Agent 的端点与模型变量，
以及部署文档。`llamacpp.sh` 的 `--context-per-slot`、`--parallel` 和 `--mtp-draft`
可用于显式试验；正式运行须与 manifest 一致。本地新配置为每槽 32768、单槽、关闭 MTP，
启动命令的总 `--ctx-size` 为 32768；`--reasoning-budget 16384` 是Agent和官方baseline
共用服务的默认值，Agent每次请求可通过`reasoning_budget_tokens`分配本轮额度。
单卡，flash attention开启，f16 KV cache，batch/ubatch均为2048，16个CPU线程。
思考开启、medium。
本次未改变云端服务；复用已运行服务不会使新参数自动生效。

监管器沿用现有部署的 30,000,000,000 字节停止阈值，每 50 ms 采样分配卡的总显存，
超过阈值便结束自身启动的模型进程组，给 32 GB 上限保留余量。这是用户态保护，不能
保证捕获所有瞬时峰值。它要求恰有一个分配的 render 设备，且新启动时显存占用小于
1 GB；已有同名健康服务由 `start.sh` 复用，不会因重复执行而重启。

启动时核对权重文件是否存在及文件大小，不重新读取 17 GB 文件计算哈希。
首次复制或下载权重后，应使用 `sha256sum` 与 manifest 的 `model.sha256` 比对。
本次权重 revision、量化及后端版本已核实；manifest 的显存值是只读检查时的快照，
最终题集峰值仍待验收。其他机器上须重新核对安装路径、运行库和硬件。

`start.sh` 不能修改调用它的终端环境。Agent 与 HTTP 服务的默认配置由启动层从
manifest读取，无需逐项导出；需要覆盖的环境变量在调用前显式导出。默认开启动态预算，
总生成上限使用剩余上下文容量；思考额度按剩余时间与正文预留计算，最多16384 token，
低于 `Limits.min_thinking_budget_tokens` 时跳过调用并选择已有候选，下限默认1024，显式关闭思考时不应用。初始速度50 token/秒，后续按本题实测更新。默认时限900秒，提交预留5秒，自测台功能已移除。
旧20480上限仅用于关闭动态预算的模式；官方baseline仍固定16384。
HTTP 服务额外支持 `FODEX_MAX_DEADLINE_S`
和命令行 `--max-deadline-s` 设置接收上限，后者优先；显式请求时限不能超过上限。
`run_baseline.sh` 与 `baseline.py` 必须保持官方原样，不能靠修改基线补启动逻辑。

## 日志与临时目录

推理日志默认位于 `/var/tmp/serve-logs/llamacpp.log`。失败时先检查 GGUF 路径、
llama.cpp/ROCm 是否安装、端口是否被其他模型占用，以及设备架构和可用显存。
监管器从镜像 1 号进程中只继承 GPU 运行库相关路径，并配置 llama.cpp 随附的
rocBLAS 库目录。需要调整后端命令时编辑 `llamacpp.py`，不要修改官方基线。

沿用官方示例的清理策略：每十分钟检查一次 `EDA_TMP` 的直接子目录，整棵子树
两小时没有修改才删除，以 `flock` 避免重复启动清理循环。不要将源码、权重或唯一
证据副本放在这里。Agent 运行归档仍由现有运行证据机制管理。

## HTTP 投题服务

先运行 `start.sh`，再从安全设置了 `FPGACHINA_TOKEN` 的同一终端执行：

```sh
./serve/run_api.sh start
```

服务只绑定 `127.0.0.1`，向平台暴露 7860，不暴露推理端口。所有接口均要求
`Authorization: Bearer <令牌>`，令牌不写入命令示例、日志或仓库。

| 请求 | 响应 |
| --- | --- |
| `GET /v1/health` | 模型可访问、Agent 工具可发现且显存采样有效时返回 `ready=true`、`track=rtl`、模型名和实测显存 |
| `POST /v1/solve` | 校验后立即返回 `202`、`job_id`、`task_id` 和任务状态 |
| `GET /v1/jobs/<job_id>` | 返回 `queued / running / done`；完成后附 `solution`、JSONL `trace` 和 `elapsed_s` |

同一 nonce 在服务的整个运行期间只创建一个任务，执行中或完成后的重复请求都返回
同一编号；不因重复请求改变原题、重新计时或再次执行。任务按接收顺序串行运行，
排队时间计入单题截止时间；排队过期或解题失败返回 `done` 和空解答，不增加预算。
任务编号和 nonce 映射属于服务进程；正式评测要求中途不重启，重启不恢复任务。
结果落本地文件，内存只保留任务索引和待执行请求。服务停止时拒绝新任务、取消活动
worker，并把排队任务结束为空结果。

默认每次健康检查直接读取当前分配卡的
`/sys/class/drm/<render>/device/mem_info_vram_used`，要求只有一个可见 render 设备，
用十进制 GB 报告总显存占用。无需额外启动采集器或填写静态显存值。
`--telemetry-file <path>` 可显式改用外部监控文件：包含 `model`、`vram_gb`、Unix 秒
时间戳 `ts`，每次采样不得超过 30 秒；无效、过期、无法采样或超过 32 GB 均不就绪。

HTTP 经根目录 shell 入口启动单题，沿用 `run.sh` 的授权默认值。启动时校验思考
设置与 manifest 一致，并启用 Linux child subreaper；每题在独立进程组中执行，
超时时先向整组发送 SIGTERM，再在同一截止时间内 SIGKILL、等待及回收孤儿子孙。
`run.sh` 的工具留在该题进程组中，常驻模型仍由 `start.sh` 分离启动。

工作根由 `--work-root` 覆盖，默认 `$AGENT_TMP/service`，未设置 AGENT_TMP 时为
`/var/tmp/fodex/service`。每题保留有界结果及运行证据供查询和复核；大体积 EDA
目录在正常结束、异常和受监管的超时后删除。独立 CLI 也为单次运行分配并清理 EDA
目录；SIGKILL 无法执行 Python 清理时，由 HTTP 外层或 `start.sh` 空闲清理兜底。
不要将工作根指向源码、NFS 或内存盘。

本地模拟模型、协议及进程回收验证不能替代真实镜像构建、GPU/Vivado 和公网隧道验收。

## 比赛投题部署顺序

1. 在云端同一终端设置 `FPGACHINA_TOKEN`，可从持久盘的环境文件加载。令牌不放进仓库。
2. 启动共享推理服务，再启动投题 API：

```sh
export PATH=/opt/python/bin:$PATH
export AGENT_TMP=/var/tmp/fodex EDA_TMP=/var/tmp/eda
./serve/start.sh
./serve/run_api.sh start
./serve/run_api.sh status
```

`run_api.sh start` 在后台分离运行，退出 SSH 后仍保持服务；`stop` 停止投题服务，
`status` 检查当前状态。它使用 `FODEX_PYTHON`（默认 `python3`），可用 `API_PORT`
或 `--port` 指定端口。API 退出后清理其任务子进程，并在约 1 秒后重新启动 API；
重新就绪还包括启动检查耗时。任务状态与 nonce 映射不跨重启恢复，不自动重投失败题目。
开端口前校验现有 Agent 预算与离线 tokenizer，沿用 main 的模型、思考设置和求解逻辑。
启动与健康检查还通过 llama.cpp `/props` 核对实际权重路径、每槽上下文与并发数。

3. 本地无令牌健康检查应返回 401；带令牌应返回 `ready=true`、`track=rtl`：

```sh
curl --noproxy '*' -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:7860/v1/health
curl --noproxy '*' -H "Authorization: Bearer $FPGACHINA_TOKEN" http://127.0.0.1:7860/v1/health
```

4. 确认本地就绪后，再安装并建立平台公网隧道：

```sh
/var/run/secrets/frp-self-service/install
env -u http_proxy -u https_proxy -u HTTP_PROXY -u HTTPS_PROXY \
    "$HOME/.local/bin/rc-tunnel" expose --port 7860
"$HOME/.local/bin/rc-tunnel" status
grep -E '^\s*serverAddr' "$HOME/.local/state/rc-tunnel/frpc.toml"
```

status 须为 `active`。平台连续约一分钟探测不到本地端口时会收回隧道；
启动顺序与后台监管用于保持该端口在线。按已收到的平台通知，serverAddr 应为 `rc-tun-cn.anruicloud.com`。
公网网址以当前 status 的 URL 为准；重新 expose 可能改变网址。只暴露投题端口 7860。

5. 在自己的电脑安全设置同一个令牌和 `PUBLIC_URL`，从外部检查健康，或模拟官方投题：

```sh
python scripts/submission_smoke.py --base-url "$PUBLIC_URL" --out /path/to/new-health-check
python scripts/submission_smoke.py --base-url "$PUBLIC_URL" \
    --task tests/fixtures/submission_smoke --out /path/to/new-posting-check
```

第二条依次提交 agent 和 baseline，并核对 202、nonce 去重、轮询完成、返回代码与 JSONL
trace。`interface` 使用空串，接口来自题面。结果由官方轮询 `GET /v1/jobs/<job_id>` 取走。
该客户端检验投题协议，不给生成代码评定官方功能等级。
