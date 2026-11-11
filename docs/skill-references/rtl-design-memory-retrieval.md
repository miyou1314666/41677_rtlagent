# 设计经验检索

对应 skill：[`rtl-design-memory-retrieval`](../../skill/rtl-design-memory-retrieval/SKILL.md)。[返回流程总览](workflow.md)。

## 做什么

根据本题要求选少量适用的设计经验，帮助生成第一版代码。没有匹配经验时，继续按题目生成。

## 前后怎么接

ProblemDefinition + 本题经验快照 → DesignGuidance（设计建议）→ 初版生成。

- 选择 `promoted` 状态的 `design_pattern`，先检查条件，再决定是否使用。
- 当前只核对固定特征、经验前提、需求文字绑定和字面排除条件；其他语义留给原题和模型。
- 每条建议对应本题的需求编号，保留具体设计决定和适用条件。
- 合并重复建议，控制条数和上下文长度。

## 当前实现与接入待办

代码入口：[runtime.py](../../agent/solver/runtime.py)、[stages.py](../../agent/solver/stages.py)、
[guidance.py](../../agent/context/guidance.py)。以下状态依据 2026-10-05 的代码核对。

- `design_guidance()` 同时要求前提满足且经验 features 与当前题目特征有交集；空前提不再让无关经验进入提示词。
- 候选按匹配特征数、对应需求数和稳定 ID 排序；设计决定、前提、适用条件和排除条件均相同的条目合并 memory IDs，再应用默认两条和 4000 字符精简视图上限。
- 特征提取与需求绑定共用文字模式及否定上下文，每项必要前提都需当前需求支持，
  空需求绑定不会返回指导。整次提示词已有保守
  输入 token 预算，并会按排名移除指导尾项。模型专用 tokenizer、时间预算和更复杂的
  跨句语义、冲突推理仍需补齐。
- 完整 `DesignGuidance` 保留快照、查询、选择依据和拒绝统计用于归档；模型只收到需求 ID、设计决策、不变量、前提、禁用条件和局限。
- `skipped` 作为有意省略可继续进入首次生成；损坏或不可用的知识快照仍在初始化边界阻塞。
- 设计经验目录当前含两条已审核晋升经验：向量按位/标量逻辑运算语义和显式向量拼接。
  2026-10-04 的发布后相似题运行从快照 `sha256:5c379319584a76f0` 命中两条经验，
  并通过 Vivado 编译、展开、模型来源自测和综合；这证明路由和检索接线，不单独证明模型收益。

2026-10-09 已把主 Skill 收窄为当前 matcher：前提/特征必须由固定词法规则绑定到
当前需求，avoid_when 只做特征或字面过滤，排序只用匹配特征数、需求数和稳定 ID。
宽度、参数、复位、器件、时钟及任意自然语言语义不再写成宿主已强制检查的条件。

## 2026-10-05：落实适用范围与需求证据

原组合拼接经验的 applicability 已限定组合输出，但 preconditions 只有 vector_packing。
现在通过受审维护补上 combinational 条件，原经验的设计决定、证据和晋升记录保持
原值，维护过程另保留父子快照与条件回归记录。时序、混合、分类不明的拼接任务
继续按原题生成，不注入这条经验；暂不推断混合模块中某个输出的局部适用性。

需求绑定改为从当前需求全文定位肯定匹配，再映射回原需求编号；全题特征提取与
绑定使用相同规则，避免“禁止拼接”也成为支持证据。处理普通独立行及明显折行
（如 do not use / bitwise or / logical OR），并保留原有排序、合并和上下文预算。
这是有限文字识别，不能代替完整语义解析；自然语言 avoid_when 的字面过滤只作补充。

新增条件回归覆盖有效匹配、否定、折行、时序、混合、未知分类和无需求支持的标签。
运行时集成检查确认：组合题的指导实际进入模型上下文，时序题不注入，两者均只调用
一次假模型。没有新增解题阶段、真实模型调用或自测配置变更。

### 软件验证

在 `PYTHONUTF8=1`、未启用真实模型和 Vivado 的条件下运行：

```sh
python -X utf8 -B -m unittest tests.unit.test_design_guidance_conditions tests.unit.test_runtime.RuntimeTests tests.unit.test_runtime_skills tests.unit.test_experience_catalog tests.unit.test_routing
```

117 项通过，覆盖实际模型上下文、有效经验保留、错误匹配拒绝和目录维护回滚。
文档链接检查（28 篇）、模块边界检查（97 个模块）及编码 Skill 同步检查通过。

完整 `scripts.closeout run` 执行 369 项测试，记录 9 个失败、6 个错误、17 项跳过，
因此整套检查与故障审计未通过。失败涉及已有的 Windows 进程/HTTP 连接、脚本路径、
换行和本地默认 Skill 开关差异；本轮定向检查均通过，其他失败保留待处理。
本次未运行真实题集，软件验证结果不能作为解题得分提升的结论。

## 参考资料

下表保留前期整理采用的资料和方法，便于队友回看。

| 资料 | 采用的内容 |
| --- | --- |
| [rtl-skills DesignPatterns](https://github.com/phamcuong21478/rtl-skills/blob/main/skills/shared/DesignPatterns.md) | 按具体问题识别模式，记录决定、不变量和适用条件 |
| [AMD ROSS RTL lint skill](https://github.com/Xilinx/ross-ai-assistant/blob/main/skills/vivado-rtl-lint/SKILL.md) | 证据应对应实际工具观察，保持工具用途明确 |
| [rtl-agent-team SystemVerilog skill](https://github.com/babyworm/rtl-agent-team/blob/main/skills/systemverilog/SKILL.md) | 按主题组织技术信息，保留接口与类型语义 |
