# 自测台功能移除记录

2026-10-17 按用户要求，当前集成版本移除自测台生成、配置式组装及 Agent 自测仿真。
这次移除包括求解器接入、专用工具/验证模块、配置 schema、专用测试和依赖。

当前流程为：候选生成 → slang/接口检查 → DUT 编译、展开、综合 → 按诊断修复和选择。
不再为自测台调用模型，也不将 DUT 编译/综合通过表述为功能验证通过。
`manifest.json` 不再包含 `agent.selftest`。旧环境值 `AGENT_SELFTEST=off` 仅兼容并丢弃；
显式开启旧模式会报错。

开发者显式提供 RTL 和测试台的 Vivado 完整流程仍保留，用于独立开发验证；
它不会自动接入比赛解题循环。通用归档继续支持读取历史测试台证据。

含自测台的完整本地源码和 Git 历史已保存在工作区父目录：
`local-versions/with-selftest-20261017T182540Z/`，其中 `workspace.tar.gz` 含修改前源码、
配置、文档、测试和未跟踪文件，`history.bundle` 保存 Git 历史，`metadata.json` 提供校验值。
此备份仅在本地保存，不纳入容器或推送内容。

配置和运行方式见 [README](../README.md)，架构见 [架构说明](architecture.md)。
