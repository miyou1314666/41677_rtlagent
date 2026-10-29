# 模型与推理配置

当前版本增加共享 HIP 算子 profile `dense-q4-unroll2`，模型与 MTP 选择仍保持本文件
和 manifest 的现有值。优化仅改变符合条件的 Q4 内核执行路径，不改权重或量化算法。
原始实现、固定二进制、许可证、安装命令和历史收益条件见
[算子交付说明](../serve/operators/README.md)。最终模型确定后仍需同步本文件及 manifest。

2026-10-17 通过只读 SSH 核对现有 Radeon Cloud 实例；本次没有重启或修改实例服务。
表格保留当日实例快照；下方记录当前仓库配置。最终封存前仍须完成
Fodex 全链路与题集峰值验收。

| 项 | 2026-10-17实例快照 |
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
| 输出上限 | 当时声明 `16384`；官方基线固定使用 `16384` |
| 思考 | `chat_template_kwargs.enable_thinking=false`；`reasoning_effort=null` |
| 其他推理配置 | 单卡、flash attention on、f16 KV、batch/ubatch 2048、16 线程、MTP 关闭 |
| 微调及辅助模型 | 当前方案未额外微调，无辅助模型 |

当前仓库配置（2026-10-21，以`manifest.json`和Agent启动解析为准）：

| 项 | 当前配置 |
| --- | --- |
| 上下文与并发 | 每槽32768、单槽，总`--ctx-size 32768`；MTP关闭 |
| 共用思考设置 | `enable_thinking=true`、`reasoning_effort=medium`；服务默认`--reasoning-budget 16384` |
| Agent流式输出 | `generation.stream=true`，正式入口默认发送流式请求并读取SSE |
| Agent思考额度 | 每轮动态计算，最多16384 token；低于配置下限（默认1024）时跳过调用并选择已有候选，通过`reasoning_budget_tokens`发送；关闭思考时不发送额度字段 |
| Agent总生成上限 | 剩余上下文容量，包含思考和正文；动态模式不使用旧20480上限 |
| 正文预留 | 首轮8192 token；修复轮为当前代码token × 1.25＋512，向上取整，仅用于分配思考额度 |
| 速度估计 | 初始50 token/秒，后续按本题实际生成用量和调用耗时更新 |
| 时间 | 整题900秒、最多3轮；检查估计71秒只参与预算计算，实际模型调用与普通Vivado检查使用剩余工作时间，留5秒提交 |
| 官方基线 | 原样保留，固定`max_tokens=16384`、请求超时840秒 |

Agent与官方基线读取同一套思考开关和强度声明；Agent逐次分配思考额度，
不改变共用服务的默认值。`medium`是思考强度请求，不是token硬上限。
自测台功能已移除，Skill默认开启。上述声明不表示正在运行的云端服务已自动更新。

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
