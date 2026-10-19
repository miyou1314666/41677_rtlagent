# 静态检查

> 当前状态以[前四项整合记录](../integration-first-four.md)为准。
> 下列初次第 3/4 项记录保留当时范围；暂缓的 BCD 位宽、双模式移位和独立状态检查
> 已在复审后补入，临时 `rtl_semantics` 模块已合回 `agent.tools.rtl`。

## 队友整合第 4 项：双方重叠的状态检查（2026-10-17）

比较基准为本分支 `813b749` 与队友 `accf669` 的函数实现，保留前 1–3 项未提交改动。
本项围绕已有状态检查吸收增量，生产修改集中在 `agent/tools/rtl.py`，沿原有
`review_semantics → static_observation → repair → recheck → selection` 执行。
没有新增兼容层、降级分支、求解入口或模型调用类型。

| 双方重叠能力 | 整合决定及理由 |
| --- | --- |
| 存储器读写、双入口 FIFO | 实现相同，保留，避免重复注册 |
| 弹性缓冲器 | 保留我们的三元分支信息解包，与现有块读取接口一致 |
| 复位事件控制 | 保留题面明确命名复位信号的绑定；不采用凭 rst/reset 名称猜测复位对象 |
| 多驱动 | 吸收内部变量多过程写入；只读模块级简单声明并排除局部同名变量，不强制整个设计改成单个 always_ff |
| 未驱动重试状态 | 保留我们的作用域、部分写入、拼接写入和复杂声明边界；未声明错误由 slang 处理 |
| 公共状态镜像 | 保留提示性记录；仅出现旧值读取不能证明违反题目要求的延迟 |
| 重试次数 | 吸收多一次 `used <= 1 + R`，保留少一次 `used < R`；只用于明确从 1 起计的总尝试计数，不凭变量名称改写零起计重试数 |
| 限值锁存 | 吸收单独指定 max_retries 或 timeout_limit；按肯定要求分别检查，不把实时限值改为锁存限值 |
| 空闲事件范围 | 保留我们的 else 数据存在性检查，与现有接口一致 |
| 超时重试、开始清结果、结束清等待计数 | 实现相同，保留 |
| 倒计数完成脉冲 | 实现相同，保留 |

这张表记录双方已有能力的整合，不代表队友所有新增静态检查已接入。
独立新增的握手超时、串行发送、序列可达性等规则没有在本项自动注册；透明锁存器策略
也仍属后续条目。饱和算术和接口检查的差异不混入本项状态规则修改。

次数上界检查还排除其他条件已提供约束、循环/case 控制，以及同一分支后续写入覆盖递增的
情况；不能只看到一个宽松比较就断言实际多发了一次。

验证要求：新增行为、合法替代和原有证据边界均需通过；全链路用真实 pyslang、固定模型
回复、模拟验证器，分别验证 Skill off/on 的初版拒绝、修复输入、源码哈希归档、重新检查、
只验证修正版及最终发布。这是软件整合证据，不是模型修复效果、RTL 功能仿真或官方成绩。

验证环境：Windows，`PYTHONUTF8=1`，显式设置
`FODEX_TEST_STATIC_PYTHON=D:\tools\python\python3.13.7\python.exe`。执行：

```text
python -B -m unittest tests.unit.test_stateful_merge tests.unit.test_independent_rtl_semantics tests.unit.test_rtl_static_evidence tests.unit.test_rtl_stateful_hazards tests.unit.test_rtl_arithmetic tests.unit.test_rtl_counter tests.unit.test_rtl_interface tests.unit.test_rtl_interface_declarations tests.unit.test_slang tests.unit.test_routing tests.unit.test_runtime tests.integration.test_runtime_safety tests.integration.test_slang_tool
```

282 项中 276 通过、6 项 POSIX/Linux 专用测试跳过、0 失败。随后补充其他边界约束与
覆盖写入的反例并收紧对应推断，最终重跑：

```text
python -B -m unittest tests.unit.test_stateful_merge tests.unit.test_rtl_static_evidence tests.unit.test_rtl_stateful_hazards tests.integration.test_slang_tool.SlangToolTests.test_merged_stateful_guards_complete_runtime_repair_chain
python -B -m scripts.check_boundaries
python -B -m scripts.check_docs_links
git diff --check
```

最终聚焦 43 项全部通过；其中 Runtime 用例包含三个增量 × Skill off/on 的六条闭环。
165 个模块无依赖越界或循环、30 份维护文档无本地坏链、diff 无空白错误。
求解循环、基础 prompt、slang 实现和官方 baseline 无本项修改。未执行全仓回归；
前两项已记录的修复上下文预算问题仍未处理，不把本项检查通过解释为全仓无已知问题。

## 队友整合第 3 项（2026-10-17）

参考队友 `feat/stateful-rtl-guards` 的 `accf669` 中 BCD、Gray、右移检查，
保留诊断编号和可执行的修复方向，按本分支的证据边界重新限定识别条件。
实现位于 [`agent/tools/rtl_semantics.py`](../../agent/tools/rtl_semantics.py)，
由既有 `review_semantics` 在 slang 成功后调用，新增检查排在原有检查之后，
不改变原有失败优先级。slang failed/unknown/unavailable 时不推断二次语义错误。

| 检查 | 当前可拒绝的范围 | 不作错误推断的情况 |
| --- | --- | --- |
| BCD 二进制加一 | 题目明确两位 BCD 和 09→10；唯一多位输出直接取原始 BCD+1；无条件或可确定的标量输入分支 | 中间计算、按低位条件加一、后续校正、部分写入、多输出用途不明 |
| BCD 非法 carry | 题目明确原始数位大于 9 要清 carry；对应分支最终赋 carry=1 | 计算后数位溢出、别名、否定条件、嵌套条件不明或随后覆盖 |
| Gray 旧值 | 题目明确新 binary 的 reflected Gray；同一时钟分支将 binary 加一，却由旧 binary 直接生成 gray | 正确共享 next 值、内联新值、不同分支、保持、重复赋值、复杂状态或时钟条件 |
| 算术右移 | 题目明确有符号算术右移，单输出直接对无符号输入执行 >>> | signed 输入、显式 cast/符号填充、别名、双模式任务或上下文不明 |

新检查复用原有顶层隔离、注释/字符串掩码和块边界读取。仅分析完整可识别的
简单连续赋值或单过程分支树；复杂声明、实例、局部变量遮蔽、函数和 generate
保留给编译器及后续行为验证。检查通过只代表没有识别到上述反模式。

未原样移植队友“见到 BCD+1 即拒绝”“Gray RHS 含 binary 即旧值”及
“未找到 signed 写法就认定双模式缺失”的推断。这些模式分别可能误伤十进制校正、
内联新值表达式和其他等价符号扩展。窄数位复制后比较 9 的启发式也未升级为硬门禁：
它尚不能证明该局部计算决定题目输出。未驱动重试状态复用本分支已有检查；
未声明标识符交给 slang，不按命名模式另造语法检查。

软件验证覆盖反模式、合法替代、需求否定、源码位置、slang 前置状态和既有修复提示投影；
原生 pyslang 集成用例确认三类反模式可以编译，但由对应语义门禁拒绝。
本项没有调用模型或 Vivado，也没有证明 14B 的功能通过率或泛化收益。

验证记录（显式配置 `FODEX_TEST_STATIC_PYTHON=D:\tools\python\python3.13.7\python.exe`，
`PYTHONUTF8=1`，仅启动本机 pyslang 子进程）：

```text
python -B -m unittest tests.unit.test_independent_rtl_semantics tests.unit.test_rtl_static_evidence tests.unit.test_rtl_stateful_hazards tests.unit.test_rtl_arithmetic tests.unit.test_rtl_counter tests.unit.test_rtl_interface tests.unit.test_rtl_interface_declarations tests.unit.test_slang tests.unit.test_routing tests.unit.test_runtime tests.integration.test_runtime_safety tests.integration.test_slang_tool
```

该轮 267 项：261 通过、6 项 POSIX/Linux 专用测试在 Windows 跳过、0 失败。
随后增加零位移分支和深层嵌套保护，并将新增门禁放在已有门禁之后，重跑：

```text
python -B -m unittest tests.unit.test_independent_rtl_semantics tests.unit.test_rtl_static_evidence tests.integration.test_slang_tool
python -B -m scripts.check_boundaries
python -B -m scripts.check_docs_links
git diff --check
```

最终聚焦检查 66 项全部通过；164 个模块无依赖越界或循环，30 份维护文档无损坏本地链接，
diff 无空白错误。未执行全仓测试；第 1/2 项已记录的修复提示预算超限问题不在本项修复范围。

### 全链路复核

补充 `tests.integration.test_slang_tool.SlangToolTests.test_semantic_guards_complete_existing_runtime_repair_chain`：
分别覆盖 BCD 二进制加一、非法 carry、Gray 旧值、无符号算术右移，在 Skill off/on
各走一次，共 8 条真实 Runtime 路径。使用真实 pyslang、固定的两次模型回复和模拟验证器，
不调用付费 API 或 Vivado。逐条断言初版静态失败、修复输入含原题/原始源码/对应诊断、
两版静态归档绑定各自源码哈希、修正版静态通过、仅修正版进入验证且最终发布修正版。
这补足检查函数到候选发布的接线证据，不代表模型会自行产生该修正版，也不冒充功能仿真。

同一聚焦命令加入该用例后共 67 项；检查内容仍包含原有的合法替代与误报反例。
本次复核仅补充测试与记录，未再改变生产规则、模型提示、求解策略或前两项改动。

对应 skill：[`rtl-static-check`](../../skill/rtl-static-check/SKILL.md)。[返回流程总览](workflow.md)。

## 做什么

在运行 Vivado 前执行保守文本门禁：禁止的外部依赖、受支持的简单顶层接口比较，
以及明确任务中的已证实窄源码反模式。

## 前后怎么接

已归档的初版或修复代码 → StaticObservation（静态结果）→ Vivado 或错误检索。

- 初版 `generated` 和修复版 `repaired` 都进入这一步。
- 结果保留候选哈希、失败检查项和文本摘要，便于定位和修复。
- 显式简单 ANSI 接口比较名称、方向、数字范围两端和 signed；题面列表只比较名称、方向和位宽。
- 无法解析的形式用 unknown 说明实际检查范围。

## 当前实现与接入待办

代码入口：[runtime.py](../../agent/solver/runtime.py)、[stages.py](../../agent/solver/stages.py)。以下状态依据 2026-10-05 的代码核对。

- `agent/tools/rtl.py` 对显式简单 ANSI 接口按名称比较方向、数字范围的两端和 signed 属性，处理连续端口的声明继承；`wire/reg/logic` 不作为公开接口差异。
- 仅有题面端口列表时，只核对实际抽取的名称、方向和位宽，不推测 signed 属性或下标方向。声明顺序、参数语义和完整辅助模块层次尚未覆盖；复杂声明保留 unknown。
- `stages.py` 始终输出 source_support、interface，并按窄适用条件输出算术、计数和
  状态型语义门禁；条件门禁记录稳定诊断码与源码行，
  需求编号仍未完整填写。
- passed 时的 established=public_interface 范围偏宽，需要按检查能力收窄或补齐实现。
- `runtime.py` 当前直接检查归档源码；非 passed 结果不会进入 Vivado。

2026-10-09 已把主 Skill 和 handoff 收窄为实际的 `source_support`、`interface`
两个文本门禁，并明确 prompt-only 接口只比较名称、方向和位宽。层次、参数、
声明顺序、lint、位置和需求映射保留为未来能力，不再写成当前门禁。

2026-10-10 在归档 Qwen3-14B 饱和累加器候选中连续观察到
`(acc + operand) > 8'hFF`：两操作数和比较上界均为 8 位，比较前已经失去进位，
但原有两个门禁仍判 passed。新增 saturating_add_width 只识别两个简单无符号 N 位
顶层端口直接相加并与同宽全一常量比较的情形；命中时沿原有静态失败修复路线，
未命中不表示算术正确。生成 Skill 同时给出显式零扩展的可执行例子，降低首次生成
复用错误模板的概率。

同日的 Qwen3-14B 对照中，倒计数器 Skill-on 提示已收到“按更新前边界产生脉冲”，
但候选仍在 `count_reg > 0` 的整个递减分支无条件置位 `done_pulse_reg`。新增
counter_transition_pulse 只在原题明确规定命名脉冲“仅在 1 到 0”时，识别平坦的
正数递减分支及公开信号的常见内部别名；嵌套判断和其他编码不拒绝。生成 Skill
同时加入 `done_pulse <= (count == 1)` 示例以及旧计数 2/1/0 的返回前检查。

2026-10-12 针对留档四道状态题增加窄门禁：简单源码字面分隔符不平衡、
同步复位事件列表矛盾、公开输出
混合/多过程驱动、写分支压制正常同步读或漏写同址旁路、单项 ready/valid 注册
`in_ready`、丢失同沿替换项或把非阻塞更新的内部 valid/data 再镜像到公开输出，以及重试控制器读取未驱动的简单内部 `logic` 或明确
少一次/未初始化影子计数的重试边界。其中分支门禁使用括号及
`begin/end` 平衡扫描，不跨预处理和复杂控制流作推断。历史候选回放命中了已知的
存储器、缓冲器、同步复位、混合驱动和未驱动状态错误；1011 检测器的重叠语义仍由
条件生成规则和后续行为验证负责，不把特定序列答案硬编码进静态检查。所有命中继续
沿已有静态失败修复路线，没有新增模型调用入口；pass 只表示精确反模式未出现。

2026-10-13 的新 t10 Skill-on 候选收到序列专项包后仍生成字面状态机：复位态只能写入
`4'b1000` 等状态，而唯一拉高 `match_pulse` 的 `4'b1001` 从未被写入，冻结 Icarus oracle
在 T10.5 报漏检。新增 `sequence_match_reachability` 会拒绝两类精确反模式：历史/前缀寄存器
已经等于完整字面模式后才拉高脉冲（漏掉当前接受位，晚一拍），以及 case 选择器为简单标识符、
所有状态赋值都是已知字面量时“匹配 case 标签不在任何 RHS 中”的可证明不可达分支。窗口实现
和独立 golden 通过，计算/enum/next-state 编码保持 deferred。它不证明一般前缀、失配或重叠
语义，完整功能仍由独立行为 oracle 判定。

同日后续双入口 FIFO/超时重试题回放显示：FIFO 的多过程输出 owner 已由既有门禁命中，
但缺少结构规则导致修复重复；重试候选则在 failed-bound 分支保留了旧 `wait_count`，仍被
静态判 passed。当前新增 `retry_terminal_wait_clear`，只在题面明确写出上限清零时检查
平衡的 attempt-limit `if/else`，并接受祖先块已给出的零默认；它不证明其他 completion
路径或任意状态机正确。双入口 FIFO 的修复由独立条件包完成，未另造静态功能判定。

随后同模型冻结复测暴露了第二层缺口：FIFO 虽选中了专项包，仍把 `in_ready` 写成未复位的
时序量，并在满队列同入同出时把新数据直接写到 head；重试候选的计数镜像修复又在简单
enum typedef 后重复声明 ANSI 输出，而公开 `busy`/`wait_count` 仍从同拍非阻塞更新的影子状态
取旧值。现在 `two_entry_fifo_structure` 聚合报告注册 ready、`2'h10` 和可证明的无条件 head
替换；`retry_public_state_ownership` 报告公开寄存输出的一拍影子镜像；接口前缀扫描则可跨过
简单 enum typedef 识别后续端口重声明。三者只扩展现有静态检查和修复路线，不增加入口、
状态所有者或模型调用类型，pass 仍不等于功能证明。

第二轮冻结复测中，FIFO 已改为组合 ready，却新增未驱动公开 `level`，并把原始
`in_valid && out_ready` 当作双向传输条件；满队列分支仍用新输入覆盖 head、保留旧 tail。
同一 `two_entry_fifo_structure` 现聚合这些可由源码直接证明的问题：公开 level 必须有 driver，
push/pop 必须分别带本侧 ready/valid，识别出的满队列替换必须 old tail→head、input→tail。
golden 正控保持通过；任意别名、指针或代数等价实现若不落入这些窄模式仍交给后续验证。

第三轮静态修复已消除上述三项，但把 `push/pop` 改成时序块内的
`logic push = ...` / `logic pop = ...` 声明初始化；Icarus 中它们没有按当前握手逐拍重算，
首个输入未入队。门禁现在另拒绝这两个事件名的声明初始化，要求模块级声明加连续赋值或
`always_comb`。该结论来自候选源码与独立 oracle 首错，未把 oracle 内容送入生成/修复上下文。

第四轮重试候选完全没有 retry increment，却因 `wait_count < timeout_limit` 中出现通用单词
`limit`，被旧 `retry_attempt_bound` 误绑定为 used-attempt 比较并收到错误反馈。当前比较绑定
同时要求计数名含 attempt/retry/used；若明确 1+R 题已把 used state 置一却从不加一，则报告
`FODEX-STATIC-RETRY-PATH-MISSING-001`。另增 `retry_latched_limits`：只在题面明确“latches both
limits”时检查两个输入均写入保留状态，并拒绝识别出的忙期条件绕过已有 latch 使用实时输入。

第五轮 FIFO 修复继续漏掉 push-only 空队列与 pop-only 满队列的数据移动：前者只写 tail，
后者没有 `head <= tail`。`two_entry_fifo_structure` 现对可识别的平衡 head/tail if/else 结构
检查这两项必要移动，并保留既有同时传输检查；case、指针或数组编码不因无法识别而被拒绝。

第六轮重试最终候选只漏了新事务清除上一事务的 `success_out`。既有分支检查未运行，原因是
题面触发只接受“clear ... on every accepted start”，没有覆盖当前题的“Accepted start ...
clears ...”及“Clear ... on new start”。适用条件现覆盖这三种等价短语；候选回放失败、golden
回放通过，行为判断本身未放宽。

第七轮重试修复残留未声明 `current_attempts_used`，且 busy 外层直接处理 cancel/response/timeout，
timeout 还总是完成失败而不走剩余重试。`retry_undriven_state` 现同时识别使用但未声明的
`current_/latched_/saved_` 语义 shadow；新增 `retry_idle_scope` 与 `retry_timeout_path` 分别覆盖
明确的 idle-ignore 和 timeout-retry 合同。三个门禁在失败候选上同时命中，golden 均通过。

2026-10-13 的 t11 修复复测生成了功能正确的
`attempts_used < (3'd1 + max_retries_latched)`。旧门禁只识别 limit 在加号左侧的写法，未绑定该
等价比较，随后又因 `attempt_pulse` 名含 attempt 而把脉冲误作 used counter，错误报告
`FODEX-STATIC-RETRY-PATH-MISSING-001`。当前门禁同时识别 `limit + 1` 与 `1 + limit`，且后备计数
搜索排除 pulse 名；新增回归覆盖交换律正控与 pulse-only 非计数控制。原 Skill-on 候选在修复后
通过全部适用静态门，并通过冻结 Icarus t11 oracle；该文本门禁通过本身仍不证明一般功能。

同日从零复测又暴露了相邻但独立的脉冲缺口：Skill-on 候选把两条默认清零都放在 busy arm，
事务完成后的下一拍已进入 idle 且 `start=0`，`done_pulse` 因无赋值继续保持为一。新增
`retry_event_pulse_defaults` 仅在题面明确要求两个具名脉冲每个非复位边沿默认清零时运行；
对平衡的同步复位 idle/start 结构，它只拒绝可证明的 no-start 保持路径，并接受非复位祖先
默认、idle arm 默认或显式 no-start 清零。失败候选回放必须命中，补上祖先默认的正控必须
通过；一般状态机和无法识别的控制流仍交给行为验证。

紧接着的冻结重跑暴露了边界运算符组合缺口：候选用
`attempts_used <= (max_retries + 1)`，在 R=0 时多发一次；旧门禁一见 `+1` 就判安全，没有区分
严格 `< 1+R` 与非严格 `<= 1+R`。同一候选还绕过了题面明确的单一 `max_retries` 锁存，因为
旧 `retry_latched_limits` 只接受“both limits”触发短语。当前门禁把 `used <= R`、`used < R+1`
和 `used < 1+R` 作为三种合法窄形状，拒绝 `used <= 1+R`；limit 门按题面实际点名的一项或
两项运行。新增负控复现多一次和实时输入，既有合法三式保持正控。

详细规则：[checks.md](../../skill/rtl-static-check/references/checks.md)、[handoff.md](../../skill/rtl-static-check/references/handoff.md)。

## 2026-10-05：文本检查只读取实际代码

参照 [ROSS RTL lint 对注释误读的说明](https://github.com/Xilinx/ross-ai-assistant/blob/2cdc9eef1b6b5b17fa45f5e4d468e5483a1c92de/skills/vivado-rtl-lint/SKILL.md)，在本地复现并修正了相邻的文本边界问题：字符串里的 `$fopen` 会触发外部操作拒绝，字符串里的模块声明会冒充实际顶层，字符串里的 `module/endmodule` 还会影响候选完整性计数。

`agent.tools.rtl.code_tokens` 为已有关键字检查生成等长视图，遮去注释、字符串和转义标识符，保留换行与位置。源码支持、接口和模块完整性检查复用这一实现；归档、模型修复与 Vivado 仍收到原始源码。自测结构检查也使用该视图，DUT 实例、结束调用、比较和 watchdog 不能仅由消息字符串提供；成功消息标记仍单独读取含字符串的文本。

该改动沿用原来的静态门禁、修复预算及自测配置，不增加模型调用、工具阶段或依赖。文本检查仍不负责宏展开、完整语法与功能证明。`tests/unit/test_rtl_lexical.py` 覆盖文本边界，`test_runtime.py` 检查合法消息不消耗修复轮次、缺失顶层不进入工具；均使用假模型和验证器。

验证命令：

```powershell
python -X utf8 -B -m unittest tests.unit.test_rtl_lexical tests.unit.test_agent_tools tests.unit.test_selftest tests.unit.test_runtime.RuntimeTests tests.unit.test_runtime_skills tests.unit.test_routing
```

144 项全部通过（12.103 秒）；另有 28 篇指南链接检查、95 个模块依赖边界检查通过。完整 `scripts.closeout run` 执行 335 项，仍报告 9 个失败、8 个错误、17 个跳过，涉及 15 个失败测试方法。用修改前源码的临时副本对照，14 个方法仍失败；剩余 HTTP 方法在旧版和新版单独重跑均通过，暂按间歇问题保留证据。失败主要涉及 Windows 命令/路径、换行符和既有默认 Skill 开关差异；全量回归及故障审计未通过，不能以定向检查代替。未启动真实模型或 Vivado，本轮没有题集得分或实际耗时收益结论。

## 2026-10-05：接口差异进入现有修复路由

原来的检查会把等宽但下标相反、signed 属性不同的显式接口判为通过。现在这些已知差异返回 candidate-owned failed，沿用 `static_check → error_memory_retrieval → candidate_repair → static_check`；Skill 关闭时直接进入修复。未知语法和预算耗尽继续结束候选检查，不盲目交给 DUT-only Vivado 推断公开接口。

下游 `agent/tools/vivado/candidate.py` 的外部依赖检查也改为读取同一代码视图，避免前置静态检查已通过、随后又因注释或字符串里的 `$readmemh` / `` `include `` 被停止。真实文件操作仍被拦住。

新增 `test_rtl_interface.py` 覆盖类型、范围、继承与保守边界；运行时测试验证开启/关闭 Skill 时，错误接口都先修复，只有修正版交给验证器。候选工具测试验证依赖名称的文本提及和真实调用走不同分支。测试使用假模型与工具结果。

最终定向验证命令（Windows 子进程统一使用 UTF-8）：

```powershell
$env:PYTHONUTF8 = "1"
python -X utf8 -B -m unittest tests.unit.test_rtl_interface tests.unit.test_rtl_lexical tests.unit.test_agent_tools tests.unit.test_selftest tests.unit.test_runtime.RuntimeTests tests.unit.test_runtime_skills tests.unit.test_routing
```

157 项通过（12.817 秒），28 篇指南无坏链，96 个模块无边界或循环依赖错误。全量 `scripts.closeout run` 执行 348 项，9 个失败、7 个错误、17 个跳过；故障审计仍有待处理记录。原有 Windows 命令/换行和默认开关差异未在本轮修改，额外出现的 HTTP 路径测试在改动前临时副本同样复现 `WinError 10053`。全量回归仍未通过。本轮未调用真实模型或 Vivado，未测量题集得分。

## 参考资料

下表保留前期整理采用的资料和方法，便于队友回看。

| 资料 | 采用的内容 |
| --- | --- |
| [AMD ROSS Vivado RTL Lint](https://github.com/Xilinx/ross-ai-assistant/blob/main/skills/vivado-rtl-lint/SKILL.md) | 诊断对应实际报告、规则编号、源码位置；主文件链接详细参考 |
| [Verible lint 文档](https://chipsalliance.github.io/verible/verilog_lint.html) | 区分语法检查与可配置风格规则 |
| [Verilator 诊断文档](https://verilator.org/guide/latest/warnings.html) | 位宽、驱动、缺失模块等诊断需要结合上下文；保留代码和位置 |
| [AMD UG901 2026.1：Latches](https://docs.amd.com/r/en-US/ug901-vivado-synthesis/Latches) | 锁存器报告需要确认设计是否有意使用存储行为 |
