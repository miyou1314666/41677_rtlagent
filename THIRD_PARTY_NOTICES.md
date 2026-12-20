# 第三方说明

本文件区分仓库中包含的第三方材料与运行时使用的外部依赖。项目根目录的 LICENSE 仅适用于团队原创部分。

## 仓库内的第三方材料

| 材料 | 来源 | 许可证 |
| --- | --- | --- |
| 官方 baseline 及赛事参考实现中沿用的材料 | [AMD RTL track 参考仓库](https://gitee.com/Vickyiii/rtlagent2026) | MIT，见 [AMD 许可原文](THIRD_PARTY_LICENSE_AMD.txt) |
| `serve/operators/vendor/ggml-f114f91.tar.gz` 中的 ggml 来源材料 | [llama.cpp](https://github.com/ggml-org/llama.cpp)，固定版本见归档文件名 | MIT，见 [vendor/LICENSE](serve/operators/vendor/LICENSE) |
| `agent/models/tokenizers/qwen38/` 中的分词器材料 | Qwen 模型配套分词器 | Apache-2.0，见 [分词器许可原文](agent/models/tokenizers/qwen38/LICENSE) |

第三方材料及其修改部分继续遵循对应的上游许可，原有版权和许可声明予以保留。

## 外部模型与工具

- Qwen GGUF 模型权重在仓库外单独下载，来源、固定版本和校验信息见 [模型说明](model/MODEL.md)；使用权重时遵循对应来源的许可。
- [llama.cpp](https://github.com/ggml-org/llama.cpp) 提供模型推理后端。
- [Slang](https://github.com/MikePopoloski/slang) 提供 SystemVerilog 静态分析能力。
- AMD ROCm 与 Vivado 按各自的软件许可和安装条件使用。
- Python 依赖清单见 [requirements.txt](requirements.txt)，各依赖遵循自身许可。

本文件为第三方来源索引，具体授权以对应组件的许可原文为准。
