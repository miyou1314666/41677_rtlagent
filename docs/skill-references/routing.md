# Skill 路由接入审查

## 这次接了什么

沿用 `Runtime.solve()` 的原有顺序，由 Python 决定下一步。默认每题最多三轮代码调用：
第一次生成，之后最多两次修复；提前通过就结束。无完整代码的回复也占一轮。
开启自测时，原有测试台生成另有一次模型调用，本次没有改变它的预算方式。

| 位置 | 接入行为 |
| --- | --- |
| [runtime.py](../../agent/solver/runtime.py) | 拆题 ready/ready_with_assumptions、设计检索 matched/empty 后进入生成 |
| 同上 | 静态通过后进入 Vivado；失败必须归属 candidate、actionable、retryable，且还有轮数和时间，才能检索错误经验并修复 |
| 同上 | 修复入口检查父候选哈希、观察记录和检索引用，并重新校验归档文件 |
| 同上 | 每次修复读取归档中的完整父代码；空回复之后再次尝试也保留原失败版本 |
| [prompts.py](../../agent/context/prompts.py) | 修复输入增加结构化观察，包含失败阶段、检查项、候选身份和已有诊断字段；受原上下文总长度限制 |
| [stages.py](../../agent/solver/stages.py) | 静态失败从 gates[].summary 取检索文字；Vivado 检索使用失败阶段及其诊断代码 |
| 同上 | 设计经验按 features 在本题需求文字中匹配编号，停止复制历史编号；没有文字匹配时编号列表为空 |

## Skill 怎样执行

- 每个阶段使用原来的固定名称加载 SKILL.md，并在 trace.jsonl 记录。
- 生成和修复将各自的主文件放进模型输入，调用记录保存指令及文件哈希。
- 初始化、拆题、检索、检查、选择和提取仍由已有 Python 函数执行。
- references 中的维护说明、交接定义继续供开发时查阅。
- 经验晋升保持为解题外的独立工作。

本次复用现有加载器、归档和模型接口，没有增加路由框架或拆题模型调用。
拆题语义、经验语义匹配、独立晋升执行器和两条 Vivado 路径的时钟统一仍是后续工作。

## 审查重点

1. 三轮上限是否符合预期：初版一次，修复最多两次。
2. 静态失败和 Vivado 失败是否都能带着同一候选的诊断进入修复。
3. 非代码问题、无可执行诊断、经验检索不可用时是否按门禁停止。
4. 修复后是否重新检查，选定输出后是否才提取经验。

## 已做检查

在 Windows Python 的 UTF-8 模式下执行：

```powershell
python -X utf8 -B -m unittest tests.unit.test_runtime.RuntimeTests tests.unit.test_runtime_skills tests.integration.test_runtime_safety tests.contract.test_artifacts
python -X utf8 -B -m unittest tests.unit.test_selftest
python -B -m scripts.check_boundaries
python -B -m scripts.check_docs_links
```

模拟求解和归档回归共 45 项，42 项通过，3 项 Linux/WSL 专用测试跳过。
冻结自测相关的 16 项模拟测试全部通过，合计 58 项通过、3 项跳过。
首次沙箱运行无法访问临时文件；允许临时目录访问后，默认 GBK 读取 UTF-8 日志又导致
两项检查失败。使用 `-X utf8` 重跑后通过，测试断言保持原样。

这次未连接 API、未使用桌面题集、未启动 Vivado。审查通过后再进行联网单题测试。
