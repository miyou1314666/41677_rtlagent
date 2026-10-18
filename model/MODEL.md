# 模型与推理配置

2026-10-17 通过只读 SSH 核对现有 Radeon Cloud 实例；本次没有重启或修改实例服务。
表格记录此前已运行配置；下方注明本地新试验的思考设置。最终封存前仍须完成
Fodex 全链路与题集峰值验收。

| 项 | 实际配置 |
| --- | --- |
| 服务模型名 | `Qwen3.8-27B-Q4_K_M` |
| 上游模型 | `Qwen/Qwen3.8-27B` |
| GGUF 仓库 | [bartowski/Qwen3.8-27B-GGUF](https://modelscope.cn/models/bartowski/Qwen3.8-27B-GGUF) |
| 权重 revision | `7120fc91645ec34a0a308f43bf270f78774545e0` |
| 权重文件 | `Qwen3.8-27B-Q4_K_M.gguf` |
| 量化 | GGUF `Q4_K_M` |
| 文件大小 | `17442399968` 字节 |
| SHA-256 | `880a52af8317974f7b4b064a6bc29ff49e188b91aa218e08eea3078b6b1cc673` |
| 当前实例路径 | `/workspace/models/qwen3.8-27b-q4_k_m/Qwen3.8-27B-Q4_K_M.gguf` |
| 推理后端 | llama.cpp ROCm `0.4.0-dev f114f91` |
| 服务地址 | `http://127.0.0.1:8000/v1` |
| 上下文 | 每槽 `32768`，两槽，总 `--ctx-size 65536` |
| 输出上限 | 声明 `16384`；基线按官方固定值执行，Agent 默认读取此声明，可显式覆盖 |
| 思考 | `chat_template_kwargs.enable_thinking=false`；`reasoning_effort=null` |
| 其他推理配置 | 单卡、flash attention on、f16 KV、batch/ubatch 2048、16 线程、MTP 关闭 |
| 微调及辅助模型 | 当前方案未额外微调，无辅助模型 |

本地新试验默认：manifest 已改为 `enable_thinking=true`、`reasoning_effort=medium`，
Agent 与原样官方基线发送同一套设置，自测台仍关闭。本次未修改云端服务；
上表的关闭思考配置及显存快照属于先前核查记录。
`medium` 是思考强度请求，不是 token 硬上限，具体效果取决于后端及模板是否正确支持。
本地启动配置另声明共用 `--reasoning-budget 8196`、单并发和每槽 32768；
Agent 输出天花板为 20480，首轮上限 540 秒、保守速率 28 tokens/s，实际输出额度约 14280。
这些参数未部署到正在测试的实例。最新无 MTP 30 题测量与预算边界见[生成预算](../docs/generation-budget.md)。

带 revision 的[权重下载地址](https://modelscope.cn/models/bartowski/Qwen3.8-27B-GGUF/resolve/7120fc91645ec34a0a308f43bf270f78774545e0/Qwen3.8-27B-Q4_K_M.gguf)。
文件大小与哈希来自已下载模型的校验记录，本次只读核查没有重新扫描 17 GB 权重。
启动脚本检查存在性和大小；复制到新环境后须重新执行 SHA-256 校验。

当前实例使用的镜像由用户提供：
`10.5.10.12:1808/radeon-cloud-global/fpgachina-rtlhls@sha256:a7cf627e11708e8a6dcd9de689ff934f7b450b79369ebc7bb0217e8b54d81e56`。
镜像地址的可访问性及基于它的容器重建尚未在本分支验证。

显存核查时分配卡快照为 `22479245312` 字节，约 `22.48 GB`（十进制），
已记录在 [manifest.json](../manifest.json)。这是瞬时快照，不能替代完整题集峰值；
现有部署记录的先前测量值为 `22.40681984 GB`。启动监管器沿用 30 GB 停止阈值和
50 ms 采样，用户态保护不能保证捕获所有瞬时分配。

启动方法见[服务说明](../serve/README.md)。方案和基线须使用同一权重、量化、上下文及
思考设置。Agent 启动层和基线均读取 manifest 的思考声明；开发时显式环境覆盖只改变
Agent，对比基线前须与声明一致。Agent 自测台默认关闭、预算默认 900 秒。
容器配方已写入根目录 Dockerfile，使用上述固定镜像 digest，权重通过外部只读挂载提供。
实际镜像构建、HTTP 异步接口和本分支在目标平台的完整运行仍待验收，见[容器指南](../docs/container.md)。
