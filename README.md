<p align="center">
  <img src="figure/fodex-logo.png" alt="Fodex Logo" width="180">
</p>

# Fodex

## 比赛背景与获奖情况

Fodex 是中南大学 LLZ 队在第九届（2026 年）全国大学生嵌入式芯片与系统设计竞赛 FPGA 创新设计赛道中的参赛作品，所属方向为 AMD RTL/HLS 本地智能体设计赛道的 RTL track。赛题要求使用本地部署的模型，在规定的运行资源内根据自然语言规格生成 RTL，并通过工具验证与反馈修复完成设计任务。

团队获得全国一等奖及 AMD 企业杯。

赛事参考资料：

- [官方 RTL track 赛题与参考仓库](https://gitee.com/Vickyiii/rtlagent2026)
- [AMD 企业赛道仓库](https://gitee.com/Vickyiii/fpgachina26-amd)
- [官方投题接口与运行环境](https://gitee.com/Vickyiii/rtlagent2026/blob/master/docs/API_CONTRACT.md)
- [官方评分细则](https://gitee.com/Vickyiii/rtlagent2026/blob/master/SCORING.md)
- [官方代码封存与提交说明](https://gitee.com/Vickyiii/rtlagent2026/blob/master/docs/SUBMISSION.md)

**参赛版本说明：** 本仓库的 `main` 分支保留按赛事官方实际要求完成封存的最终参赛版本，封存后未继续优化参赛代码。该分支后续更新仅涉及项目说明、设计报告及相关文档图片，以及许可证和致谢信息，不改变参赛实现与运行配置。

## 项目介绍

Fodex 根据自然语言规格生成 Verilog/SystemVerilog，通过本地模型、运行时 Skill、静态检查和 Vivado 反馈完成多轮修复，最终输出 `solution.v`。方案面向 Linux、AMD GPU 和本地推理环境，模型生成与工具检查共用单题时间预算。

- [设计报告](REPORT.md)
- [模型与权重](model/MODEL.md)
- [服务部署](serve/README.md)
- [优化算子](serve/operators/README.md)
- [运行时 Skill](skill/README.md)

## 工作流程

![Fodex 总体架构与运行流程](figure/architecture/fodex_architecture.png)

1. 读取题面及模块接口，识别任务特征，选择相关 Skill 和已审核经验。
2. 结合剩余时间、上下文容量和代码输出预留，分配模型生成与思考预算。
3. 提取并归档候选 RTL，进行 Slang 静态检查、接口检查及 Vivado 验证。
4. 将工具诊断、对应源码和修复指导组织为下一轮上下文；在预算内修复并重新检查。
5. 根据候选及其检查记录选择结果，输出代码并保留运行记录。

主要设计包括动态预算、按任务结构加载的分层 Skill、诊断与源码关联、多轮候选保留，以及求解结束后的经验提取与独立审核。工具检查结果用于候选判断和修复，功能正确性由独立测试验证。完整设计、实验记录和失败分析见 [REPORT.md](REPORT.md)。

## 仓库结构

| 路径 | 用途 |
| --- | --- |
| `agent/` | 求解控制流、模型交互、上下文、核心检查工具及运行归档 |
| `skill/` | 比赛智能体读取的工作流、领域知识和已审核经验 |
| `serve/` | 本地推理服务启动、显存监管与 HTTP 投题接口 |
| `model/MODEL.md` | 模型来源、固定版本、权重校验及推理配置说明 |
| `scripts/` | 批量评测、独立评分、图形导出及经验维护工具 |
| `tests/` | 软件测试及 `fixtures/` 测试资料 |
| `figure/` | 设计报告与本说明使用的图片 |
| `manifest.json` | 模型、推理服务及 Agent 的启动配置 |
| `run.sh` | 单题 Agent 入口 |
| `run_baseline.sh`、`baseline.py` | 赛事方提供的原始基线入口与实现 |
| `Dockerfile` | 比赛运行镜像的构建配方 |

模型权重需单独下载，访问令牌通过环境变量配置，运行产物保存在仓库外。

## 参赛版本配置

启动配置以 [manifest.json](manifest.json) 为准，权重来源和校验信息见 [MODEL.md](model/MODEL.md)。封存版本的默认配置如下：

| 项目 | 默认配置 |
| --- | --- |
| 模型 | `Qwen3.8-27B-Q4_K_M`，当前使用原始模型的量化权重 |
| 推理后端 | llama.cpp ROCm，OpenAI 兼容接口 |
| 上下文 | 32768 token，单推理槽 |
| 思考 | 开启，`medium`，服务默认思考额度上限 16384 token |
| MTP | 开启，`mtp_draft=3` |
| HIP 算子 | `dense-q4-unroll2`，定尺寸 Q4、展开 2 次；Agent 与 baseline 共用 |
| Agent 预算 | 单题 900 秒，最多 3 轮，动态分配每轮预算 |
| FPGA 工具与器件 | Vivado 2026.1，`xczu3eg-sbva484-1-e`，native 后端 |
| 端口 | 本地推理 8000，HTTP 投题 7860 |

报告中的历史实验可能使用不同配置。若切换为微调权重，应同步更新 manifest 与模型说明中的来源、revision、模型名、路径、大小和 SHA-256，并重新验证推理配置与显存占用。Agent 与官方 baseline 共用相同模型和思考声明，基线文件保持原样。

## 部署与启动

以下命令在已配置 AMD GPU、ROCm、llama.cpp 和 Vivado 的 Linux 比赛环境中，从仓库根目录执行。Python 版本需为 3.11 或以上。

### 1. 准备依赖与权重

部署准备阶段安装软件依赖；正式运行前完成下载：

```bash
export PATH="/opt/python/bin:$PATH"
export FODEX_PYTHON="/opt/python/bin/python"
python3 -m pip install -r requirements.txt
```

按 [MODEL.md](model/MODEL.md) 中的固定 revision 下载 GGUF 权重，放到 manifest 的 `model.local_path`，并用 `sha256sum` 核对 `model.sha256`。推理后端由平台环境提供，`requirements.txt` 不安装 llama.cpp 或 Vivado。

源码部署另执行 `python3 -B -m serve.operators.build`，离线装配随仓库提供的已验证 HIP
优化库；Dockerfile 已包含同一步骤。安装和加载检查见[优化算子说明](serve/operators/README.md)。

在比赛平台环境中，可使用以下命令构建容器镜像：

```bash
docker build -t fodex:submission .
```

Dockerfile 使用固定的基础镜像 digest。运行容器时需按平台要求提供 GPU 设备和授权，将权重只读挂载到 manifest 指定位置，并为工作目录提供可写本地磁盘。镜像只包含比赛运行文件，软件测试和评测脚本在完整仓库中执行。

### 2. 配置运行目录与本地模型端点

```bash
export LLM_BACKEND=openai
export LLM_BASE_URL=http://127.0.0.1:8000/v1
export MODEL_NAME="$(python3 -c 'import json; print(json.load(open("manifest.json"))["model"]["name"])')"
unset LLAMA_SERVER
export NO_PROXY="127.0.0.1,localhost,::1,${NO_PROXY:-${no_proxy:-}}"
export no_proxy="$NO_PROXY"
export FODEX_VIVADO_BACKEND=native
export AGENT_TMP=/var/tmp/fodex
export EDA_TMP=/var/tmp/eda
export TMPDIR="$AGENT_TMP/tmp"
export FODEX_EXPERIENCE_REVIEW_ROOT="$AGENT_TMP/experience-review"
export PYTHONDONTWRITEBYTECODE=1
mkdir -p "$AGENT_TMP" "$EDA_TMP" "$TMPDIR" "$FODEX_EXPERIENCE_REVIEW_ROOT"

export XILINXD_LICENSE_FILE="${XILINXD_LICENSE_FILE:-2100@vivado-lic.fpgachina.svc.cluster.local}"
export FLEXLM_TIMEOUT="${FLEXLM_TIMEOUT:-300000000}"
```

比赛平台提供 `XILINX_VIVADO` 和上述 Vivado 授权服务。其他环境需配置自己的有效授权，并按本机安装位置设置 `FODEX_VIVADO_ROOT` 或 `XILINX_VIVADO`。模型端点、模型名及思考设置应与 manifest 一致。

### 3. 启动推理服务

```bash
./serve/llamacpp.sh --check
./serve/start.sh
```

`--check` 显示将使用的配置；`start.sh` 启动常驻推理进程并等待模型就绪。HTTP 投题服务在下一步单独启动。日志、显存监管和参数说明见 [serve/README.md](serve/README.md)。

### 4. 启动 HTTP 投题服务

在同一终端中安全设置赛事方令牌并启动服务：

```bash
read -rsp '请输入投题令牌: ' FPGACHINA_TOKEN
printf '\n'
export FPGACHINA_TOKEN
python3 -B -m serve.api --port 7860
```

服务绑定 `127.0.0.1:7860`，本地运行可直接访问。比赛平台通过 `rc-tunnel` 暴露投题端口，其他环境可按自己的网络条件配置访问方式。令牌通过环境变量传入。可在另一个已设置相同令牌的终端检查健康状态：

```bash
curl --noproxy '*' -fsS \
  -H "Authorization: Bearer ${FPGACHINA_TOKEN}" \
  http://127.0.0.1:7860/v1/health
```

| 接口 | 用途 |
| --- | --- |
| `GET /v1/health` | 检查模型、工具和显存是否满足就绪条件 |
| `POST /v1/solve` | 提交任务，返回任务编号 |
| `GET /v1/jobs/<job_id>` | 查询状态及完成后的代码、轨迹和耗时 |

## 单题运行

任务目录至少包含 `prompt.txt`，模块接口可放在 `interface.txt`。先启动本地推理服务，再运行；下面的任务路径替换为实际题目目录：

```bash
./run.sh /workspace/tasks/example_task /var/tmp/fodex/outputs/agent_example
./run_baseline.sh /workspace/tasks/example_task /var/tmp/fodex/outputs/baseline_example
```

输出目录包含 `solution.v` 和 `trace.jsonl`。Agent 还会保存候选、检查结果与求解记录；baseline 使用相同本地模型进行一次直接生成。

## 软件检查与评测工具

普通软件检查在完整仓库根目录执行：

```bash
python3 -B scripts/check_docs_links.py
python3 -B scripts/check_boundaries.py
python3 -B -m unittest discover -s tests -t . -v
```

依赖真实模型、Vivado 或特定操作系统的测试有单独的启用条件；普通软件检查使用模拟依赖，并按条件跳过真实工具测试。实际部署需在目标平台验证模型启动、Vivado、Agent 与 baseline 单题运行，以及 HTTP 投题流程。

| 工具 | 用途 |
| --- | --- |
| `scripts/batch_eval.py` | 批量调用单题入口，汇总结果与运行记录 |
| `scripts/ablation_judge.py` | 使用独立参考与测试台对候选评分 |
| `scripts/ablation_vivado_recovery.py` | 为已有候选补充缺失的 Vivado 检查证据 |
| `scripts/experience_candidates.py`、`scripts/experience_catalog.py` | 收集、审核后发布和维护经验 |
| `scripts/visualize.py`、`scripts/schematic_export.py` | 导出波形、资源统计及原理图 |

各脚本的参数可通过 `python3 -B -m scripts.<模块名> --help` 查看。评测输出、工具工作目录和审核记录应放在仓库外；详细实验数据与附件位置见 [设计报告](REPORT.md)。

HTTP 服务的完整部署步骤与模拟投题客户端见 [投题部署说明](serve/README.md#比赛投题部署顺序)。

## 许可与使用说明

本项目供个人学习、非商业研究及本地运行使用，欢迎交流实验结果与改进建议。请勿将本项目或其修改版本用于竞赛提交；商业及其他用途请通过 [Issue](https://github.com/miyou1314666/41677_rtlagent/issues) 联系团队授权。

完整条款见 [LICENSE](LICENSE)，第三方组件的来源与许可见 [第三方说明](THIRD_PARTY_NOTICES.md)。

## 致谢

感谢赛事组织方与 AMD 提供的赛题、计算资源和技术交流机会，感谢指导教师及所有在项目开发和参赛过程中给予帮助的朋友。

感谢每一位团队成员一直以来的努力与投入，共同完成项目开发、实验验证、材料整理和比赛答辩。

感谢 Qwen、llama.cpp、Slang 等开源项目及其贡献者，为本项目的模型部署、推理和 RTL 静态检查提供支持。

项目在功能、部署体验和文档方面仍有不完善之处。欢迎通过 [Issue](https://github.com/miyou1314666/41677_rtlagent/issues) 反馈问题、提出建议，或交流 RTL 智能体的设计与实践。
