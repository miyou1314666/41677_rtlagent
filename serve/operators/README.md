# Q4 定尺寸 HIP 内核

本目录交付 2026-10-28 `substantive-v1` 研究中选定的实现：Q4_K、定尺寸、
展开 2 次。Agent 和官方 baseline 共用同一个推理服务、权重和优化库。
不增加模型调用，不改变量化权重，不按请求模式切换后端。

`manifest.json` 的 `serving.llama_cpp.operator_profile` 默认是
`dense-q4-unroll2`。运行目录通过 `FODEX_OPERATOR_RUNTIME` 指定，默认是本目录
的 `runtime/`。它由构建生成，不作为源码或 Docker 构建上下文提交。

## 离线构建与启动

默认装配原研究验收过的精确 HIP 二进制，SHA-256 为
`64a23479cf8ba7a1dd330f75acf16be3351c766be10fa4d3773d8dd1a3b58267`。
工件随仓库提供；配套 GGML 源码、补丁及许可证也一并保留。
Dockerfile 执行同一装配命令，整个安装过程无需网络或 GPU。源码部署执行一次：

```sh
export PATH=/opt/python/bin:$PATH
python3 -B -m serve.operators.build
unset LLAMA_SERVER
./serve/start.sh
./serve/run_api.sh start
```

装配在隔离目录中替换 HIP 库，沿用平台 f114f91 的服务器和其他库，不覆盖平台目录。
启动使用展开 2 次，关闭新增多 token FFN 融合、历史权重复用试验和 GPU embedding 覆盖。
Agent 与 baseline 共用服务。`start.sh` 确认实际服务加载了选定的库和开关。

需要源码重编译时，显式运行 `python3 -B -m serve.operators.rebuild --output <新目录>`。
该入口使用随仓库提供的固定源码和补丁，需要平台 ROCm SDK、CMake、Ninja、patch；
重编译工件的模型输出和性能需单独验收。默认部署使用上面的已验收工件。
`FODEX_OPERATOR_PROFILE=stock` 用于显式对照，不接受每题 `mode` 切换。

## 内核边界

兼容的 K/N：5120/17408、17408/5120、5120/10240、5120/6144、5120/12288。
仅对 RDNA3_0（本轮目标 gfx1100）、Q4_K、连续布局、F32 输入/输出、内部批次 1～4
分派新内核。其余形状、类型、布局走原分派。复用原 `vec_dot_q4_K_q8_1` 与 warp
归约，保留原量化和激活量化算法。编译目标为 W7900/gfx1100，其他 GPU 须另行构建验证。

源码归档标记为 llama.cpp f114f91 / GGML 0.23.0，其 SHA-256 及补丁前后校验值
见 [profile.json](profile.json)。归档中只解出 GGML 子树；补丁和新增 `.cuh` 均为
研究记录的原文件。未采用旧的 Q4/Q6 权重复用候选，也未重新选择较慢的融合方案。

## 历史收益及验证范围

原研究在原版 Qwen3.8-27B Q4_K_M、W7900、MTP=3、单槽、上下文 32768、medium、
思考额度 16384 下，对三道公开样例按 stock/优化/优化/stock 顺序完成 12 次请求。
加权解码速度 59.996 → 62.259 tokens/s（+3.773%），三题平均合计耗时
89.222 → 86.106 秒（-3.492%），峰值显存均约 21.646 GB。
同题思考及正文额外 9/9 次与首组 SHA-256 一致。

数值程序对五种修改方案分别验证五组尺寸、批次 1/2/3/4、普通矩阵乘和门控图，
共 5,120,000 个输出，0 失败、逐字节一致。真实模型 profiler 记录了 6,549 次
定尺寸内核调度、15 种实例；跟踪时间不用于速度结论。

仓库保留[历史汇总](evidence/historical-summary.json)、
[实际模型内核命中记录](evidence/historical-kernel-dispatch.json)和
[研究结论](evidence/research-findings.md)。完整原始请求与数值产物来自团队归档的
`OPS_20261028/substantive-v1/`。该证据对应优化库 SHA-256
`64a23479cf8ba7a1dd330f75acf16be3351c766be10fa4d3773d8dd1a3b58267`。
本次仅增加算子配置，manifest 的模型、思考与 MTP 档位保持原值，最终模型仍待确定。
上面的提速来自 MTP=3 的历史对照，不代表其他 MTP 档位、完整 Agent 或正式题集成绩。

## 检查已安装和实际加载的库

`python3 -B -m serve.llamacpp --check` 显示选定的 operator profile 和启动命令，
不启动模型。安装完成后，以下检查验证运行目录中的库 SHA-256；模型启动后第二条
进一步核对进程实际映射的库、端口和展开开关：

```sh
python3 -B -c 'import os; from agent.config import load_manifest; from serve.operators.runtime import select; print(select(load_manifest(), os.environ, validate=True)[1])'
python3 -B -c 'import os; from agent.config import load_manifest; from serve.operators.runtime import verify_running; print(verify_running(load_manifest(), os.environ))'
```

已有 runtime 时无需再次安装；重复运行 `serve/start.sh` 验证后复用同一服务。
若要重新装配，使用 `--output <新目录>`，并在启动前设置同一 `FODEX_OPERATOR_RUNTIME`。
替换已加载的库需要重新启动推理服务，磁盘上的新文件不会改变已运行进程。

有空闲 GPU 资源时，可以在云端复跑独立数值检查：

```sh
python3 -B -m serve.operators.verify --out /var/tmp/fodex-operator-verification
```

此命令从随包源码取头文件、编译研究中使用的 C++ probe，分别加载原版和优化 HIP 库，
检查五组 K/N、内部批次 1/2/3/4、普通及门控图，共 40 项、1,024,000 个输出逐字节一致。
它需要 C++ 编译器及少量 GPU 显存，不加载模型，不给出推理提速或官方得分。
