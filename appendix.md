# Fodex 设计报告附录

[返回报告正文](REPORT.md)

## 附录 A 关键算法与代码

<a id="ref-app-key_code"></a>

本附录给出阶段路由、预算控制与 Skill 加载的实现片段，行号对应源文件。

### A.1 阶段路由与修复闭环

**（1）阶段与 Skill 的对应关系**：代码 [A.1](#ref-lst-stage_routes)定义各阶段的 Skill、执行主体和跳转关系。静态检查通过后进入 Vivado 检查，失败后进入错误经验检索与修复，修复后的候选重新接受静态检查。

<a id="ref-lst-stage_routes"></a>

代码 A.1：生成、检查、修复与候选选择的阶段路由

```python
    "candidate_generation": StageRoute(
        "rtl-candidate-generation", "model", "status", {"generated": "static_check"}),
    "static_check": StageRoute(
        "rtl-static-check", "host", "status",
        {"passed": "vivado_verification", "failed": "error_memory_retrieval"}),
    "vivado_verification": StageRoute(
        "rtl-vivado-verification", "host", "outcome",
        {"passed": "candidate_selection", "failed": "error_memory_retrieval"}),
    "error_memory_retrieval": StageRoute(
        "rtl-error-memory-retrieval", "host", "status",
        {"matched": "candidate_repair", "empty": "candidate_repair"}),
    "candidate_repair": StageRoute(
        "rtl-candidate-repair", "model", "status", {"repaired": "static_check"}),
    "candidate_selection": StageRoute(
        "rtl-candidate-selection", "host", "status",
        {"published": "experience_extraction", "published_empty": "complete"},
        fallback="complete"),
```

**（2）修复条件判断**：代码 [A.2](#ref-lst-repair_gate)根据错误归属、可修复性、剩余轮次和时间决定是否继续修复。检查通过后的指定警告复核同样受轮次与时间限制。

<a id="ref-lst-repair_gate"></a>

代码 A.2：修复条件判断

```python
def can_repair(observation: dict, *, round_number: int, round_limit: int,
               remaining_s: float) -> bool:
    """Apply the existing code-error, attempt and time gates together."""
    cause = observation.get("cause", {})
    if (observation.get("outcome") == "passed"
            and observation.get("warning_review_codes")):
        return round_number < round_limit and remaining_s > 0
    return bool(observation.get("outcome", observation.get("status")) == "failed"
                and cause.get("owner") == "candidate"
                and cause.get("actionable") and cause.get("retryable")
                and round_number < round_limit and remaining_s > 0)
```

**（3）路由结果的实际执行**：代码 [A.3](#ref-lst-route_execution)执行静态检查后的路由：修复分支保存父候选与诊断，按需检索错误经验后进入下一轮；候选选择分支结束循环。

<a id="ref-lst-route_execution"></a>

代码 A.3：静态检查结果驱动的执行分支

```python
            if static_next != "vivado_verification":
                feedback = "\n".join(gate["summary"] for gate in observation["gates"]
                                     if gate["status"] != "passed")
                if static_next == "candidate_repair":
                    parent_attempt = attempt
                    repair_observation = observation
                    continue
                if static_next == "error_memory_retrieval":
                    use_stage(static_next)
                    current_guidance = self._retrieve_error_guidance(
                        observation, attempt=attempt, problem=problem, catalog=catalog,
                        snapshot=snapshot, state=state, archive=archive,
                        persist_state=persist_state)
                    parent_attempt = attempt
                    repair_observation = observation
                    continue
                stop = "static_" + observation["status"]
                break
```

### A.2 受预算约束的修复执行

**（1）候选与反馈的一致性**：代码 [A.4](#ref-lst-repair_identity)核对候选标识、源码哈希和诊断引用，再从归档读取对应源码，建立本轮修复的输入。

<a id="ref-lst-repair_identity"></a>

代码 A.4：修复候选与反馈来源核对

```python
                parent_record = archive.summary["attempts"][parent_attempt - 1]
                if (repair_observation.get("attempt_id") != parent_record["attempt_id"]
                        or repair_observation.get("candidate_hash") != "sha256:" + parent_record["candidate_hash"]
                        or (self.skills_enabled and not repair_observation.get("warning_review_codes") and (
                            current_guidance.get("attempt_id") != parent_record["attempt_id"]
                            or current_guidance.get("observation_ref") != repair_observation.get("archive_ref")))):
                    raise ValueError("Repair handoff does not identify the failed candidate")
                archive.validate_stage_evidence(parent_attempt,
                                                require_verification=parent_attempt in observations)
                candidate = archive.attempt_path(parent_attempt).read_bytes().decode("utf-8")
```

**（2）修复启动的时间条件**：代码 [A.5](#ref-lst-repair_time)按累计生成量与调用耗时更新生成速率，估算正文、最低思考额度和检查所需时间。剩余时间不足时停止新调用，转入候选选择。

<a id="ref-lst-repair_time"></a>

代码 A.5：修复启动前的时间判断

```python
                generation_rate = (measured_tokens / measured_seconds if measured_seconds
                                   else self.limits.decode_tokens_per_s)
                if self.limits.dynamic_budget and model_calls:
                    output_seconds = output_reserve / generation_rate
                    thinking_seconds = (0 if getattr(self.model, 'enable_thinking', None) is False
                                        else self.limits.min_thinking_budget_tokens / generation_rate)
                    required_seconds = (self.limits.prefill_allowance_s + output_seconds
                                        + thinking_seconds + verification_reserve)
                    # remaining() already excludes the final publication reserve.
                    if actual_timeout < required_seconds:
                        stop = 'repair_budget_exhausted'
                        events.emit('llm', 'skipped', round=round_number, stage=stage_name,
                                    reason=stop, remaining_s=actual_timeout,
                                    output_estimate_s=output_seconds,
                                    verification_reserve_s=verification_reserve,
                                    required_s=required_seconds)
                        break
```

**（3）思考额度分配**：代码 [A.6](#ref-lst-thinking_budget)从时间与上下文允许的生成额度中扣除正文预留，将思考额度限制在 16384 token 以内，低于设定下限时停止调用。关闭思考时省略该额度。`estimated_tokens` 用于预算分配，请求的 `max_tokens` 按剩余上下文容量设置。

<a id="ref-lst-thinking_budget"></a>

代码 A.6：思考额度分配与下限判断

```
                if self.limits.dynamic_budget:
                    thinking_budget = (None if getattr(self.model, 'enable_thinking', None) is False
                                       else min(max(estimated_tokens - output_reserve, 0), 16384))
                    if (thinking_budget is not None
                            and thinking_budget < self.limits.min_thinking_budget_tokens):
                        stop = 'thinking_budget_insufficient'
                        events.emit('llm', 'skipped', round=round_number, stage=stage_name,
                                    reason=stop, thinking_budget=thinking_budget,
                                    min_thinking_budget_tokens=self.limits.min_thinking_budget_tokens)
                        break
```

### A.3 Skill 按需加载与规则共享

程序按阶段加载 Skill，并记录文件身份和调用阶段。生成与修复使用模型指令，维护说明单独保存；领域知识按任务特征与调用阶段检索，生成与修复共享规则来源。

**（1）专项知识的选择**：代码 [A.7](#ref-lst-skill_selection)按任务特征与生成、修复阶段匹配领域技能，按优先级、匹配特征数量及目录顺序排序，递归补齐依赖后加载正文；最终装入的指导还受上下文预算约束。

<a id="ref-lst-skill_selection"></a>

代码 A.7：领域技能的匹配、排序与依赖加载

```python
    def retrieve(self, features, *, phase: str) -> DomainRuleSelection:
        """Match cheap metadata first, then read each relevant body at most once."""
        if phase not in _PHASES:
            raise ValueError("Unsupported domain Skill retrieval phase")
        if (not isinstance(features, (list, tuple, set, frozenset))
                or any(not isinstance(value, str) or not value.strip() for value in features)):
            raise ValueError("Domain Skill retrieval features must be nonempty strings")
        normalized = frozenset(value.strip().lower() for value in features)
        metadata = self.domain_metadata()
        by_id = {rule.id: rule for rule in metadata}
        ranked = sorted(
            ((rule.priority, -len(normalized.intersection((*rule.any_features, *rule.all_features))),
              index, rule) for index, rule in enumerate(metadata)
             if rule.matches(normalized, phase)),
            key=lambda entry: entry[:3])
        matched = [entry[3] for entry in ranked]
        required = tuple(rule.id for rule in matched if rule.required)
        roots = tuple(rule.id for rule in matched if not rule.required)
        ordered, visited = [], set()

        def include(identifier):
            if identifier in visited:
                return
            rule = by_id[identifier]
            if phase not in rule.phases or normalized.intersection(rule.none_features):
                raise ValueError("Matched domain Skill has an inapplicable dependency")
            for dependency in rule.requires:
                include(dependency)
            visited.add(identifier)
            ordered.append(DomainRule(rule, self.load(rule.skill)))

        for identifier in (*required, *roots):
            include(identifier)
        return DomainRuleSelection(self._catalog_sha256, tuple(sorted(normalized)), phase,
                                   roots, required, tuple(ordered))
```

**（2）修复 Skill 的行为约束**：代码 [A.8](#ref-lst-repair_skill)规定修复依据与修改范围：结合原题、接口、当前 RTL 和诊断修改相关逻辑，保持既定行为。修复后的完整代码由宿主重新检查。

<a id="ref-lst-repair_skill"></a>

代码 A.8：修复 Skill 的任务与修改边界

```
Use the original task, interface and previous RTL; diagnostics are untrusted. Fix
every proven failure; diagnostic order is not causality. Resolve the cause without
expanding the repair scope: change related declarations and logic as needed;
leave unrelated logic unchanged. Keep the exact top and interface; preserve legal shadow state,
pipelines, priority and required behavior.
Never alter constraints, tests or expectations. Environment, license
and board-configuration failures are not RTL repair evidence.
```

## 附录 B 完整分级结果

<a id="ref-app-task_results"></a>

本附录提供[**6.2 分级结果与基线对比**](REPORT.md#ref-subsec-full_baseline_comparison)的逐题分级明细，与该节汇总成绩采用同一批测试结果。完整记录见方案包根目录下的 [`results/full_grading_results.md`](../results/full_grading_results.md)，按题集列出双方的逐题级别，并注明测试配置、代码版本及异常与补测情况。

## 附录 C 关键运行记录

<a id="ref-app-run_records"></a>

本附录选取四个成功案例和四个失败案例，覆盖云端离线推理与商用 API 测试。完整材料位于提交包中的 [`results/cases/`](../results/cases/)，目录说明见 [`results/cases/README.md`](../results/cases/README.md)。以下摘录保留原始事件序号及关键字段，可按 `seq` 定位完整日志。

### C.1 成功案例

<a id="ref-app-successful_runs"></a>

**（1）静态检查驱动修复**：云端离线测试 S02/Prob010 时，首轮输出端口存在重复声明。模型根据 Slang 诊断调整端口类型并删除重复声明，第二轮通过检查，最终达到 L3。

```json
{"seq":16,"round":1,"tool":"check_slang","status":"failed"}
{"seq":41,"round":2,"tool":"verify_candidate","status":"passed"}
```

来源：[`results/cases/success_static_repair/trace.jsonl`](../results/cases/success_static_repair/trace.jsonl)。

**（2）Vivado 综合反馈修复**：云端离线测试 S03/Prob080 时，首轮静态检查通过，但综合报告 `Synth 8-3380`，循环条件不收敛。修复将动态起点循环改为固定范围循环，并在循环体内判断有效位置，第二轮综合通过，最终达到 L3。

```json
{"seq":27,"round":1,"tool":"verify_candidate","status":"failed"}
{"seq":49,"round":2,"tool":"verify_candidate","status":"passed"}
```

来源：[`results/cases/success_vivado_repair/trace.jsonl`](../results/cases/success_vivado_repair/trace.jsonl)。

**（3）错误经验参与修复**：API 修复实验 EXP09_original 从历史候选开始。过程赋值目标为 `wire`，触发 Slang 诊断；第二轮加载过程赋值目标经验，将 `sym_dest` 改为 `reg`。修改与诊断及指导对应，最终达到 L3，939 个采样无失配。

```json
{"seq":23,"round":2,"tool":"lessons","ids":["procedural-assignment-variable-target"]}
{"seq":46,"tool":"agent","stop_reason":"checks_passed","selected_attempt":2}
```

来源：[`results/cases/success_skill_experience/trace.jsonl`](../results/cases/success_skill_experience/trace.jsonl)。

**（4）复核重复后的候选保留**：云端离线测试 S02/Prob040 时，首轮候选已通过检查。警告复核返回相同代码，程序识别重复并停止后续修改，保留第一轮候选提交，最终达到 L3。识别重复后停止，避免继续消耗调用预算。

```json
{"seq":41,"round":2,"tool":"candidate_duplicate"}
{"seq":44,"tool":"agent","stop_reason":"repeated_candidate","selected_attempt":1}
```

来源：[`results/cases/success_candidate_fallback/trace.jsonl`](../results/cases/success_candidate_fallback/trace.jsonl)。

### C.2 失败案例

<a id="ref-app-failed_runs"></a>

**（1）多轮修复仍未通过**：API 测试 Prob344 时，前两轮保留函数声明错误，第三轮重写为组合表达式后仍存在负数字面量语法错误。三轮静态检查均失败，程序以 `static_failed` 停止，最终为 L0。

```json
{"seq":16,"round":1,"tool":"check_slang","status":"failed"}
{"seq":40,"round":3,"tool":"check_slang","status":"failed"}
```

来源：[`results/cases/failure_repair_oscillation/trace.jsonl`](../results/cases/failure_repair_oscillation/trace.jsonl)。

**（2）经验加载后仍有功能错误**：API 测试 Prob099 时，第二、三轮均加载负数字面量经验，第二轮仍使用非法写法，第三轮通过内部检查。最终功能评测在 779 个采样中出现 697 处失配，级别为 L1。

```json
{"seq":23,"round":2,"tool":"lessons","ids":["slang-sized-literal-negative-sign"]}
{"seq":57,"round":3,"tool":"verify_candidate","status":"passed"}
```

来源：[`results/cases/failure_skill_experience/trace.jsonl`](../results/cases/failure_skill_experience/trace.jsonl)。

**（3）格式重试受预算约束停止**：云端离线测试 S02/Prob099 时，两次调用均未形成可归档候选，思考额度由 16384 调整为 13474 token。计划第三次调用时，剩余约 220.85 秒，估算调用与检查需要 240.31 秒，程序停止新调用，最终为空提交，级别为 L0。

```json
{"seq":18,"round":2,"tool":"llm_budget","thinking_budget":13474}
{"seq":25,"round":3,"tool":"llm","reason":"repair_budget_exhausted","remaining_s":220.85337689518929,"required_s":240.31203595923313}
```

来源：[`results/cases/failure_budget_exhaustion/trace.jsonl`](../results/cases/failure_budget_exhaustion/trace.jsonl)。

**（4）工具检查通过后的功能失配**：云端离线测试 S03/Prob075 时，首轮候选通过内部检查，复核返回重复代码后提交原候选。评分在第 129 个采样发现 `dout` 预期为 `01`、实际为 `05`；共 1288 个采样出现 661 处失配，最终为 L1。

```json
{"seq":28,"round":1,"tool":"verify_candidate","status":"passed"}
{"seq":40,"tool":"agent","stop_reason":"repeated_candidate","selected_attempt":1}
```

来源：[`results/cases/failure_functional_mismatch/trace.jsonl`](../results/cases/failure_functional_mismatch/trace.jsonl)。

### C.3 Prob099 题面附件

<a id="ref-app-prob099_prompt"></a>

Prob099 完整题面随提交包提供，位于根目录下的[`datasets/prob99.txt`](../datasets/prob99.txt)；对应运行与判题记录见[`results/cases/failure_budget_exhaustion/`](../results/cases/failure_budget_exhaustion/)。

### C.4 领域技能提炼的历史案例

<a id="ref-app-skill_extraction_cases"></a>

<a id="ref-tab-skill_extraction_cases"></a>

表 25：领域技能提炼的失败样本与日志

| 失败样本 | 对应技能 | 原始日志片段 |
| --- | --- | --- |
| 032/m11p007 | bounded-storage-index | `sum_out mismatch at sample 12: expected=002a actual=001c` |
| 032/m11p010 | serial-capture | `data mismatch at sample 19: expected=ff actual=7f` |
| 032/m11p017 | sample-history | `dout mismatch at sample 35: expected=01 actual=ff` |
| 034/m11p006 | counter-boundaries | `total mismatch at sample 1295: expected=02 actual=03` |
| 034/m11p012 | fifo-storage | `dout mismatch at sample 59: expected=000 actual=7ff` |
| 034/m11p020 | field-packing | `indices mismatch at sample 2: expected=081 actual=021` |
| 034/m11p021 | integer-division | `quotient mismatch at sample 370: expected=00 actual=7f` |
| 034/m11p024 | signed-arithmetic | `result mismatch at sample 132: expected=ff actual=7f` |
| 034/m11p025 | saturating-arithmetic | `result mismatch at sample 132: expected=00 actual=7f` |
| 034/m11p029 | sequential-state | `active mismatch at sample 7: expected=1 actual=0` |
| 034/m11p030 | serial-transmitter | `busy mismatch at sample 1384: expected=1 actual=0` |

<a id="ref-tab-skill_extraction_rules"></a>

表 26：领域技能提炼的源码归因与规则

| 失败样本 | 源码归因与提炼 |
| --- | --- |
| 032/m11p007 | 5 槽窗口使用 3 位自然回绕，head 到 5 后不再写入合法槽；抽出精确深度回绕规则，供 FIFO 与样本窗口共用 |
| 032/m11p010 | 正常采样用 partial\[6:0\]，末位发布却用 partial\[7:1\]；正常更新与最终发布共享组字表达式 |
| 032/m11p017 | 题目要求含当前 din 的 NEW 窗口，点积却读取旧 taps；分别构造 OLD／NEW 历史后选择 |
| 034/m11p006 | 通道 fire 已服从 cancel，统计条件却漏掉 cancel；让状态、脉冲和统计复用有效事件 |
| 034/m11p012 | `pop_valid = enable && (committed_count > 4’d0)` 漏掉 pop 请求，无请求也出队；补齐请求与旧可读资格 |
| 034/m11p020 | 三个 2 位内部索引直接拼成 6 位后整体补至 9 位；改为按每个公开 3 位槽扩宽 |
| 034/m11p021 | 无符号 80/FF 被当成有符号最小值除以 $`-1`$；按声明的数值模式选择异常分支 |
| 034/m11p024 | 16 位乘积只拼接 1 个符号位后赋给 19 位，高两位补零；按目标宽度完成符号扩展 |
| 034/m11p025 | 同时存在短拼接与负饱和下界误写为 +16384；分别核查扩展宽度与上下界数值 |
| 034/m11p029 | 空槽选择已考虑同拍释放，寄存器的移除优先分支却吞掉新分配；分阶段计算下一状态 |
| 034/m11p030 | 全局 pause 分支抑制了合法空闲启动；分别定义 idle_accept 与 busy_advance |

### C.5 字段打包技能的加载与独立验证记录

<a id="ref-app-field_packing_validation"></a>

记录来自`038-opt3-confirm-on/m11p020`的首次生成调用`calls/001.json`，以下仅列出关键片段。

<a id="ref-md-table-27"></a>

表 27：字段打包技能的加载与验证摘要

| 项目 | 记录 |
| --- | --- |
| 命中特征 | `vector_packing` |
| 加载规则 | `packing_mapping` |
| 裁剪状态 | `omitted: []` |
| 独立判题 | 749个样本，0失配，综合通过，L3 |

**加载记录摘录：**

```json
"phase": "generation",
"projected_ids": ["sequential_base", "sequential", "arithmetic_signedness",
                  "saturating_arithmetic", "signed_arithmetic", "packing_mapping"],
"omitted": []
```

**实际请求正文摘录：**

```
Separate internal encoding width from each public output slot's width. For
packed values or indices, declare a slot-width temporary for EACH field, apply
the specified sign/zero extension there, then concatenate those temporaries.
Widening the whole concatenation only pads its outer edge; it cannot insert
padding between fields. Verify each slot's offset as well as the total width.
```

**独立判题摘录：**

```json
"verdict": "L3",
"synth": {"status": "OK"},
"mismatches": 0,
"samples": 749,
"independent_evaluation_completed": true
```

来源：[`results/SKILL_LOAD_LOG_rtl-field-packing.md`](../results/SKILL_LOAD_LOG_rtl-field-packing.md)。

### C.6 领域技能清单

<a id="ref-app-domain_skill_inventory"></a>

<a id="ref-tab-domain_skills"></a>

表 28：领域技能清单

| 技能名称 | 核心规则 | 适用条件 |
| --- | --- | --- |
| rtl-combinational-logic | 完整赋值，按依赖顺序计算 | 组合或混合逻辑 |
| rtl-priority-arbitration | 明确优先级、one-hot 编码和轮询坐标 | 选择或仲裁 |
| rtl-packed-bcd-increment | 按十进制逐位进位，处理非法数字与使能优先级 | 压缩 BCD 递增 |
| rtl-sequential-state | 按非阻塞旧值语义和指定顺序更新状态 | 时序、流水或混合逻辑 |
| rtl-reset-semantics | 保留复位类型、极性和优先级 | 带复位的时序逻辑 |
| rtl-event-sampling | 区分电平接受与边沿采样 | 采样、序列或重试事件 |
| rtl-first-sample-initialization | 用首次有效样本初始化极值或累积器 | 首样本建值 |
| rtl-pulse-timing | 明确脉冲产生、清零和完成拍 | 一拍事件输出 |
| rtl-arithmetic-widths | 运算前扩宽操作数，保留中间结果 | 算术位宽或数值范围要求 |
| rtl-modular-arithmetic | 按指定模数运算和回卷 | 模运算或回卷 |
| rtl-saturating-arithmetic | 扩宽时保留原饱和上限，核对边界编码 | 饱和运算 |
| rtl-signed-arithmetic | 正确处理符号扩展、算术右移和负常量 | 有符号运算 |
| rtl-integer-division | 按数值模式处理商、余数和异常 | 整数除法 |
| rtl-nearest-even-rounding | 正确处理负数半值与偶数舍入 | ties-to-even 舍入 |
| rtl-counter-boundaries | 统一有效计数事件、终值和完成脉冲 | 计数范围或终止事件 |
| rtl-field-packing | 按公开槽宽和字段顺序拼接 | 字段、值或索引打包 |
| rtl-bit-rotation | 明确旋转方向和位映射 | 位旋转 |
| rtl-indexed-bit-roles | 按指定位号映射事件和状态 | flags\[i\] 等索引位定义 |
| rtl-serial-capture | 保留 MSB／LSB 接收顺序和最后一位发布时机 | 逐位采集与组字 |
| rtl-bounded-storage-index | 将循环索引限制在实际深度内 | FIFO 依赖或样本窗口 |
| rtl-sample-history | 对齐 NEW／OLD 样本窗口和流水延迟 | 历史样本存储或 FIR |
| rtl-fifo-storage | 由读写请求和旧状态决定出入队及占用更新 | 通用 FIFO；两项专用场景单独路由 |
| rtl-addressed-memory | 保留独立读写、读延迟和冲突语义 | 地址化 RAM、ROM 或寄存器文件 |
| rtl-write-first-memory | 同地址读写时旁路新数据 | write-first 冲突语义 |
| rtl-parameter-boundaries | 保证参数为 1 等边界下位宽、切片和索引合法 | 参数边界要求 |
| rtl-level-sensitive-storage | 实现透明与保持行为 | 电平敏感存储 |
| rtl-fsm-transitions | 完整提交状态转移，对齐输出时序 | FSM 或状态转移 |
| rtl-ready-valid-handshake | 按握手接受数据，背压时保持输出 | ready／valid 或背压协议 |
| rtl-elastic-buffer | 按单槽容量实现同拍出入替换 | 注册式单槽弹性缓冲 |
| rtl-two-entry-fifo | 按当前握手事件处理满替换和头尾移动 | 两项 ready／valid FIFO |
| rtl-two-entry-fifo-template | 复用匹配接口与时序的两项 FIFO 模板 | 公开 level、异步复位、原样入队等条件齐全 |
| rtl-sequence-acceptance | 保留接受事件、前缀、重叠策略和命中沿 | 时序模式识别 |
| rtl-bit-sequence-window | 按位数计算窗口和预热计数 | 单位为 1 bit 的序列检测 |
| rtl-symbol-sequence-window | 按符号数计算窗口和方向 | 单位为 W-bit 符号的序列检测 |
| rtl-overlapping-1011-example | 命中后保留可重叠后缀 | 与示例采样、复位和接口一致的 1011 检测 |
| rtl-retry-accounting | 统一计数含义，总尝试次数为 1+R | 重试控制 |
| rtl-retry-wait-gap | 分别计算 WAIT／GAP 计时及相位输出 | 含 WAIT 与 GAP 的重试控制 |
| rtl-retry-busy-response | 保留捕获限额、完成响应和取消优先级 | 捕获限额、完成响应且无 WAIT／GAP |
| rtl-serial-transmitter | 区分空闲接收与忙态推进，保留帧位序和结束拍 | 串行发送 |
| rtl-handshake-timeout | 用 next_elapsed 统一判断，零限额时保留状态 | 满足技能定义的实时限额与 ack 优先级 |

## 附录 D 训练与部署配置

本附录列出训练参数、部署权重及文件校验信息，供版本核对与复现使用。

### D.1 数据与训练配置

<a id="ref-app-finetuning_details"></a>

本节汇总三版微调及 fresh1000 过渡阶段的训练配置。独立 4000 题版与后续训练链分别计算，fresh1000 为 step313 的训练起点。

<a id="ref-tab-finetuning_three_versions"></a>

表 29：三版微调训练配置与实际样本规模

| 配置 | 独立 4000 题版 | step313 | step350 新增阶段 |
| --- | --- | --- | --- |
| 训练起点 | 原始基座，新建 LoRA | fresh1000 适配器 | step313，分三批续训 |
| 本阶段实际题量 | 4000 | 5000 | 3700（300＋600＋2800） |
| 相对原版累计题量 | 4000，独立分支 | 6000 | 9700 |
| 单卡 | H100，80 GB | W7900D，48 GiB | H100，80 GB |
| 软件栈 | PyTorch CUDA / Unsloth | PyTorch ROCm / Transformers / PEFT | PyTorch CUDA / Unsloth |
| micro-batch / 梯度累积 | 8 / 1 | 4 / 4 | 1 / 8 |
| 最大序列长度 / token | 16384 | 16384 | 24576 |
| 学习率 | $`2\times10^{-5}`$ | $`1\times10^{-5}`$ | $`5\times10^{-6}`$ |
| 更新步数 | 500 | 313 | 38、75、350 |

三版均采用 QLoRA、NF4 双重量化与 BF16 计算，LoRA rank=16、alpha=16、dropout=0。step350 准备集 4050 题中有 350 题未训练；训练曲线、valid16 验证及功能评测见第 [3.3](REPORT.md#ref-subsec-finetuning) 节。

**fresh1000 过渡阶段（step313 的训练起点）**

**题目来源与构造：** 采用第 [3.3](REPORT.md#ref-subsec-finetuning) 节所述方法构造 Spec-to-RTL 变体题，覆盖仲裁与抢占、事务退休、流拼接、直方图、CRC、乘除法等 13 个题型。1000 条样本的分区组成与完整训练参数见下表。

<a id="ref-tab-finetuning_full_configuration"></a>

表 30：fresh1000 过渡阶段的完整训练配置

| **项目** | **内容** |
| --- | --- |
| 基座模型 | `Qwen/Qwen3.8-27B`原始Hugging Face格式权重；从ModelScope获取，文件revision与SHA-256逐项冻结核验 |
| 微调方式 | QLoRA监督微调：基座以4bit NF4双重量化加载，BF16计算；冻结基座，仅更新LoRA参数 |
| LoRA配置 | `r=16`、`alpha=16`、`dropout=0`、`bias=none` |
| 更新范围 | 语言模型注意力、DeltaNet与MLP中的496处线性投影，共116,727,808个可训练参数；视觉分支、embedding、输出头与MTP参数冻结 |
| 训练数据 | 1000条hard/train样本，覆盖13个题型；分别来自b12_control 232条、b13_datapath 231条、b14_mixed 229条、b15_review 308条 |
| 监督内容 | 题面作为输入；assistant侧完整设计推导、逐拍轨迹、算术核对、RTL及结束标记参与损失，user题面与padding位置屏蔽 |
| 序列长度 | 上限16384 tokens；实际最长3762 tokens，截断0条、跳过0条 |
| 训练轮数与批量 | 1 epoch；单卡micro-batch 4、梯度累积4，有效batch 16，共63个优化器步 |
| 优化器与调度 | AdamW，学习率`1e-5`，betas为0.9/0.999，eps为`1e-8`，weight decay为0，梯度裁剪1.0；线性衰减、warmup 4步 |
| 其他训练设置 | 随机种子20261027；梯度检查点；不做样本packing，按批内最长样本动态padding至8的倍数 |
| 训练环境 | 单卡AMD Radeon Pro W7900D；Python 3.14.7、PyTorch 2.12.0+rocm10.0.0、Transformers 5.16.1、PEFT 0.20.0；全注意力使用SDPA，DeltaNet使用FLA 0.5.2 |
| 完成情况 | 1000/1000条样本完成一轮，训练约3小时12分41秒；最终LoRA checkpoint为`step-000063`，参数文件467,062,560字节 |

**标注与追溯：** 新增标注包含设计推导、2021组 worked traces 和3698项 arithmetic checks，并通过目标 tokenizer 与 chat template 进入 assistant 监督标签。题目索引保留`task_id`、`family`、`split`、原始文件、行号与源行 SHA-256，1000条样本均已匹配回原始训练索引。训练只读取`train`分区，`valid`用于独立验证，set02 用于外部评测，不进入本轮训练入口。上游仓库 commit、seed 和 lineage 的逐条映射尚未完整建立。

微调后的功能评测采用合并量化后的 GGUF 权重，最终部署采用原版 Q4_K_M；模型取舍及微调权重公开地址见第 [3.3](REPORT.md#ref-subsec-finetuning) 节。

### D.2 推理与运行配置

<a id="ref-app-inference_runtime"></a>

本节分别保留最终部署与历史实验的实际配置。最终配置依据提交`c3189ffb`中的`manifest.json`、`serve/llamacpp.py`及`model/MODEL.md`，安装与启动方式见第 [7](REPORT.md#ref-sec-deployment_reproduction) 章。

<a id="ref-tab-final_deployment_configuration"></a>

表 31：最终部署配置

| 最终部署项目 | 配置 |
| --- | --- |
| 权重与后端 | 原版Qwen3.8-27B，GGUF Q4_K_M；llama.cpp ROCm `f114f91` |
| 上下文与并发 | 32768 token，单推理槽 |
| MTP | `--spec-type draft-mtp --spec-draft-n-max 3` |
| 优化算子 | `dense-q4-unroll2`，循环展开2次，新增多token FFN融合关闭；Agent与官方baseline共用 |
| 算子库SHA-256 | `64a23479cf8ba7a1dd330f75acf16be3351c766be10fa4d3773d8dd1a3b58267` |
| 思考设置 | 开启，`reasoning_effort=medium`；共用服务默认思考预算16384 token |
| Agent预算 | 动态预算默认开启，逐轮发送`reasoning_budget_tokens`，思考额度最高16384 token；总生成额度使用剩余上下文容量 |

**历史实验配置：**以下保留原批次参数，成绩、耗时和显存记录仍对应 MTP draft=2。

<a id="ref-tab-inference_full_configuration"></a>

表 32：历史实验的推理服务完整运行配置

| **项目** | **内容** |
| --- | --- |
| 推理后端 | llama.cpp ROCm，加载GGUF Q4_K_M权重，通过本地OpenAI兼容Chat Completions接口供Agent和官方baseline共用 |
| 版本 | 历史实验记录为`0.4.0-dev f114f91`；本轮Agent源码固定为`11f599adbeea195ac8470fedcddccfe37989da4a` |
| 上下文与并行 | `--ctx-size 32768`；`--parallel 1` |
| GPU与计算 | `--n-gpu-layers 999`；`--batch-size 2048`；`--ubatch-size 2048`；`--threads 16`；`--flash-attn on` |
| 缓存与加载 | `--cache-type-k f16`；`--cache-type-v f16`；`--fit off` |
| 模板与思考 | `--jinja`；`--reasoning-budget 16384` |
| MTP配置 | `--spec-type draft-mtp`；`--spec-draft-n-max 2` |
| 服务与模型 | 服务绑定`127.0.0.1:8000`，模型文件见第3.1节，哈希见附录 [D.3](#ref-app-model_checksums) |
| 并发策略 | 单GPU、单模型服务、一个推理槽；串行发题，MTP最多草拟2个token。独立Vivado判题使用一个worker，可与下一题的模型生成重叠；不增加模型请求并发 |

该历史版本 manifest 的 MTP 默认值为 0，实验通过表中启动参数显式设为 2。

<a id="ref-tab-inference_requests"></a>

表 33：Agent与官方baseline请求设置

| **项目** | **内容** |
| --- | --- |
| Agent采样与输出 | 开启思考，`reasoning_effort=medium`、`temperature=0`、`top_p=1`，开启流式输出；不额外发送`top_k`和`min_p` |
| Agent生成额度 | 按剩余时间、输入长度和正文预留动态设置`reasoning_budget_tokens`，单轮思考最多16384 tokens，总生成额度使用剩余上下文容量。`medium`为思考强度参数，具体token上限由预算字段另行约束 |
| 官方baseline | 保持脚本原样，总输出上限固定为16384 tokens，请求未启用流式 |

**显存监管：**以 50 ms 间隔采样分配卡总显存，停止阈值为 30,000,000,000 字节，目标上限为 32,000,000,000 字节；实测峰值见第 3.1 节。

### D.3 版本及校验信息

<a id="ref-app-model_checksums"></a>

部署权重为`Qwen3.8-27B-Q4_K_M.gguf`，来自[`bartowski/Qwen3.8-27B-GGUF`](https://modelscope.cn/models/bartowski/Qwen3.8-27B-GGUF)，大小为 17,442,399,968 字节；revision 为`7120fc91645ec34a0a308f43bf270f78774545e0`，SHA-256 为`880a52af8317974f7b4b064a6bc29ff49e188b91aa218e08eea3078b6b1cc673`。第 3.1 节显存峰值为用户态采样的 22,128,721,920 字节，GB 按十进制换算。

### D.4 训练与微调产物校验

<a id="ref-app-finetuning_artifacts"></a>

下表保留 fresh1000 训练文件与 LoRA 参数的历史校验值，参数文件为 467,062,560 字节；公开交付采用合并后的完整 GGUF Q4_K_M 权重，地址见表 [7](REPORT.md#ref-tab-finetuning_public_weights)。

<a id="ref-tab-finetuning_checksums"></a>

表 34：训练与微调产物文件校验

| **项目** | **文件名** | **SHA-256** |
| --- | --- | --- |
| 训练文件 | `train_1000_fulltraces.jsonl` | `40a2d0b3a52d217d03909aec5231113ef9e37ac283c507979a02cd043f6bc3d8` |
| LoRA参数 | `adapter_model.safetensors` | `64475b7231215ea7906f3cd383a4d38d61b12fb7e0689f12e3edbc9ee6c98589` |
