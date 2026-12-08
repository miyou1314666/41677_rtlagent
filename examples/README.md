`examples/` 用于检查开发和离线部署前的 Vivado 环境，确认工具链能正常运行。

## 环境准备

| 项目 | 准备内容 |
| --- | --- |
| 工作目录 | 在仓库根目录打开终端，该目录包含 `agent/`、`scripts/` 和 `requirements.txt`。 |
| Python | 安装 Python 3.11 或以上版本。Windows 用 `python --version`，Linux 用 `python3 --version` 查看版本。 |
| Vivado | 安装 Vivado 2026.1，并勾选 Artix-7 器件支持。默认示例使用 `xc7a35tcpg236-1`。 |
| 授权 | 配置 Vivado 授权。使用许可证服务器时，确认本机能连接服务器。 |
| 离线准备 | 在离线运行前完成软件、Python 依赖和授权准备。 |

## 安装依赖并运行

示例直接检查已有硬件代码，无需模型权重、模型服务或 API Key。将下面的 Vivado 路径换成本机安装路径。

### Windows PowerShell

```powershell
python -m venv .venv
.venv/Scripts/python.exe -m pip install -r requirements.txt
.venv/Scripts/python.exe -B -m scripts.vivado_verify --demo --vivado-root "D:/AMD/Vivado/2026.1"
```

### Linux Bash

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -B -m scripts.vivado_verify --demo --vivado-root /opt/AMD/Vivado/2026.1
```

| 参数 | 说明 |
| --- | --- |
| `--demo` | 自动读取 `examples/counter/` 中的硬件代码、测试程序和约束。 |
| `--vivado-root` | 本机 Vivado 安装目录。 |
| `--part` | 可选，默认使用 `xc7a35tcpg236-1`。更换时填写已安装器件的完整名称。 |

依赖版本见 [requirements.txt](../requirements.txt)。已有虚拟环境和依赖时，直接执行对应的最后一条命令。

## 结果与日志

命令依次执行工具预检、编译、展开设计层次、仿真和综合，结束后在终端输出 JSON。

| 结果字段 | 含义 |
| --- | --- |
| `success=true` | 本次示例的所有检查通过。 |
| `result_file` | 结果文件路径。打开该文件可查看详细记录。 |
| `stages` | 各阶段状态和日志路径。失败时先看对应阶段的日志。 |

| 常见问题 | 处理方法 |
| --- | --- |
| 找不到工具 | 检查 `--vivado-root`。 |
| 授权失败 | 检查许可证配置和服务器连接。 |
| 找不到器件 | 补装器件支持，或用 `--part` 指定已安装器件。 |
| Python 导入失败 | 确认安装依赖和运行检查使用的是同一个虚拟环境。 |

## 运行完整 Fodex

| 场景 | 操作 |
| --- | --- |
| Windows 接 API 开发 | 按[外部 API 说明](../README.md#2-api-快速验证)配置模型接口，运行 Fodex 单题。 |
| Linux 离线部署 | 按[模型说明](../model/MODEL.md)和[服务说明](../serve/README.md)准备本地推理环境，再检查 Fodex 单题和服务接口。 |

## 示例内容

| 目录 | 内容 |
| --- | --- |
| [counter/](counter/) | 环境检查使用的计数器。`counter.v` 是硬件代码，`tb_counter.sv` 检查计数结果，`counter.xdc` 设置时钟和接口时序要求。 |
| [error-repair/](error-repair/) | 计数器修复后的代码，修复过程见[验证记录](../.agents/skills/vivado-verify/references/validation.md)。 |
| [mod10_pulse/](mod10_pulse/) | 模 10 计数与回卷脉冲示例，包含[题目要求](mod10_pulse/task.md)、硬件代码和测试程序。 |

## 项目使用位置

| 文件 | 使用方式 |
| --- | --- |
| [scripts/vivado_verify.py](../scripts/vivado_verify.py) | 执行脚本，通过 `agent/vivado_agent.py` 读取示例并运行检查。 |
| [.agents/skills/vivado-verify/SKILL.md](../.agents/skills/vivado-verify/SKILL.md) | Coding Agent Skill，指导编码助手调用脚本并检查结果。 |
| [tests/integration/test_windows_bridge_real.py](../tests/integration/test_windows_bridge_real.py) | Windows 工具链集成测试，使用 `counter/`。 |
| [tests/unit/test_skill_sync.py](../tests/unit/test_skill_sync.py) | Skill 同步测试，复制 `examples/` 构造测试项目。 |
