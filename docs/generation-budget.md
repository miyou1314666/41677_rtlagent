# 900 秒生成与验证预算

以下为旧固定预算及部署测速记录。当前动态预算实现见[模型调用资源分配算法](模型调用资源分配算法.md)。

本地默认试验采用开启思考、`reasoning_effort=medium`，服务端思考预算 **16384 tokens**，
首个候选阶段使用剩余工作时间，扣除验证和提交预留；完整回复提前返回就立即检查。
原有 540 秒仅作为历史耗时对照，不再触发取消。本版不增加流式进度检测或中途延时接口。
服务端思考预算仅作用于配置该参数的本地服务，API 请求不因此获得独立思考上限。
自测台功能已移除，最多三个候选，后续修复是否执行由剩余时间和真实诊断决定。

## 测速依据

2026-10-17 只读核查云端报告
`/var/tmp/rtl-range-eval/reports/set01-thinking-mtp30-20261017-mtp-off.json`
及对应的 `api-records`。这是已完成的 30 题 baseline 组：同一 Qwen3.8-27B Q4_K_M，
单并发、每槽 32768、MTP 关闭、思考开启、没有设置 reasoning effort。

| 观测 | 结果 |
| --- | --- |
| 纯解码速率，最小 / 中位 / 最大 | 28.663 / 29.993 / 30.699 tokens/s |
| 含输入处理的输出速率，最小 / 中位 / 最大 | 28.580 / 29.894 / 30.612 tokens/s |
| 模型调用耗时，中位 / 最大 | 546.485 / 565.690 秒 |
| 输出计数达到 16384 且以 `length` 结束 | 23 / 30 |
| 正常以 `stop` 结束 | 7 / 30 |
| 后端报告独立 reasoning token 用量 | 0 / 30，不能据此推算思考 token 数 |

调度采用更保守的 **28 tokens/s**，不是 MTP 的加速速率。上述测量没有验证新的
medium、8196 思考预算或 Agent 的解题效果；它只为时间和 token 分配提供起点。
本次没有提交模型请求、重启服务或改变正在执行的云端测试。

## 配置与分配

[manifest.json](../manifest.json) 是启动默认值来源。`agent/config.py` 解析配置，
`agent/solver/runtime.py` 分配每次调用额度，模型传输层执行单次期限，工具执行器执行
验证期限。各入口共用这条路径，不增加求解入口。

| 设置 | 默认值 | 显式环境覆盖 |
| --- | --- | --- |
| 整题硬截止 | 900 秒 | `AGENT_DEADLINE_S` |
| 取消与发布预留 | 5 秒 | `AGENT_RESERVE_S` |
| 首个候选阶段额外上限 | 0（不另设上限） | `AGENT_INITIAL_TIMEOUT_S` |
| 模型调用后验证预留 | 90 秒 | `AGENT_VERIFICATION_RESERVE_S` |
| 一次完整验证上限 | 90 秒 | `AGENT_VERIFICATION_TIMEOUT_S` |
| 修复后的最低验证预留 | 90 秒 | `AGENT_REPAIR_VERIFICATION_RESERVE_S` |
| 模型输出配置上限 | 20480 tokens | `AGENT_MAX_TOKENS` |
| 预算换算速率 | 28 tokens/s | `AGENT_DECODE_TOKENS_PER_S` |
| 每次调用输入处理余量 | 30 秒 | `AGENT_PREFILL_ALLOWANCE_S` |

实际输出额度取以下三者的最小值，且不小于零：

```text
配置输出上限
floor((实际请求时限 - 输入处理余量) × 预算换算速率)
每槽模型上下文 - 本次输入的保守 token 估计
```

输入预算默认使用 manifest 声明的本地 tokenizer：先将最终 system/user 消息套用模型
chat template，再计数并增加 128 tokens 余量。反馈裁剪、输出预留和最终请求额度
共用这一计数；字符保护上限仍独立执行。未声明 tokenizer 的旧配置保留字节兜底；
当前项目默认配置已声明 tokenizer，文件或依赖缺失时报错，不静默退回粗估。
归档明确记录所用方法。`AGENT_MODEL_CONTEXT_TOKENS`
可显式覆盖声明的每槽上下文限制，部署时必须与实际后端一致。

### 本地 tokenizer 配置

`requirements.txt` 包含计数依赖，`agent/models/tokenizers/qwen38/` 包含 tokenizer
及模板文件，均随项目交付。`manifest.context.tokenizer` 声明相对项目根目录的路径和
支持的模型名，默认覆盖当前 Qwen API 与声明的 GGUF 模型名，不依赖 dataset 传参。
目录与模板必须对应服务端版本，名称绑定本身不是一致性证明。运行时仅本地加载，
不下载模型或 tokenizer，不加载权重或执行远程代码。Docker 的既有 `COPY agent/`
和依赖安装步骤包含这些文件，无需测试脚本或额外启动入口。

`bootstrap` 将计数器注入求解器，沿用模型客户端生效的思考开启、强度及模板参数。
每次调用记录 tokenizer 文件和模板哈希、原始计数、128 tokens 余量与预算输入值。
可复用前缀的字节估计仍单独标记为旧方法，只供审计，不参与整次请求预算。
API 使用量继续单独保留；服务模板不同可能产生差异，部署前须与实际服务核对。

2026-10-19 离线回放 `039-loop1-overtime-off` / `040-loop1-overtime-on` 的 20 次调用，
Qwen/Qwen3.8-27B 官方 tokenizer 加 `enable_thinking=true`、`reasoning_effort=medium`
得到的输入 token 数与 API 使用量全部一致。Prob007 修复输入分别为 7900、8564，
旧字节估计为 29573、30162；加余量后按原时限重算输出额度为 8947、9201，
原请求为 3195、2606。这是历史请求的离线预算验证，不代表修复后得分已验证，
也不证明另一个 GGUF 服务使用完全相同模板。

本次不改变 `max_tokens`、思考 token 或服务上下文的计费/约束语义；不同后端对
思考和正文的口径须分别核对，不能用正文 token 数代替全部生成量。

默认 900 秒扣除 5 秒提交预留和 90 秒验证预留，首轮调用最多约 805 秒，
实际还要扣除初始化、上下文构建和继承截止点已经消耗的时间。输出额度按实际时限计算，
仍不超过 20480 tokens 和剩余上下文容量。较大的额度可能增加思考耗时，收益需要实测。
显式设置 `AGENT_INITIAL_TIMEOUT_S=540` 可恢复原有首轮硬上限。

首轮若用满额度，可能没有时间修复；提前完成则立即检查，余量继续用于修复。
各阶段共用整题预算。完整验证最多 90 秒；修复从剩余工作时间中扣除通用
验证预留、修复预留和上一轮实测验证耗时的最大值。默认没有额外的 45/90 秒修复模型
上限；可选 `AGENT_REPAIR_COMPILE_TIMEOUT_S`、`AGENT_REPAIR_OTHER_TIMEOUT_S`
仍保留，默认均为 0，表示只受剩余预算约束。修复可能提前结束，也可能没有足够时间
生成完整回复；不能保证难题完成三轮。

无父候选的格式重试共用同一个首轮截止点，不重置整题预算。发布预留不借给模型或
验证。预算耗尽、`length` 或超时回复继续沿用既有不完整候选处置，不把半段代码当成有效候选。
每次代码生成的实际 max_tokens 与期限写入调用归档，预算配置写入 SolveState。

较短的请求会按实际时限与 manifest 整题时限的比例缩小 manifest 中的阶段秒数默认值；
显式环境覆盖保留原值并接受校验。HTTP 排队和启动耗时仍计入同一个继承截止点。
服务启动不把默认阶段额度写成环境覆盖，避免短请求误用 900 秒配额。

`scripts.batch_eval` 复用启动配置解析，冻结模型、实际采样/流式参数、声明的服务器
设置及各阶段预算，避免报告仍记作旧的 360 秒、8192 tokens 或自测开启。
`scripts.batch_eval` 与 `scripts.run_bridge_benchmark` 的外层等待默认是整题时限
加 30 秒，当前为 930 秒；额外时间只供子进程启动和回收，Agent 内部硬截止仍为 900 秒。
显式指定的测试超时继续优先。历史 Qwen3-14B 消融脚本保留自己的显式实验参数。

## 思考预算如何生效

开发对照实验可在冻结的 Agent manifest 的 `generation.thinking_budget` 指定请求级
思考 token 上限，由现有客户端读取，显式 `LLM_THINKING_BUDGET` 覆盖优先。
Qwen API 预算实验统一省略 `reasoning_effort`，避免两项同时发送被拒绝。
此字段不修改默认 manifest，不由 dataset 覆盖；正式运行校验拒绝仅 Agent 生效的
请求级思考预算。它与下述本地服务端共用预算是两个不同的配置入口。

`serving.llama_cpp.reasoning_budget_tokens=16384` 由本地启动器转换为
`--reasoning-budget 16384`，用于结束思考并继续最终答案，区别于请求超时。
该参数见 [llama.cpp 服务文档](https://github.com/ggml-org/llama.cpp/blob/master/tools/server/README.md)。
已只读确认实例已安装的共享库包含该参数和相关处理代码；尚未通过新配置的真实模型请求
验证强制结束思考的行为和效果。后端不兼容或模板不识别的情况必须在实际验收中确认。

预算放在共用服务器上，对原样官方 baseline 和 Agent 同时生效；两个入口仍从
`generation` 发送相同的思考开启和强度设置。正式运行不启用 Agent 独有的思考预算覆盖。
官方 `baseline.py` / `run_baseline.sh` 不改动，baseline 的请求上限仍固定 16384。

**本次仅修改本地默认值。** 云端正在进行其他试验，当前服务可能启用 MTP；本指南的
速率取自明确标注 MTP 关闭的已完成组。新参数需要以后通过受控启动生效；
`start.sh` 复用已有健康服务时不会替换其参数。
