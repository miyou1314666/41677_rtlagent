# Fodex

AMD 选题一本地智能体赛道的 RTL Agent。模型生成或修复 Verilog/SystemVerilog，Agent 调用 Vivado 检查候选，依据反馈继续修复，并提交选定代码。

## 当前进度

更新日期：2026-10-14。当前以 Qwen3-14B 为主要优化和验证对象。

| 内容 | 已完成 | 下一步 |
| --- | --- | --- |
| 解题闭环 | 单题入口、题目解析、候选生成、静态检查、Vivado 验证、反馈修复和答案发布已接通 | 按 14B 失败记录验证修复效果 |
| 接口检查 | 支持受限 ANSI/非 ANSI 声明；明确接口差异进入修复，解析不支持时可进入编译/展开诊断 | 检查历史拒绝与合法语法对照 |
| 工具错误归属 | 根据失败阶段、进程状态和源码诊断，区分候选错误、环境问题、取消和原因未确定 | 结合真实修复过程检查误判 |
| 时间与候选输出 | 总截止、验证预留、候选保留、选择和原子输出已实现；软件回归覆盖超时与取消 | 在 Linux 离线环境联合验收 |
| 模型客户端 | 支持 OpenAI 兼容端点、流式/非流式、思考开关和可配置采样；已修正流式字节计量 | 评估长思考控制；调整未配置采样时的处理 |
| 修复反馈 | 补充诊断保留各自位置，上限 2000 字符；上轮修改摘要优先保留当前报错附近的完整差异块，上限 1200 字符；历史修复请求重放通过 | 验证多轮修复的实际效果，补完 010/151 实测 |
| Runtime Skill | 按阶段加载；生成/修复投影模型执行段，检索已晋升经验；开关与自测独立 | Agent 核心改进验证后再优化 Skill |
| 服务与部署 | HTTP 服务、任务隔离、原生工具后端和开发用 Windows 桥接已实现 | 本地模型、Linux 原生 Vivado、离线镜像与完整评测 |

main整合后的UTF-8软件回归共1220项：1192项通过，27项按平台或外部依赖条件跳过，1项Windows超时清理测试遇到临时日志占用错误。该单项复跑通过，但进程清理警告仍待核对。诊断、Skill和状态型RTL专项测试132项通过。历史开发记录：已检查原三组 14B Agent 的 468 个运行记录，重放 100 份已归档修复请求、34 次格式恢复和 200 次上下文预算回退。014/155 两次真实修复均通过编译、展开和综合，独立功能判题均为 L1（0.2）；最新一轮约 254 秒完成并正常输出，功能仍未通过。010/151 的真实回复未完整接收。

## 待完成任务

1. 完成 010/151 历史候选的真实修复验证，并实测多轮修复摘要的效果。
2. 分析 014/155 残余功能错误，区分模型实现错误与 Agent 反馈缺口。
3. 完成长思考参数与首轮思考预算对照；采样设置随模型和后端配置。
4. 统一 dataset 中的测试入口、配置和归档流程；修正严格对照合同仍记录固定采样值的问题。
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
| `MODEL_NAME` / `LLM_MODEL` | 实际模型标识 |
| `LLM_BASE_URL` | 本地或开发 API 的 OpenAI 兼容端点 |
| `LLM_API_KEY` | API 鉴权，安全输入后传给进程 |
| `LLM_STREAM` | `on` / `off` |
| `LLM_ENABLE_THINKING` | `on` / `off`；未设置时省略思考开关 |
| `LLM_THINKING_FORMAT` | `top_level` / `chat_template_kwargs`，按后端接口选择 |
| `LLM_TEMPERATURE`、`LLM_TOP_P`、`LLM_TOP_K`、`LLM_MIN_P` | 本轮采样参数 |
| `FODEX_VIVADO_ROOT` | 本机 Vivado 安装目录 |
| `FODEX_REQUIRED_VIVADO_VERSION`、`FODEX_TARGET_PART` | 工具版本与目标器件；当前使用 `2026.1`、`xczu3eg-sbva484-1-e` |
| `AGENT_SKILLS` | `on` / `off`，默认 `on` |
| `AGENT_SELFTEST` | 本轮 Agent 核心验证设为 `off` |
| `AGENT_DEADLINE_S`、`AGENT_MAX_ROUNDS` | 整题预算与候选轮次，默认 360 秒、3 轮 |

端点、模型、思考和采样由每次运行配置选择。当前 Qwen3-14B 思考测试使用 `temperature=0.6`、`top_p=0.95`、`top_k=20`、`min_p=0`。客户端未显式配置温度和 top_p 时仍有 `0/1` 兜底，调整任务列在上表。

在配置好的终端执行：

```sh
python -B -m agent.main --input /path/to/task --output /path/to/output --experience-review-root /path/to/experience-review
```

Linux 也可使用 `./run.sh <task_dir> <out_dir>`。模型调用、候选、逐轮检查和最终选择保存在运行输出中；结构见[运行产物](docs/运行产物结构.md)。

当前测试台关闭，Agent 的 Vivado 检查包含编译、展开和综合；功能等级由解题结束后的独立判题器给出。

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

## 统一启动配置

CLI 与 HTTP 的默认模型、端点、思考设置和预算来自根目录 `manifest.json`，显式环境覆盖优先。
当前整题默认 900 秒、输出上限 16384 tokens；自测默认 off，Skills 默认 on。
官方 Agent 与基线使用同一 manifest 的思考设置。

生成预算按无 MTP 实测保守取 28 tokens/s，首轮最多 540 秒，输出天花板 20480，实际调用受时间和上下文约束。
验证预留和单次上限各 90 秒，参数及限制见 [生成预算](docs/generation-budget.md)。
