# Skill 与路由初稿（Draft，待审核）

本文保留当时的设计与整合记录；当前领域拆分和加载策略见[运行时 Skill 按需加载](runtime-skill-loading.md)。

更新：2026-10-04

**请队友重点审核：Skill 内容是否适合解题、每一步是否调用正确、前后传递的数据是否一致。**

本分支补充了 Skill 初稿，并接入 Agent 的现有流程。相关离线测试已通过，
接下来需要队友审查、细化，并用真实模型测试解题效果。

## 1. 改了什么

- **补充 Skill 内容**：完善 12 项比赛 Skill，增加 19 篇配套参考文件和中文来源说明。
- **整理经验目录**：移除独立的 `rtl-knowledge`，设计经验和错误经验分别放到对应检索 Skill 下。
  错误库目前为空；设计库已有两条经过审核、独立行为验证和解题外发布的经验。
  8 条旧错误经验已删除，不会绕过新格式重新进入 Agent。
- **接入显式调用**：由 Python 决定当前阶段、加载对应 Skill、执行该阶段，再根据结果决定下一步。
  路由表在 `agent/solver/routing.py`，执行代码在 `agent/solver/runtime.py`。
- **修正流程问题**：提前结束后不再继续检查；验证成功也按路由走；结束状态不再被当成 Skill 加载。
  同时修正部分停止原因、失败分类、总时间计算，以及后续异常导致已保存答案丢失的问题。
- **核对执行方式**：解题开始前检查路由表的 `execution` 字段。生成和修复必须为 `model`，
  经验晋升为 `external`，其余现有阶段为 `host`；配置不符会报错，避免日志和实际调用不一致。
- **强化错误经验匹配**：共享错误条目必须声明阶段、工具、版本、语言和 RTL 构造条件；
  检索先做硬过滤，再按精确诊断代码、稳定短语、条件具体度和稳定 ID 排序，不依赖目录顺序。

## 2. 一道题怎么走

当前默认 `AGENT_SKILLS=on`，使用下面的完整流程。按需设置 `off` 后：保留 Skill 文件，
跳过 Skill 加载、经验检索和提取，生成/修复提示词不附加 Skill 指导；设回 `on` 即可恢复。
两种模式共用静态检查、Vivado、修复预算和发布条件；配置见 [README](../README.md)。

```text
初始化 → 拆题 → 查设计经验 → 生成代码 → 静态检查 → Vivado 检查

静态或 Vivado 检查发现可修复错误 → 查错误经验 → 修复 → 回到静态检查

通过或达到停止条件 → 选择并保存答案 → 提取本题经验 → 结束
```

默认最多调用模型写代码三次，通常是生成一次、修复两次；提前通过就结束。
开启模型自生成测试台时，还会另外调用一次模型。
只有代码错误且轮数、时间还有余量，才进入修复。查不到经验也能继续生成或修复。
没有符合输出条件的代码时，保存空答案。

### Skill 怎么用上

- **生成代码**：把 `rtl-candidate-generation` 的 `Model Instructions` 常驻段放进模型提示词，
  再按肯定的题目特征从 `Conditional Model Instructions` 选择相关性最高的至多两个专项包。
- **修复代码**：把 `rtl-candidate-repair` 的 `Model Instructions`、上一版代码和精简
  observation 放进模型提示词，并复用本题已匹配的条件 RTL 包、追加匹配的
  ErrorGuidance；完整 observation 留在归档，已有诊断时不重复附加 feedback。
- **其他阶段**：由现有 Python 函数执行，并记录对应 Skill 的加载情况。
  修改这些 Skill 的文字后，还需要检查 Python 实现是否同步。

生成、修复以及 Skill 开/关始终使用同一基础 system policy；开启 Skill 只追加上述
阶段规则、条件规则包和检索结果，不替换基础策略。

每次写代码只加入当前阶段的一个 Skill。`references/` 文件不会自动全部加入提示词。
经验提取只保存本题的待审核记录；已审核条目可由解题外
`scripts.experience_catalog publish-reviewed` 发布到共享库，但审核和评价本身不会自动执行。
仓库中分别登记且预先审查的受限 design/error seeds 可在 `scripts.closeout run` 全量测试
和开发现场审计均通过后，以一次跨目录事务幂等同步；这不会读取或晋升本次运行产生的
经验候选。

## 3. 队友从哪里看

| 位置 | 作用与审核重点 |
| --- | --- |
| [skill/](../skill/) | Skill 正文及配套资料：内容是否适合本项目，输入输出是否清楚 |
| [routing.py](../agent/solver/routing.py) | 实际路由表：每个阶段用哪个 Skill、根据哪个结果转到哪里 |
| [runtime.py](../agent/solver/runtime.py) | 实际执行：是否按路由走，轮数和时间限制是否正确，输出是否保存 |
| [stages.py](../agent/solver/stages.py) | 拆题、经验检索、失败分类和经验提取的实现 |
| [runtime_skills.py](../agent/context/runtime_skills.py) | 加载 `skill/<名称>/SKILL.md`，检查名称是否允许使用 |
| [guidance.py](../agent/context/guidance.py) | 把完整检索记录投影为有总字符预算的精简模型视图 |
| [observation.py](../agent/context/observation.py) | 把完整失败 observation 投影为模型修复所需的因果字段 |
| [prompts.py](../agent/context/prompts.py) | 组装模型实际收到的内容，检查是否遗漏或重复 |
| [test_routing.py](../tests/unit/test_routing.py) | 路由测试：正常执行、提前结束、不支持的跳转，以及状态和输出是否一致 |
| [skill-references/](skill-references/) | 中文参考来源和适配说明，供队友查阅 |

`docs/` 保存说明和记录。比赛程序从 `agent/` 和 `skill/` 读取代码及 Skill。

路由表每行使用同一组字段：`skill` 是 Skill 名称，`execution` 是执行方式，
`result_field` 是结果字段，`transitions` 是结果对应的下一步，`fallback` 是默认收尾去向。
例如静态检查读 `status`，Vivado 检查读 `outcome`。
调整跳转时需要同时确认 `runtime.py` 支持该路径，并运行对应测试。

## 4. 验证到什么程度

最新相关回归共 **119 项，全部通过**。架构边界、Skill 同步、归档契约、
文档链接和 diff 检查通过。

已检查正常生成、失败后修复、三轮上限、提前结束、工具不可用、模型失败，
以及阶段顺序与最终状态、停止原因、Skill 记录和输出文件是否一致。
这次使用模拟模型和工具，验证的是程序流程。完整题集正确率还没有评测。

复查命令：

```sh
python -m unittest tests.unit.test_runtime_skills tests.unit.test_experience_catalog tests.unit.test_agent_tools tests.unit.test_runtime.RuntimeTests tests.unit.test_routing tests.unit.test_check_boundaries tests.unit.test_skill_sync tests.contract.test_artifacts
```

## 5. 接下来还要做什么

1. **继续审核 Skill 和接口**：2026-10-09 已按当前代码收窄初始化、拆题、候选交接、
   静态检查、Vivado、选择、提取和晋升边界，并统一为 `basis.guidance_ids`；后续结构变更
   仍需同时更新 Skill、handoff 与实现说明。
2. **跑真实题集**：统计正确率、耗时和修复收益。前期单题结果不足以判断整体效果。
3. **处理测试台误判**：模型写错测试台、把正确 RTL 判错的问题尚未解决。
4. **补充经验能力**：单条经验发布及仓库审查 seed 的跨类型批量同步已经实现；继续完善
   普通运行内 candidate 的人工审查、因果判断、正式条目字段转换、语义重复/冲突处置和
   保留题评价，不把 seed 同步误当成自动审核。
5. **核对时钟约束**：候选检查目前使用 5 ns；底层完整验证支持 XDC，Agent 自测接口还未接通约束传递。

另有前期全量测试失败和一条待处理故障记录，见下方历史记录；本次相关回归通过不代表它们已经解决。

<details>
<summary>前期测试记录（供追溯）</summary>

前期真实试跑使用 Qwen3.8-27B，关闭模型自生成测试台；当时项目默认配置为 `auto`。当前默认已改为 `generate`，显式环境变量仍可覆盖。

| 项目 | 当时结果 |
| --- | --- |
| 第 27 题全加器 | 一次生成；独立题集仿真 0/214 次不匹配，综合通过。评测 XDC 修正后用同一份代码重验通过 |
| 第 41 题 DFF | 首版编译失败，已触发第二轮修复请求；中途停止，没有最终结果 |
| 第 142 题 | 约 157 秒后连接失败或超时，未生成代码；流程结束，没有进入修复 |
| 前期全量回归 | 222 项：8 个断言失败、8 个错误、17 项跳过；涉及的 14 个失败测试方法在修改前也能复现，故障审计仍有 1 条待处理记录 |

以下证据位于本机临时目录，未随仓库提交：

```text
C:\Users\miyou\AppData\Local\Temp\
  fodex-state-fix-135b2b1c74804e38a7f63aca569d8533\  # 全量测试及修改前对照
  fodex-api-20261003-s8xtearr\Prob027_fadd\         # 27 题；重验在 evaluation-retry
  fodex-route142-20261003-m5_bpp58\                 # 142 题和门禁测试
  fodex-routing-table-check-_xkb8nub\regression.log # 前期路由回归
  fodex-route-fix-7844pyaa\regression.log           # 前期路由修复回归
```

</details>
