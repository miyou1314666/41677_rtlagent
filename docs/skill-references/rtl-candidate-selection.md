# rtl-candidate-selection 参考与适配说明

## 在流程中的作用

[候选选择](../../skill/rtl-candidate-selection/SKILL.md)在验证通过或求解停止后，
根据已保存的候选和检查结果决定最终输出。它不再生成代码或重新验证，而是由宿主程序
执行已有选择策略，发布归档中的完整源码，并保存 SelectionRecord。

当前项目发布 `solution.v`；没有合格候选时写入空文件。发布完成后才进入经验提取。
提取是否得到新经验，不改变已经交付的结果。

## 参考资料与采用内容

以下资料于 2026-10-03 查阅。外部项目提供证据分类的参考；发布规则来自本项目现有
架构和阶段约定，并非从另一个项目复制了一套选择器。

| 资料 | 用到的部分 | 适配方式 |
| --- | --- | --- |
| [NVIDIA VerilogEval](https://github.com/NVlabs/verilog-eval) | spec-to-RTL 评测与编译、仿真结果的区别 | 比较候选时说明证据覆盖的范围；候选通过本地计划不自动表示通过官方完整评测 |
| [VerilogEval count_failures.py](https://github.com/NVlabs/verilog-eval/blob/main/count_failures.py) | 分别记录编译错误、超时、运行错误与无失配结果 | 保持 outcome 与停止原因分开，不把“没有重试”解释为候选合格 |
| [AMD ROSS RTL lint skill](https://github.com/Xilinx/ross-ai-assistant/blob/main/skills/vivado-rtl-lint/SKILL.md) | 报告内容和结论对应实际工具结果 | 选择只能使用真实阶段证据；lint、综合或零警告各自只代表自己的检查范围 |
| [Agent Skills 格式规范](https://agentskills.io/specification) | 清楚的职责描述、核心步骤与补充参考 | 主文件保留选择条件，原 SelectionRecord JSON 放入 handoff.md |
| [项目架构](../architecture.md)与[运行时经验策略](../runtime-experience-policy.md) | 候选拒绝、原子输出、验证范围和发布后提取 | 保留本项目的 allow_unverified 开关、源码身份和阶段先后关系 |

本次没有新增比赛得分公式、资源排名或“官方必过”的判断。正式评测结论仍需按实际
官方测试与评分文件确认。

## 本次完善

- 将候选身份、合格条件、证据比较和发布整理为四个步骤。
- 保留候选独立证据：父版本通过的阶段不能直接算到新修复版本上。
- 明确 retryable 只决定是否可继续修复，failed 候选仍被拒绝。
- 明确 DUT 编译/综合计划完成与功能已验证的区别，分别填入已验证和未验证范围。
- 比较覆盖范围时需要对应具体需求；测试数量、仿真时长、代码外观不会自动成为质量证据。
- 跨候选比较实际阶段、测试身份及运行配置；每个候选不同的 plan_id 本身不代表计划内容不可比。
- [原有 SelectionRecord JSON](../../skill/rtl-candidate-selection/references/handoff.md)字段与状态保留，并说明空结果和未验证候选的填法。

## 当前代码与交接的对应

| 项目 | 当前实现 | 文档中的较完整规则仍需核对之处 |
| --- | --- | --- |
| 正常选择 | [runtime.py](../../agent/solver/runtime.py)遇到首个完整配置计划通过的候选即停止 | 当前没有同时积累多个通过候选再按覆盖、独立预期来源、警告等排序 |
| 未验证输出 | 仅当 allow_unverified 为真，选择静态通过且没有 failed 验证结果的候选 | 当前按候选顺序选择，没有完整的证据强弱排序 |
| 归档检查 | [artifacts.py](../../agent/run/artifacts.py)检查源码快照、观察哈希和候选身份；最终归档检查 Vivado 来源 | 源码一致只确认是同一版本，功能范围仍来自观察记录 |
| 选择记录 | 保存选择状态、候选身份、范围、停止原因和快照、skill、memory ID | requirement_coverage 当前为空；ranking_basis 只有简短的计划通过或回退说明 |
| 输出文件 | [workspace.py](../../agent/run/workspace.py)对单个文件先写临时文件，再替换目标；runtime 写出 solution.v 后写选择记录 | 输出和选择记录是分开的写入，没有跨文件事务；publication_failed 仍需明确异常映射与恢复行为 |
| 空结果归档 | 保存 final/selection-record.json，selected_attempt_id 为空；没有被选中候选的 final/selection.json | publication.archive_record_ref 与真实记录位置的含义需要在接入时统一，保留现有字段名称 |
| 经验提取 | 选择记录写入后进入提取 | 任何写入中断都应保留失败事实，不能把文档的完成条件当作当前已实现的事务保证 |

本轮只修改 skill 和说明。代码当前的优先顺序、发布开关与异常行为保持原样。

## 后续评估

重点检查四类已有流程：计划通过、允许未验证输出、全部候选失败、没有生成候选。
核对实际发布源码与选中哈希是否一致，检查记录中的功能范围是否准确，再观察不同
预算下的空结果比例和最终正确率。文档完整性检查与真实解题效果分别报告。
