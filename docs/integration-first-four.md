# 前四项整合复审

日期：2026-10-17。基于本分支 `813b749` 和队友 `accf669`，在现有工作区整合。
原则：默认接收队友能力；只有具体冲突、已有等价能力或可复现误报才适配。
本记录是实现与软件验证清单，不是新的 14B 效果实验。

## 范围与接线

1. 已有 Skill：保留生成/修复知识增强；恢复序列 `1011` 完整示例和重试更新片段。
   共享时序规则仍在 `sequential_base`，具体示例随条件包加载。
2. 新专项包：`packed_bcd_increment`、`serial_transmitter`、`handshake_timeout` 保留
   队友正文与结构，追加适用条件。拆题特征、白名单、选包和修复复用沿用我们的接口。
3. 独立检查：BCD、Gray、算术右移统一在 `agent/tools/rtl.py`；补入位宽截断、
   原始数字别名和双模式移位，不再整体跳过这些形态。
4. 共享与新增状态检查：接收清零值/遗漏清零、同拍 next-shadow、优先级编码、
   next-state 提交、完成脉冲、握手超时进度/限值使用/busy 保持、串行发送进度、
   序列可达性、重试事件脉冲；补入扩宽后的饱和数值上界。多驱动、复位、重试次数
   与采样限值在原有规则中整合。FIFO、存储器等已有等价能力继续复用。

静态结果由 `agent/verification/rtl.py` 汇总；slang 未通过时不会执行语义入口。
饱和规则沿用既有 `review_text` 入口提前计算，其结果在 slang 未通过时清除。
仍通过原来的 observation、候选修复、验证和选择接口。模型客户端、求解循环、
基础提示词、slang 实现及官方基线不在本次修改范围。

## 适配及具体依据

| 内容 | 处置与依据 | 验证入口 |
| --- | --- | --- |
| 独立括号/关键词配对、模块级非法语句、未声明 shadow | 由现有 slang 覆盖；不再维护第二套语法门禁。未声明对象测试迁到真实前端 | `tests/integration/test_slang_tool.py` |
| 算术宽度 | 保留本分支完整表达式和模块作用域识别，增加队友 widened-limit 检查；`9'(acc+operand)` 等合法扩宽不能按子串拒绝 | `tests/unit/test_rtl_arithmetic.py` |
| BCD 二进制加一与 Gray 旧值 | 保留路径和最后赋值判断；否则后续 BCD 校正、互斥分支、Gray 使用内联新值都会误报。补入常见单语句与 else-if 分支 | `tests/unit/test_independent_rtl_semantics.py` |
| BCD 位宽与非法 carry 别名 | 接收队友识别，补充 carry 后续覆盖保护；保留计算结果溢出与原始输入非法的区分 | `tests/unit/test_rtl_bcd_generation.py` |
| 双模式右移 | 接收同宽复制别名、分组转换、错误 unsigned 转换检查；补充否定需求和零移位分支保护。原先“缺失算术模式也应放行”的测试更正为拒绝 | `tests/unit/test_rtl_shift_alias.py`、`test_independent_rtl_semantics.py` |
| 多驱动反馈 | 保留冲突检查，描述“一位状态所有者”，不强制一律删除组合进程；原测试的固定措辞断言同步到对象与冲突信息 | `tests/unit/test_stateful_merge.py`、`test_teammate_stateful_semantics.py` |
| 重试名称启发式 | 保留队友的次数、初始化、镜像和路径模式为 advisory；题意未指定计数含义时，`retry_count=0` 配合 `< R` 可以合法表示已消耗重试。明确总次数合同仍阻断少一次/多一次 | `tests/unit/test_stateful_merge.py`、`test_teammate_stateful_semantics.py` |
| 公共状态非阻塞镜像 | 没有延迟合同的样例保留 advisory；不能因读取旧值就拒绝合法流水级。明确首样本立即发布另由 same-edge 检查处理 | `tests/unit/test_rtl_stateful_hazards.py`、`test_teammate_stateful_semantics.py` |
| 限值采样 | 分别匹配肯定采样要求；别名/编码捕获不判“没有保存”，启动时验证原始输入不判“活动期间绕过” | `tests/unit/test_stateful_merge.py` |
| 透明锁存器 | 接收单过程边沿替代检查，反馈不擅自增加异步复位；多过程需先绑定存储对象。平台许可/桥接仍是原计划第六项 | `tests/unit/test_teammate_stateful_semantics.py` |
| 修复输入 | 保留我们要求当前完整 RTL 的接口；不接收缺失源码时自行重构的流程变化 | `skill/rtl-candidate-repair/SKILL.md` |
| Skill 示例 | 恢复代码，明确例题前提；不把 `1011`、固定端口和固定宽度变成通用规则 | `skill/rtl-candidate-generation/SKILL.md` |

## 验证记录

相关本地语义回归、真实 slang 和固定模型回复的运行时修复链用于验证软件接线。
真实 Vivado、付费模型与整合后的 14B 泛化效果未在本轮测试。
队友历史 Vivado 记录与本轮软件结果分开，不将历史分数作为整合后效果。

本轮失败与复测日志保存在系统临时目录 `Fodex-integration-20261017`。
最终定向检查执行 371 项：368 通过，3 项 POSIX 进程/信号合同在 Windows 跳过，
无失败或错误。命令完整保存在 `focused-verified.json`，逐项结果在
`focused-verified.txt`；覆盖全部 `test_rtl*`、本次整合测试、求解运行时、路由和
真实 slang 集成。Skill 开/关各自验证现有修复链，模型回复和下游验证结果为固定夹具。

`tests/fixtures/teammate_reference_semantics.json` 冻结队友 30 个开发题及参考源码，
全部通过当前静态规则回放；这不是官方题集，也不代表独立仿真得分。
`python -B -m scripts.check_boundaries` 检查 168 个模块，无边界/循环依赖错误；
`python -B -m scripts.check_docs_links` 检查 30 篇指南，无坏链。

最终 `python -B -m scripts.closeout run` 执行 1454 项，仍有 10 个失败结果、
1 个错误、27 个跳过，日志为 `verification-20261017T041929-b2abe587.log`。
失败结果含子测试，归属于以下 5 个测试方法；均在整合前 `HEAD` 的临时只读导出中复现：

- `test_output_format` 的三个方法：旧快照不含当前 `FormatExample`，以及旧长度
  1082 与当前 1473 不一致。
- `test_diagnostic_binding.test_current_candidate_issues_reach_repair_without_changing_primary_retrieval`：
  旧断言读取缺失的 `location` 字段。
- `test_runtime_skills.test_mod10_fixed_sample_uses_projected_skill_context`：修复输入
  当前为 9621 字符，超过 8000 门禁；整合前为 9643。断言未放宽。

整合前复现日志为 `head-existing-failures.txt`、`head-budget-failure.txt`。
首份临时导出未包含 examples，预算测试因此报缺文件；第二份补齐 examples 后
复现 9643 超限，不能把首份缺文件当成基线故障。
全量软件门禁及其开发故障审计仍未通过，待处理记录保留；不将这些结果归为本次新能力
的通过证据，也不为清除旧失败改动 14B 基础输出合同。

与 `HEAD` 对比确认 `agent/solver/runtime.py`、`agent/context/prompts.py`、slang 实现、
`baseline.py`、`run_baseline.sh` 未变；拆题模块只增加专项特征，加载模块只增加对应
注册与排序。队友检查函数中仅两项语法检查未复制，其等价职责由 slang 承担。
