# 容器构建与单题运行

本 Dockerfile 基于用户提供的当前平台镜像 digest，复用镜像内的 Python 3.14、
ROCm、llama.cpp 和 Vivado 2026.1。构建阶段安装 `requirements.txt` 中固定的
Agent 依赖（含 `pyslang==12.0.0`），运行阶段不下载模型或安装依赖。

## 构建

需要能够访问平台内网镜像仓库的 Docker 构建主机，以及构建期间的 Python 包索引访问。
当前运行模型的 notebook 实例未安装 Docker，不应在其中直接执行以下构建命令。

在仓库根目录执行：

```sh
docker build -t fodex:rtl-agent-local .
```

默认基础镜像为：

```text
10.5.10.12:1808/radeon-cloud-global/fpgachina-rtlhls@sha256:a7cf627e11708e8a6dcd9de689ff934f7b450b79369ebc7bb0217e8b54d81e56
```

更换环境时可显式传入 `--build-arg BASE_IMAGE=<兼容镜像的完整引用>`，并重新验证
Python、GPU 架构、运行库和工具链。构建会检查 Python 版本、llama-server、EDA
路径与基础命令；然后检查软件导入和两个 CLI 入口，不调用模型或 Vivado。
Python 包只接受二进制 wheel；目标平台缺少 wheel 时构建会失败，需要解决依赖兼容性。

镜像中应用位于 `/opt/agent`，包含 `agent/`、运行时 `skill/`、`serve/`、模型声明、
manifest、报告、两种单题入口及官方 `baseline.py`。`.dockerignore` 使用白名单，
将开发流程、Windows 适配器、测试、已有运行记录和权重排除在构建上下文之外。
默认原生后端无需 Windows 适配器；开发检查仍在源码工作区运行。

## 准备权重和运行目录

按 [model/MODEL.md](../model/MODEL.md) 指定的 revision 下载 GGUF，并在复制后核对：

```sh
sha256sum /path/to/weights/Qwen3.8-27B-Q4_K_M.gguf
```

结果应为 `880a52af8317974f7b4b064a6bc29ff49e188b91aa218e08eea3078b6b1cc673`。
权重文件不进入镜像。下面把权重目录只读挂载到 manifest 声明的位置，题目和输出
分别挂载到 `/inputs`、`/outputs`。宿主机上的三个目录需事先存在。

在有 Docker 和 AMD 设备权限的宿主机执行，`RENDER_DEVICE` 改成实际分配 GPU 的设备：

```sh
export RENDER_DEVICE=/dev/dri/renderD129
docker run --rm -it --init \
  --device=/dev/kfd --device="$RENDER_DEVICE" \
  --mount type=bind,src=/path/to/weights,dst=/workspace/models/qwen3.8-27b-q4_k_m,readonly \
  --mount type=bind,src=/path/to/tasks,dst=/inputs,readonly \
  --mount type=bind,src=/path/to/outputs,dst=/outputs \
  fodex:rtl-agent-local
```

只传入一个 GPU 的 render 设备，以满足现有启动监管器的单卡检查。云端平台直接
分配设备时沿用平台的映射方式；不要在已占用同一张卡的现有模型旁再启动第二份。
`--init` 用于回收退出的后代进程。

进入容器后，依次执行：

```sh
./serve/llamacpp.sh --check
./serve/start.sh
./run.sh /inputs/task-001 /outputs/agent-task-001
./run_baseline.sh /inputs/task-001 /outputs/baseline-task-001
```

`serve/start.sh` 启动常驻推理服务并等待就绪。容器默认命令为 Bash，清除基础镜像
可能继承的 entrypoint；不在容器启动或 `run.sh` 中隐式启动常驻模型。
正式使用时同一容器内只需先执行一次 `start.sh`，之后可连续调用两种单题入口。

Dockerfile 不再重复写模型名、推理端口、思考设置和 Agent 预算；CLI 与 HTTP 启动层
共用 manifest 默认值，显式 `docker run -e ...` 覆盖优先。当前为本地 8000 端口、
开启思考并声明`reasoning_effort=medium`，Agent默认900秒、最多3轮，动态分配思考额度。
首轮正文预留8192 token，修复轮按代码长度预留；初始速度50 token/秒，后续按本题实测更新。
检查估计预留71秒，仅参与预算计算；模型调用与普通Vivado检查使用剩余工作时间，留5秒提交。
总生成上限使用剩余上下文容量，旧20480上限不参与动态模式。
共用推理启动器默认思考预算16384 token，Agent按请求发送动态额度，最多16384；低于配置下限（默认1024）时跳过调用并选择已有候选，关闭思考时省略额度字段。
完整算法见[模型调用资源分配](模型调用资源分配算法.md)。
模型上下文、并发槽和 MTP 也由
manifest 声明，本地默认每槽 32768、单槽、MTP 关闭。Skill 默认开启，
可通过 `docker run -e AGENT_SKILLS=...` 覆盖。自测台功能已从当前版本移除，
manifest 不再声明 `agent.selftest`，部署时不要配置旧的自测模式。

临时工作写入 `/var/tmp`，解题输出写入挂载的 `/outputs`。容器内的经验候选审查区
默认在 `/var/tmp/fodex/experience-review`，不修改打包源码；需要持久保存时可通过
`-e FODEX_EXPERIENCE_REVIEW_ROOT=/outputs/experience-review` 覆盖。其他 `/var/tmp`
日志和临时文件会随 `--rm` 容器删除，结束前将需要的证据复制到输出挂载目录。

## 当前验证范围

当前已从现有实例只读核对基础镜像所需的路径与命令。Dockerfile 会在真正构建时
验证固定 Python 依赖与 CLI 导入；源码工作区的静态和打包检查不能替代镜像构建。
本轮另外在本地 `/tmp` 的隔离 Python 3.14.8 环境离线安装了全部八个固定依赖，
按 Dockerfile 的 COPY 清单暂存运行包：五项导入、CLI、配置及 Skill 加载检查通过；
启动、基线哈希和模拟模型服务端到端测试共八项通过。这些检查没有启动真实模型或
调用 Vivado。云端镜像核查的 Python 为 3.14.7，本地检查不等同于该镜像的完整运行。
本地 WSL 没有启用 Docker Desktop 集成，云端实例也没有 Docker，因此本轮尚未
完成真实镜像构建、GPU 容器运行或 Vivado 容器验收。

需要远程投题时，在 `start.sh` 后安全设置 `FPGACHINA_TOKEN`，运行
`python3 -B -m serve.api --port 7860`。服务已支持异步投题、查询与 nonce 幂等；
默认直接从分配 GPU 的 sysfs 采集显存。HTTP 工作根和 EDA 临时数据使用本地
`/var/tmp`，题后清理 EDA 目录。正式入口拒绝与 manifest 不一致的思考覆盖。
本地软件验证不代表公网远程投题已验收。上下文长度待处理项本轮保持原样。
