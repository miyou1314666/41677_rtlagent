# RTL 修复工具

确定性 RTL 修复集中在 [agent/tools/repair/](../agent/tools/repair/)，作为独立纯计算能力。
它接收完整父源码和绑定诊断，返回完整修改提案和编辑记录；不调用模型、
不读写文件、不启动 Vivado，也不返回“验证通过”。

```python
from agent.tools.repair.declarations import repair_declarations
from agent.tools.repair.literals import repair_negative_decimal_literals

proposal = repair_declarations(source, diagnostic, top="TopModule")
literal_proposal = repair_negative_decimal_literals(source)
# proposal.source 为 None 表示不支持；否则仍须重新验证该完整源码。
```

## 支持范围

| 编译诊断 | 修改 |
| --- | --- |
| VRFC 10-1280：输出被过程赋值但声明为 net | 将单独 ANSI 输出声明改为 `reg` |
| VRFC 10-9336：ANSI 输出在模块体重复声明 | 核对范围与符号一致，将变量类型放在端口声明中，移除重复声明 |
| `FODEX-STATIC-NEGATIVE-LITERAL-001`：十进制定宽字面量把负号写在基数后 | 将本候选中的全部同类词法改为 `-<width>'sd<magnitude>`；原宽度不能表示正幅值时先扩一位 |

只处理简单 ANSI 模块、数字 packed 范围、诊断明确指名的输出。
保持逻辑、接口方向、顺序、范围、符号、其他模块及注释；拒绝共享声明、
冲突类型、初始化声明、宏、task/function/generate 和已检测到的连续驱动。
它不是通用 SystemVerilog 解析器或功能修复器。不支持时由既有模型修复继续处理。

## 在 Agent 中的调用

1. Runtime 按既有归因、轮次与剩余时间准入修复。
2. [verification/repair.py](../agent/verification/repair.py) 核对候选源码哈希、
   candidate/actionable/retryable 及相应证据：声明修复只接受 `compile` 失败，
   负数字面量修复只接受源码哈希绑定的 Slang 失败（兼容旧静态诊断码），并由纯工具
   再次确认精确词法模式，然后调用对应纯工具。
3. 命中时建立普通修复子候选，不额外增加轮次。归档
   `repairs/NNN-declarations.json` 或 `repairs/NNN-negative-literals.json` 的父身份、
   依据、编辑与版本；子候选 generation 记录对应 host tool method 与
   `model_name=not-invoked`，
   阶段事件记录 `execution=host`，没有伪造模型调用文件或 token 用量。
4. 子候选重新走静态检查和相同验证计划，不生成或运行自测台。
   验证失败继续既有修复流程；编译失败候选不因工具提出修改而获得发布资格。

一般修复仍由 [Runtime](../agent/solver/runtime.py) 调用注入的模型。
父源码 ≤8000 UTF-8 字节，或上次补丁格式错误时，优先要求完整 RTL；其他情况
保留严格补丁偏好。解析器仍接受已有合法补丁，拒绝错误 hunk 计数、范围和上下文。
不截断父源码，也不降低输出 token 上限。

模型修复调用上限：静态/编译错误 45 秒，其他错误 90 秒；同时不超过剩余工作
预算减去 30 秒复验预留。预算不足不发起调用。该预留是调度策略，不能保证 Vivado
在 30 秒内完成；完整题目耗时和得分收益须另外实测。初次生成沿用原预算。

## 验证

免费软件回归：

```sh
python -B -m unittest tests.unit.test_rtl_repair tests.integration.test_rtl_repair -v
python -B -m scripts.check_boundaries
python -B -m scripts.check_docs_links
```

覆盖精确修改、接口不变、拒绝范围、证据身份、Skills 开关、无额外模型调用、
失败不发布、原轮次限制、模型回退、完整源码策略、时间上限及 DUT-only 验证。
这些软件测试使用脚本模型与注入后端，不调用付费 API 或真实 Vivado。
云上候选复放与真实编译日志保存在源码树外；不把局部复放计为完整评测收益。
