# Fodex 开发版

本分支由负责 Fodex 主体开发的队友维护，用于主体功能开发和 API 快速验证，包含开发脚本、软件测试、示例及 Coding Agent Skill。

**最终离线部署使用 [main 分支](https://github.com/miyou1314666/41677_rtlagent/tree/main)**，由负责模型部署的同学维护。

## 1. 目录与文件

| 目录 | 职责 |
| --- | --- |
| [agent/](agent/) | 求解流程、模型交互、上下文管理、核心工具及运行归档。 |
| [skill/](skill/) | Fodex 解题时读取的运行时 Skill 和已审核经验。 |
| [serve/](serve/) | 本地模型服务启动、显存监管及 HTTP 投题服务。 |
| [model/](model/) | 模型来源、权重校验及推理配置说明。 |
| [adapter/](adapter/) | 环境适配，包含 WSL 调用 Windows 工具的桥接实现。 |
| [scripts/](scripts/) | 开发与评测命令，包括批量运行、独立判题、经验维护及图形导出。 |
| [tests/](tests/) | Python 软件测试，`fixtures/` 保存测试输入及参考材料。 |
| [examples/](examples/README.md) | Vivado 环境检查和开发验证使用的 RTL、测试台及约束。 |
| [.agents/skills/](.agents/skills/) | Coding Agent Skill，指导编码助手调用脚本完成开发、验证及维护。 |
| [docs/](docs/) | 成员开发记录及动态预算算法说明。 |

| 文件 | 职责 |
| --- | --- |
| [AGENTS.md](AGENTS.md) | 编码助手遵循的项目开发规则。 |
| [manifest.json](manifest.json) | 模型、上下文、生成参数及 Agent 预算的默认配置。 |
| [requirements.txt](requirements.txt) | Python 依赖及固定版本。 |
| [run.sh](run.sh) | Linux 离线环境的 Fodex 单题入口。 |
| [run_baseline.sh](run_baseline.sh) | 调用赛事方基线的单题入口，评测口径见[官方评分说明](https://gitee.com/Vickyiii/rtlagent2026/blob/master/SCORING.md)。 |
| [baseline.py](baseline.py) | 赛事方提供的基线实现，来源见[官方仓库](https://gitee.com/Vickyiii/rtlagent2026)。 |
| [Dockerfile](Dockerfile) | 离线运行镜像的构建配置。 |

赛事投题协议见官方 [API_CONTRACT.md](https://gitee.com/Vickyiii/rtlagent2026/blob/master/docs/API_CONTRACT.md)。

## 2. API 快速验证

通过 `agent.main` 调用 OpenAI 兼容的 Chat Completions API，使用本机 Vivado 检查生成的 RTL。以下命令在 Windows PowerShell、项目根目录执行。

### 2.1 环境准备

| 依赖 | 配置 |
| --- | --- |
| Python | 3.11 及以上，执行 `python -m pip install -r requirements.txt`。 |
| Vivado | 安装版本及器件包并配置授权。默认使用 Vivado `2026.1`、器件 `xczu3eg-sbva484-1-e`。 |
| 工具路径 | `FODEX_VIVADO_ROOT` 指定安装目录，版本和器件可通过 `FODEX_REQUIRED_VIVADO_VERSION`、`FODEX_TARGET_PART` 配置。 |
| API | 准备服务地址、模型 ID 和密钥。模型 ID 应与 `manifest.json` 中的 `context.tokenizer.models` 匹配。 |
| 环境检查 | 运行 [examples/README.md](examples/README.md) 中的 Vivado 示例。 |

### 2.2 模型与思考参数

| 环境变量 | 含义及默认行为 |
| --- | --- |
| `LLM_BASE_URL` | API 基础地址，客户端追加 `/chat/completions`。 |
| `MODEL_NAME` | 服务端模型 ID。当前 tokenizer 配置接受 `Qwen3.8-27B-Q4_K_M`、`qwen3.8-27b` 和 `Qwen/Qwen3.8-27B`。 |
| `LLM_API_KEY` | API 鉴权密钥。 |
| `LLM_STREAM` | 流式开关，默认开启。 |
| `LLM_ENABLE_THINKING` | 思考开关，默认开启。 |
| `LLM_THINKING_FORMAT` | 默认 `chat_template_kwargs`，发送嵌套的 `enable_thinking`。设为 `top_level` 时发送顶层字段。 |
| `LLM_THINKING_BUDGET_FIELD` | 默认 `reasoning_budget_tokens`，可按接口要求设为 `thinking_budget`。 |

思考强度由 `manifest.json` 的 `generation.reasoning_effort` 指定，当前为 `medium`。接入 27B API 时，按服务端要求选择思考开关位置和预算字段，并核对 `reasoning_effort` 的支持情况及 `max_tokens` 的额度含义。

默认开启动态预算和思考。每次模型调用前，Agent 计算本次可用的思考预算。预算低于默认下限 1024 token（包括 0）时，结束后续模型调用，进入候选选择。有符合发布条件的候选时输出该候选，否则输出空结果。

设置 `LLM_ENABLE_THINKING=off` 可关闭思考。此时请求按配置的字段位置发送 `enable_thinking=false`，并省略思考预算字段。预算计算与调用条件见[动态预算说明](docs/模型调用资源分配算法.md)。

更换模型时，同步配置匹配的 tokenizer 和上下文容量。模型名校验位于 [agent/models/token_count.py](agent/models/token_count.py)。

### 2.3 配置与运行

替换示例中的 API 地址和 Vivado 路径。下面保留主体默认的思考字段格式，按所用接口要求调整对应变量。

```powershell
$env:LLM_BASE_URL = 'https://<API服务地址>/v1'
$env:MODEL_NAME = 'qwen3.8-27b'
$env:FODEX_VIVADO_ROOT = 'D:/AMD/Vivado/2026.1'
$env:LLM_THINKING_FORMAT = 'chat_template_kwargs'
$env:LLM_THINKING_BUDGET_FIELD = 'reasoning_budget_tokens'
$apiKey = Read-Host 'API Key' -AsSecureString
$env:LLM_API_KEY = [System.Net.NetworkCredential]::new('', $apiKey).Password

python -B -m agent.main --input tests/fixtures/submission_smoke --output outputs/api-smoke
```

| 输入参数 | 含义 |
| --- | --- |
| `--input` | 题目目录，包含 `prompt.txt`，可选 `interface.txt`。示例题目见 [prompt.txt](tests/fixtures/submission_smoke/prompt.txt)。 |
| `--output` | 输出目录，示例使用 `outputs/api-smoke/`。每次运行使用新的目录。 |

### 2.4 运行输出

| 输出 | 内容 |
| --- | --- |
| `solution.v` | 选中的 RTL。 |
| `trace.jsonl` | 运行事件日志。 |
| `solve-result.json` | 结果摘要、停止原因及归档位置。 |
| `runs/` | 各轮候选、模型调用及工具检查记录。 |

输出由 [agent/main.py](agent/main.py) 和 [agent/solver/runtime.py](agent/solver/runtime.py) 写入 `--output` 指定的目录。

运行结束后清除当前终端的密钥变量。

```powershell
Remove-Item Env:LLM_API_KEY
```

## 3. 开发与检查

| 工作 | 入口 |
| --- | --- |
| 编码助手开发规则 | [AGENTS.md](AGENTS.md) |
| RTL 开发流程 | [.agents/skills/rtl-development-workflow/SKILL.md](.agents/skills/rtl-development-workflow/SKILL.md) |
| Vivado 开发验证 | [scripts/vivado_verify.py](scripts/vivado_verify.py)，使用方法见 [examples/README.md](examples/README.md)。 |
| 软件回归 | `python -B -m unittest discover -s tests -t . -v` |
| 模块依赖检查 | `python -B scripts/check_boundaries.py` |
| Coding Agent Skill 同步检查 | `python -B .agents/skills/rtl-development-workflow/scripts/check_skill_sync.py` |
| 动态预算算法 | [docs/模型调用资源分配算法.md](docs/模型调用资源分配算法.md) |
| 成员开发记录 | [docs/report-materials/](docs/report-materials/) |

Fodex 的运行时 Skill 开关为 `AGENT_SKILLS=on/off`。涉及真实模型、Vivado 和特定操作系统的测试，按测试文件中的启用条件运行。
