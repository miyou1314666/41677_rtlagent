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
2. **官方机器自动化核验 SHA-256**：
   * `baseline.py` 内置自校验函数 `self_sha256()`，运行产物 `trace.jsonl` 首行会固定记录该脚本自身的 SHA-256 哈希值。
   * 官方评测机器将严格比对该哈希（官方固定值：`537783e39db22079c33c19af475dbdb760a29ff1656a48c481d434131f84fb51`）。
   * **若哈希不符或改动基线，根据评分细则规则 2.4：增益项 40 分直接判 0 分！**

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
| **`baseline.py`** | 官方基线核心运行器 | **严禁修改**，SHA-256 必须为 `537783e3...` |
| **`run_baseline.sh`** | 单题基线入口脚本 | **不得修改**，作为评测外壳透传参数 |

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
  * 官方脚本不发送鉴权头或供应商专用 thinking 字段；需要远端 Key 的开发端点不能
    直接作为 baseline 端点，且不得为适配该端点修改基线。
* **官方锁定超参数**：
  * `TEMPERATURE = 0.0`
  * `TOP_P = 1.0`
  * `MAX_TOKENS = 8192`（适配现代深度思考推理模型的长思考链）
  * `TIMEOUT_S = 300`
  * 严格单次直接生成，不自动重试，不使用任何工具，不挂载任何 MCP Server。
