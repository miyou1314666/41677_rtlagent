# 官方 Baseline 说明

官方依据：[评分规则](https://gitee.com/Vickyiii/rtlagent2026/blob/master/SCORING.md)、[接口契约](https://gitee.com/Vickyiii/rtlagent2026/blob/master/docs/API_CONTRACT.md)。

根据全国大学生嵌入式芯片与系统设计竞赛 FPGA 赛道（AMD RTL Track）规则，方案中的基线用于计算 **增益项（占 40 分）** 的分母：

$$\text{增益} = \frac{\text{方案题集得分}}{\text{基线题集得分}}$$

---

## ⚠️ 核心声明：官方文件严禁任何改动（不可修改）

> [!IMPORTANT]
> **本模块代码由赛事官方统一定义并提供，参赛队伍必须原封不动带上，严禁修改基线生成逻辑！服务可按官方接口调用基线入口，但不得加入额外提示、工具、技能或重试。**

1. **为什么必须原样使用？**
   * 基线是增益项的**分母**。官方为防止参赛方恶意做弱基线以虚高增益，固定了基线 Prompt、采样参数与抽取规则。
2. **版本与 SHA-256 核对**：
   * `baseline.py` 内置自校验函数 `self_sha256()`，运行产物 `trace.jsonl` 首行会固定记录该脚本自身的 SHA-256 哈希值。
   * 当前文件原样来自官方仓库 `f7a8bd4` 的 `example/baseline.py`，本次核对的 SHA-256 为 `17aaa609d4dbd36a94d1390e39f769394448f8588f3ccdd2bd37db9e34ed05e2`。它是当前版本的核对值，官方再次更新时须重新同步，不能永久锁定旧哈希。
   * 评分细则 2.4 要求基线保持官方原样；不满足时增益项 40 分不得分。

---

## 💻 运行环境与跨平台说明

* **目标与评测环境**：
  * 决赛须满足官方离线部署要求；开发自测可以使用模型 API，不能将开发环境等同于正式验收。
  * `run_baseline.sh` 为标准 POSIX Bash 脚本，支持在 **Linux / WSL2 / Docker** 中直接执行。
* **Windows 环境使用说明**：
  * 原生 Windows CMD / PowerShell 无法直接执行 `.sh` 脚本。
  * Windows 用户请统一在 **WSL2** 环境或 Linux 容器中调用该脚本，以执行 Bash 入口；使用 WSL 本身不证明与最终评测环境一致。

---

## 📋 核心文件列表

| 文件 | 角色与属性 | 约束 |
| :--- | :--- | :--- |
| **`baseline.py`** | 官方基线核心运行器 | **严禁自行修改**，当前版本 SHA-256 为 `17aaa609...` |
| **`run_baseline.sh`** | 单题基线入口脚本 | **不得修改**，作为评测外壳透传参数 |
| **`manifest.json`** | 模型、上下文与思考设置声明 | 按实际配置填写；基线读取其中允许的思考字段 |

---

## 🚀 接口契约与用法

```bash
./run_baseline.sh <task_dir> <out_dir>
```

* **输入 `<task_dir>`**：题目目录，包含 `prompt.txt`（英文题面与端口要求）及可选的 `interface.txt`。
* **输出 `<out_dir>`**：产物输出目录，将生成：
  * `<out_dir>/solution.v`：模型生成的单模块 RTL 代码（若未求解或出错则生成空文件，遵循 Never Fail Loudly 契约）。
  * `<out_dir>/trace.jsonl`：记录基线元数据、SHA-256、模型名称、Token 消耗与生成状态。

---

## ⚙️ 环境变量与超参数口径

* **环境变量**：
  * `LLM_BASE_URL`：OpenAI 兼容推理服务地址（默认 `http://127.0.0.1:8000/v1`）。
  * `MODEL_NAME`：模型名称（可选；未指定时会自动通过 `/models` 探测本地模型）。
  * `TRACK`：赛道类型（默认 `rtl`）。
  * 官方脚本不发送鉴权头；需要远端 Key 的开发端点不能直接作为 baseline 端点，且不得为适配该端点修改基线。
* **官方锁定超参数**：
  * `TEMPERATURE = 0.0`
  * `TOP_P = 1.0`
  * `MAX_TOKENS = 16384`
  * `TIMEOUT_S = 840`
  * 严格单次直接生成，不自动重试，不使用任何工具，不挂载任何 MCP Server。

## 思考设置与启动

基线读取同目录 `manifest.json` 的 `generation`，仅接受
`chat_template_kwargs`（值为布尔、数字或字符串）和字符串 `reasoning_effort`。
声明的思考字段加入模型请求，并记入 `baseline_meta`；其他配置不能改变基线固定的
采样值、输出上限或请求超时。

当前 manifest 使用 `Qwen3.8-27B-Q4_K_M` 和 llama.cpp ROCm，试验默认开启思考，
声明 `reasoning_effort=medium`；此前云端核查记录关闭思考，不代表本次试验配置。
本地启动配置的 `--reasoning-budget 8196` 对共用服务上的基线与 Agent 同时生效；
它需要以后用新参数启动服务，尚未部署到本轮云端测试。完整参数见[生成预算](generation-budget.md)。
Agent 启动层读取同一份 manifest 的默认模型和思考字段，环境变量可显式覆盖 Agent；
客户端支持注入的标量 `chat_template_kwargs` 和 `reasoning_effort`，但不自行读取文件。
正式 `run.sh` 与 HTTP 启动时强制校验 Agent 的思考覆盖与 manifest 一致。基线仍保持官方原样，
固定采样值、输出上限和 840 秒请求超时不随 Agent 配置改变；它仍按官方逻辑读取
`LLM_BASE_URL`、`MODEL_NAME`，非默认端口须共享同一个 `LLM_BASE_URL`。
完整启动命令见[项目 README](../README.md)和[服务说明](../serve/README.md)。

推理服务通过 `serve/start.sh` 提前启动；`run_baseline.sh` 不启动服务，也不设置
授权或工作目录。正式评测单题墙钟上限是 900 秒，基线请求超时 840 秒不代替外层
进程监管。Agent 与 HTTP 的默认时限已统一为 900 秒，自测默认关闭；HTTP 已支持
异步投题、任务查询及 nonce 幂等。真实云端远程投题验收仍待完成。
