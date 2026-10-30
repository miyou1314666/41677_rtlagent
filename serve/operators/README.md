# Q4 定尺寸 HIP 内核

配置：`dense-q4-unroll2`，循环展开 2 次，MTP draft=3，单推理槽。
运行环境：W7900/gfx1100、llama.cpp f114f91、GGML 0.23.0。
Agent 与官方 baseline 共用该后端。

## 安装

在仓库根目录执行：

```sh
export PATH=/opt/python/bin:$PATH
python3 -B -m serve.operators.build
unset LLAMA_SERVER
./serve/start.sh
```

Dockerfile 已包含安装步骤。运行目录默认为 `serve/operators/runtime/`，
可通过 `FODEX_OPERATOR_RUNTIME` 指定。已有运行目录时直接启动服务。

固定 HIP 库 SHA-256：
`64a23479cf8ba7a1dd330f75acf16be3351c766be10fa4d3773d8dd1a3b58267`。
源码、补丁、工件和许可证位于本目录，版本及校验值见 [profile.json](profile.json)。

## 实现范围

K/N 为 5120/17408、17408/5120、5120/10240、5120/6144、5120/12288；
适用于 Q4_K、连续布局、F32 输入输出和内部批次 1–4，其余情况使用原分派。
沿用原点积与 warp 归约，新增多 token FFN 融合关闭。

## 检查与复现

```sh
python3 -B -m serve.llamacpp --check
python3 -B -m serve.operators.verify --out /var/tmp/fodex-operator-verification
```

数值检查需要 C++ 编译器和 GPU，覆盖 40 组图、1,024,000 个输出。
`start.sh` 核对运行进程实际加载的库与展开开关。
源码重编译入口为 `python3 -B -m serve.operators.rebuild --output <新目录>`，
需要平台 ROCm SDK、CMake、Ninja 和 patch。

## 实测记录

三道公开样例、MTP=3、同权重同请求的四组交替测试中，
加权解码速度从 59.996 提升至 62.259 tokens/s（+3.773%），
三题平均请求耗时从 89.222 降至 86.106 秒（-3.492%）。
完整条件与数据见[实验汇总](evidence/historical-summary.json)、
[内核调用记录](evidence/historical-kernel-dispatch.json)和[研究记录](evidence/research-findings.md)。
