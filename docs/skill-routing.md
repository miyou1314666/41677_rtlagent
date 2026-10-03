# Skill 内容完善与接入说明

更新：2026-10-03。本分支主要完善已有的比赛 Skill 内容及参考资料，并补齐程序接入。本文供队友交接，实际路由表在 [agent/solver/routing.py](../agent/solver/routing.py)，比赛程序不读取本文。

**请队友重点看下面的主要改动、涉及文件、验证结果和待办。** 先核对实际行为，再继续细化各阶段实现。

## 这次做了什么

- 完善已有的 12 项比赛 Skill，补充 19 篇参考文件和对应中文说明，明确每一步的输入、输出和交接条件。
- 移除独立的 `rtl-knowledge`，原错误经验迁入错误检索目录，另建设计经验目录。当前设计库为空，8 条旧错误记录尚未完成新格式晋升，运行时暂时没有可用的已晋升经验。
- 沿用原有 Agent 架构，由 Python 判断下一步，进入阶段时加载对应 Skill。
- 将阶段、Skill 名称、执行方式、结果字段和下一阶段集中到 `agent/solver/routing.py`，`runtime.py` 实际读取这张表。保留现有执行函数、候选字段、模型接口及归档格式。
- 当前默认每题最多调用模型写代码三次：生成一次，之后最多修复两次；提前通过就结束。开启自生成测试台时，测试台另有一次模型调用。
- 每次模型调用只放当前阶段的一个 Skill：生成用 `rtl-candidate-generation`，修复用 `rtl-candidate-repair`。其余阶段由 Python 执行；`references/` 不会自动放进提示词。
- 修复时带上上一版完整代码和报错。静态检查或 Vivado 检查发现可修复的代码错误，才进入修复；API、工具环境和超时问题另行处理。查不到匹配经验也能继续。
- 修正四处问题：已保存答案被后续异常清空、普通变量名被误认成超时或许可证故障、修复调用失败后丢失上一轮验证结果、启动耗时未计入总预算。

## 流程怎么走

```text
初始化 → 拆题 → 查设计经验 → 生成代码 → 静态检查 → Vivado 检查
静态或 Vivado 检查发现可修复错误 → 查错误经验 → 修复 → 回到静态检查
通过或达到停止条件 → 选择并保存输出 → 提取本题经验
```

静态检查失败也可以进入修复。没有符合输出条件的候选时，保存空答案；提取不到经验时返回空结果。

## 队友从哪里看

| 文件 | 重点检查 |
| --- | --- |
| [routing.py](../agent/solver/routing.py) | `ROUTES` 是实际路由表；`next_stage()` 按结果选择下一步，`can_repair()` 统一检查修复条件 |
| [runtime.py](../agent/solver/runtime.py) | 读取路由表，执行现有函数和模型调用，管理预算、候选证据与最终输出 |
| [runtime_skills.py](../agent/context/runtime_skills.py) | 校验允许加载的 Skill 名称，读取 `skill/<名称>/SKILL.md` |
| [prompts.py](../agent/context/prompts.py) | 将当前生成或修复 Skill、原题、上一版代码和报错交给模型 |
| [stages.py](../agent/solver/stages.py) | 拆题、经验检索、失败分类和经验提取的具体实现 |
| [main.py](../agent/main.py) | 总时限、取消处理、异常后保留已保存答案 |
| [candidate.py](../agent/tools/vivado/candidate.py) | 许可证错误识别，避免把变量名当成工具故障 |

## 路由表怎么读

每一项都使用同一个 `StageRoute` 结构：

| 字段 | 含义 |
| --- | --- |
| 表的键 | 阶段名称；题内阶段沿用 `SolveState.phase` 的名称，如 `initialized`、`static_check` |
| `skill` | 对应目录和 `SKILL.md` 中的准确名称 |
| `execution` | `model` 把正文交给模型；`host` 由现有 Python 实现；`external` 是题外整理 |
| `result_field` | 从交接对象读取哪个字段：静态结果是 `status`，Vivado 结果是 `outcome` |
| `transitions` | 交接结果对应的下一阶段，如 `passed → vivado_verification` |
| `fallback` | 未满足继续条件时的收尾阶段 |

进入错误检索还必须满足候选代码错误、诊断可用于修复、轮数和时间有余量。规则保留在 `can_repair()`，路由选择与修复入口使用同一个判断。

生成和修复读取正式 `candidate-attempt.json` 的 `generated/repaired` 状态，再进入静态检查；运行摘要中的候选记录没有这个状态字段。经验晋升只登记为题外阶段，尚未实现其执行入口。

`runtime.py` 继续负责执行和异常收尾，路由表没有另建一套执行器。只有生成与修复正文交给模型；修改其他 Skill 的 Markdown 不会自动改变 Python 函数。

目录职责：`skill/` 保存比赛 Skill 和经验；`agent/` 保存执行代码；`docs/skill-references/` 保存中文参考来源、采用内容和适配说明。本页是开发交接说明，已从参考资料目录移出。

## 已经验证到哪里

| 检查 | 结果 |
| --- | --- |
| 本次路由表接入回归 | 107 项中 104 项通过，3 项 Linux/WSL 专用测试跳过；包含实际读取路由表、字段对应、修复门禁和无 docs 运行测试 |
| 前期路由及状态处理的定向测试 | 99 项通过，3 项 Linux/WSL 专用测试跳过 |
| 补充检查修复分支和三轮上限 | 6 项离线测试全部通过，约 0.94 秒 |
| 真实 API：第 27 题全加器 | 一次生成后完成主流程；独立题集仿真 0/214 次不匹配，综合通过。临时评测 XDC 写法曾出错，修正后用同一份代码重验通过 |
| 真实 API：第 41 题 DFF | 首版因重复声明编译失败，已进入错误检索并发出第二轮修复请求；运行中途停止，尚无修复结果 |
| 真实 API：第 142 题 | 约 157 秒后连接失败或超时，未生成代码；正确结束，没有误入修复 |
| 全量回归 | 222 项中有 8 个断言失败、8 个错误、17 项跳过；涉及的 14 个失败测试方法在修改前也能复现，故障审计仍有 1 条待处理记录 |

真实试跑使用 Qwen3.8-27B，关闭了模型自生成测试台；项目默认配置仍是 `auto`。
当前有主流程和修复门禁的证据，完整题集正确率尚未评测。
上面的真实 API 记录来自前期试跑。本次补路由表只使用模拟模型和工具，没有新增 API 或 Vivado 调用。

## 后续继续细化

- **经验晋升**：有 Skill，尚缺独立执行入口；不在单题中自动入库。
- **测试台误判**：模型生成的测试台可能判错正确代码，这次没有解决。
- **内容能力**：拆题和经验匹配目前主要靠文字规则，后续可继续完善。
- **接口细节**：继续核对 Skill 约定与实际归档字段，例如 `basis.design_guidance_ids` 与 `basis.guidance_ids` 的对应。
- **时钟配置**：Agent 候选检查使用 5 ns；底层完整验证支持 XDC，Agent 自测接口尚未接入约束传递。

<details>
<summary>本机验证记录位置</summary>

以下目录位于本机临时目录，未随仓库提交：

```text
C:\Users\miyou\AppData\Local\Temp\
  fodex-state-fix-135b2b1c74804e38a7f63aca569d8533\  # 全量日志、故障记录、修改前对照
  fodex-api-20261003-s8xtearr\Prob027_fadd\         # 主流程与题集评测；修正后结果在 evaluation-retry
  fodex-route142-20261003-m5_bpp58\                 # 142 的调用记录、6 项门禁测试日志
  fodex-routing-table-check-_xkb8nub\regression.log # 本次路由表回归：104 通过，3 跳过
```

</details>
