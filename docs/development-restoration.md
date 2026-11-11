# 本地开发内容恢复记录

恢复日期：2026-11-11。

本目录以最后参赛提交 `e46c97f3819482db246cb18e689672dcf14d1fb3`
为固定基准。参赛版已有文件保持原样；恢复过程只增加缺失文件。
参赛版代码、配置、运行时 Skill、README、AGENTS.md 和 .gitignore 均未覆盖。

## 恢复来源与范围

开发内容来自集中清理提交 `7d97289` 的父版本
`997b6fde97c62ea2afcde025e6b31080cc5b1a1f`。
按该清理提交的删除清单恢复 92 个缺失文件：

| 位置 | 文件数 |
| --- | ---: |
| `.agents/` | 17 |
| `adapter/` | 8 |
| `docs/` | 38 |
| `examples/` | 12 |
| `experience-review/` | 12 |
| 开发配套测试与夹具 | 4 |
| `REPORT copy.md` 历史草稿 | 1 |

旧根目录开发规则另存为
[历史开发规则](development-rules-before-submission.md)，作为参考记录，
不替代根目录参赛版 AGENTS.md。历史资料或规则与参赛版事实及用户指令不一致时，
以参赛版和用户指令为准；恢复资料不构成修改参赛代码或配置的授权。

## 核对与边界

- 参赛版原有 398 个项目文件均通过 SHA-256 一致性核对。
- 恢复的 92 个文件逐字节对应恢复来源提交。
- 来源版本与参赛版的 `agent/` Git 树无差异。
- 11 项 coding-agent Skill 的注册表、哈希和本地链接检查通过。
- 恢复的 13 个 Python 文件通过 AST 语法解析；未执行模型、Vivado 或功能回归。
- 根目录原有 AGENTS.md、README.md、.gitignore 和运行配置均保持参赛版内容。

清单和原文件哈希见
[恢复清单](development-restoration-manifest.json)。以上检查证明恢复来源和文件内容，
不等同于 Windows/WSL 桥接、实际工具执行或新接口已完成运行验证。

## 历史资料与后续入库

原参赛版文档检查器报告 4 个缺失的仓库外 results/datasets 链接；在源目录运行
得到相同结果，恢复没有改变这些链接。恢复文档另有 14 个缺失链接，涉及历史实验日志、
未归档的 WSL evidence，以及旧文档中的 `agent/tools/rtl_semantics.py` 路径。
这些历史引用未作为当前实现事实或已验证能力使用，未据此修改参赛文件。

原参赛版 .gitignore 会忽略 `.agents/`、`adapter/` 和 `experience-review/`。
这些文件已在本地恢复。今后准备新仓库时需显式纳入所需文件；本次未暂存、提交或推送，
未创建远端仓库，也未更改复制自原仓库的 Git 远端配置。
