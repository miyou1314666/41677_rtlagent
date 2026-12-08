# 模型与推理配置

本版使用原版 Qwen3.8-27B 的 GGUF Q4_K_M 权重，无微调及辅助模型。

| 项目 | 配置 |
| --- | --- |
| 服务模型名 | `Qwen3.8-27B-Q4_K_M` |
| 权重仓库 | [https://modelscope.cn/models/bartowski/Qwen3.8-27B-GGUF](https://modelscope.cn/models/bartowski/Qwen3.8-27B-GGUF) |
| 固定 revision | `7120fc91645ec34a0a308f43bf270f78774545e0` |
| 文件 | `Qwen3.8-27B-Q4_K_M.gguf` |
| 量化 | `GGUF Q4_K_M` |
| 文件大小 | `17442399968` 字节 |
| SHA-256 | `880a52af8317974f7b4b064a6bc29ff49e188b91aa218e08eea3078b6b1cc673` |
| 本地路径 | `/workspace/models/qwen3.8-27b-q4_k_m/Qwen3.8-27B-Q4_K_M.gguf` |

[按固定版本下载权重](https://modelscope.cn/models/bartowski/Qwen3.8-27B-GGUF/resolve/7120fc91645ec34a0a308f43bf270f78774545e0/Qwen3.8-27B-Q4_K_M.gguf)，放到表中路径，并按 SHA-256 校验。

| 推理项目 | 配置 |
| --- | --- |
| 后端 | llama.cpp ROCm f114f91 / GGML 0.23.0，W7900/gfx1100 |
| 算子 | `dense-q4-unroll2`，循环展开 2 次，新增 FFN 融合关闭 |
| HIP 库 SHA-256 | `64a23479cf8ba7a1dd330f75acf16be3351c766be10fa4d3773d8dd1a3b58267` |
| 服务地址 | `http://127.0.0.1:8000/v1` |
| 上下文与槽位 | 每槽 32768 token，单槽 |
| MTP | draft=3 |
| KV / Flash Attention | f16 / on |
| batch / ubatch / CPU 线程 | 2048 / 2048 / 16 |
| 共用思考设置 | `enable_thinking=true`，`reasoning_effort=medium` |
| 服务思考上限 | 16384 token |
| Agent | 单题 900 秒、最多 3 轮，生成与思考额度动态分配 |
| 官方 baseline | 单次生成、输出上限 16384 token、请求超时 840 秒 |
| 本轮公开样例显存采样峰值 | 21.674508288 GB |

Agent 与官方 baseline 共用同一模型服务、权重、上下文和思考设置。
本地 tokenizer 位于 `agent/models/tokenizers/qwen38/`。
安装启动见[服务说明](../serve/README.md)，算子安装见[算子说明](../serve/operators/README.md)。
