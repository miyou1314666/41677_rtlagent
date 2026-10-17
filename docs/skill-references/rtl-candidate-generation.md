# 初版代码生成

对应 skill：[`rtl-candidate-generation`](../../skill/rtl-candidate-generation/SKILL.md)。[返回流程总览](workflow.md)。

## 做什么

根据原题、拆题结果和选中的设计经验，生成第一版完整 RTL。

## 前后怎么接

prompt + ProblemDefinition + DesignGuidance → CandidateAttempt（候选记录）→ 静态检查。

- 将需求落实到输出表达式、寄存器和更新条件，核对功能覆盖。
- 重点检查同沿更新、控制优先级、终值脉冲、位宽符号和参数边界。
- 模型返回一个完整代码围栏，DUT 与辅助模块一起保存为 `candidate.sv`。
- 程序负责提取代码、计算哈希、去重和归档。

## 当前实现与接入待办

代码入口：[runtime.py](../../agent/solver/runtime.py)、[runtime_skills.py](../../agent/context/runtime_skills.py)。以下状态依据 2026-10-12 的代码核对。

- `prompts.py` 已组装原题、接口、按调用生成的问题差量、经验和主 Skill 的常驻
  `Model Instructions`（`core`），并按肯定的题目特征选择至多两个专项包；完整 Skill 文件哈希保留在
  调用归档，维护段不进入模型。
- `examples/mod10_pulse` 固定结构样例的当前 `core` 为 1791 字符；本题命中并注入
  `counter` 与 `arithmetic_signedness`，条件片段为 2041 字符。统一为生成/修复、
  Skill 开/关共用的 689 字符基础策略后，当前完整生成上下文为 5574 字符。测量保存在
  `tests/fixtures/model_skill_projection.json`，保持原有 8000 字符
  回归上限。这是字符测量，真实 token、耗时和正确率需另行对照评测。
- 常驻段保留实测定位的电平/边沿事件、`1+R` 重试边界和序列负例；只在明确
  纯组合题中由保守投影器整段省略。组合专项包另保留“修改临时量不会追溯重算早先表达式”的顺序约束。
- 系统/阶段规则、原题与显式接口构成可复用前缀；归档只记录其哈希和大小。
  该指纹用于检测结构重复，真实缓存命中仍只信任模型服务的用量字段。
- 2026-10-09 已把交接参考改为当前归档字段 `basis.guidance_ids`，并明确只有成功
  提取、去重和归档后才存在 `CandidateAttempt`；模型失败等停止结果保留在调用/事件和
  solve stop reason 中，不再虚构一份当前不会写出的 typed attempt。
- 模型用量和 finish_reason 在调用记录中；归档 generation 保存 model_name、model_version、parameters、prompt。
- 失败状态需要对应 runtime 的实际停止原因。

详细规则：[guidance.md](../../skill/rtl-candidate-generation/references/guidance.md)、[handoff.md](../../skill/rtl-candidate-generation/references/handoff.md)。

## 2026-10-04：依据两批实测补强

复核 set01 的 9B、Skill v1 开启数据中全部 30 个最终失败，以及 set02 的 27B、Skill 关闭数据中全部 4 个非满分和 16 个修复成功归档。两个模型与题集不同，用它们定位错误类型；Skill 收益需同模型、同题集对照。

| 归档证据 | 模型段中的改动 |
| --- | --- |
| 9B 的 26 个功能失败中，13 个以数值范围/符号/算术为主因；27B 的 3 个功能失败为公式或负数幅值错误 | 对照原公式，推导中间范围，在需要完整结果时先扩展；保留题意要求的中间回绕，区分模运算、饱和、截断与符号编码 |
| 9B 有 7 个以旧状态、新状态或控制优先级为主因的功能失败 | 明确输出引用更新前值还是本次运算结果，逐沿检查阈值、保持、复位与脉冲 |
| 9B 有 6 个以条件、位映射或递推方向为主因的功能失败 | 回查真值行、位索引和拼接方向，区分有效信号与有效编号 0 |
| 27B 的 16 个有效第二轮成功任务均先遇到过程赋值目标类型或 ANSI 端口重复声明问题 | 在初版中明确过程输出变量、单次 ANSI 声明和显式 net 接口的合法驱动方式 |

9B 的这些功能失败在内部只经过编译、展开、综合，最终独立测试才发现行为错误。因此本次加强生成前的语义检查；没有把隐藏评测的参考代码或测试台加入 Agent。27B 另有 1 个仿真通过、综合未通过的非满分样本，日志尚不能确定根因，未据此加入猜测性规则。

ROSS 参考固定为提交 `2cdc9eef1b6b5b17fa45f5e4d468e5483a1c92de`：采用
[RTL lint 的逐位赋值与符号检查思路](https://github.com/Xilinx/ross-ai-assistant/blob/2cdc9eef1b6b5b17fa45f5e4d468e5483a1c92de/skills/vivado-rtl-lint/violation-handlers.md)，
结合本地失败转成简短检查指令。具体算术、端口和时序规则的依据是上述归档。
修改端口位宽、钳制参数、统一边沿等动作必须由题意允许，不能作为通用修复。

目标器件、时钟仍由现有验证配置负责；模型段只要求保留题面及输入中给出的约束，不假定模型已接收宿主默认值。当前两条 Vivado 路径的时钟差异仍见[流程说明](workflow.md)。

后续效果对照固定模型、题目、采样参数、自测模式、工具配置与每题预算，只替换生成/修复 Skill。分别记录首版可编译率、首版/最终独立得分、修复轮数、模型及工具耗时、token；同时复测旧错题和未用于提炼规则的题目。API/环境失败单列，已经修复成功的题保留为成功。新规则的解题收益尚未测量。

## 2026-10-05：组合计算的顺序与驱动归属

9B 归档中，一个最终未交付候选对同一 `remainder` 写了五条连续赋值，试图把它们当作前后相继的计算；另一个成功修复样本先对每级进位重复赋值并自引用，最终合并为每级一个条件表达式后通过独立检查。后者属于 Agent 内部修复成功。

生成模型段据此要求：链式组合计算使用不同中间信号，或在一个组合过程内按顺序阻塞赋值；逐位检查驱动是否重叠。对应 ROSS `ASSIGN-7` 的驱动范围检查，但保留题目明确要求的解析 net 行为，不通过添加寄存器、改位范围或改变延迟来消除报错。这条要求直接进入模型上下文；本页与链接参考只供维护者查阅。

## 2026-10-05：饱和加减专项

将原来的饱和提醒细化为条件性步骤：题目明确要求饱和时，按完整范围计算本次
运算结果，用宽度和符号匹配的规定上下界比较，先夹取再赋回输出。保留回绕/
模运算模式、复位、保持和优先级。重点针对先截断再判断、检查旧状态以及混合
符号造成的错误。公开端口、目标器件和时钟约束沿用原输入。

这段手写生成策略已并入 `arithmetic_signedness` 专项包，只在题目肯定要求相关算术
运算时注入；维护参考提供独立数值边界例子。它没有创建新的 promoted 经验，也没有复用某道题的答案。
生成效果仍需同模型、同题集、同配置实测验证。

## 2026-10-09：常驻段精简与条件注入

常驻 `core` 保留原题/接口权威、完整语义、基本 RTL 纪律和单一完整 RTL 围栏合同。
其余规则合并为 combinational、sequential、arithmetic_signedness、counter、
packing_mapping、memory_parameter、latch、fsm_handshake 八个包；宿主根据
`ProblemDefinition.retrieval_features` 排序并最多选择两个，不再每题发送全部规则。
其中宽泛的 `counter` 和 `memory` 只供检索，分别由高置信度的 `counter_rollover`
和 `memory_parameter` 触发专项包。
否定描述不会触发包；入选包 ID 与条件片段哈希进入 `context_manifest`，完整 Skill 哈希
仍覆盖全部规则。

## 2026-10-09：同步与异步复位语义补强

一次同模型、同题目、只切换 Skill 的单样本开发测试中，Skill-on 候选把题面明确要求的
低有效同步复位写成了 `posedge clk or negedge rst_n`，而 Skill-off 候选保留了仅时钟
边沿触发。该样本只用于定位规则缺口，不代表题集收益。进一步检查模型上下文发现，题目
同时命中算术和计数器专项包，受“两包上限”约束，`sequential` 包虽匹配但没有注入；
因此仅扩写该条件包不能覆盖原失败。

当前常驻 `core` 用最短合同固定不可缺省的边界：同步复位只在时钟事件控制的过程内判断，
不得添加复位边沿；异步复位只添加题面指定且极性匹配的断言边沿；不得从信号名或常见模板
推断异步复位，也不得为无复位题目新增复位。`sequential` 专项包进一步说明高/低有效映射、
沿间行为、所有受复位状态/输出的赋值，以及 reset、load、enable 的优先级。生成和修复继续
复用同一条件包，没有在 repair Skill 复制规则，也没有改变两包上限或外部接口。

回归同时覆盖“sequential 已匹配但被两个更具体包挤出”的上下文，确认核心复位合同仍进入
模型；另行检查专项包包含四种同步/异步及高/低有效边界。固定投影测量随 Skill 内容更新，
仍保持 8000 字符上限。上述检查证明规则投影和路由生效，不证明模型一定遵守，也不替代
Vivado 编译、参考仿真或正式题集对照。

## 2026-10-10：1 到 0 终值脉冲补强

同模型、同题目、单轮 Skill 对照的倒计数器候选在 Skill off/on 两组都把每次正数
递减写成 `done_pulse = 1`；Skill-on 调用记录证明 counter 包已经注入，因此问题是
模型未把抽象边界说明落实到赋值条件。counter 包现在给出更新前值模板
`done_pulse <= (count == 1)`，并要求返回前检查旧计数 2、1、0 分别得到 0、1、0。
该规则仍须按题面调整名称和控制优先级，不把所有计数器强制成此行为。

## 2026-10-12：四类失败的修复回归与撤回

一次 12 题、同模型同参数、只切换 Skill 的本地对照中，原 Skill-on 的五深度存储器、
单项 ready/valid 缓冲器、可重叠 1011 检测器、重试控制器分别得到 80、55、45、85 分，
合计 265/400；完整题集为 1065/1200、8 道满分。以上均为源码审计得到的
`本地 Rubric 分（非官方）`，本机没有可用 Vivado，因此没有编译、仿真、综合或官方评测证据。

失败分别来自：写分支压制读操作且没有同址写优先旁路；消费优先导致同沿已接受的替换数据
丢失；完整匹配态造成脉冲晚一拍并破坏重叠前缀；低有效同步复位被套用成异步复位模板。
调用归档证明存储器和缓冲器已获得对应专项包，序列和重试规则也进入了常驻段，因而不是
Skill 未加载或路由遗漏。

第一次提示词修复把常驻段由 1791 扩至 2179 字符并加入更具体模板。严格冻结复测确认除
Skill 版本外控制项不变，但全题集降至 895/1200、6 道满分，四道目标题降至 180/400。
存储器仍未产生旁路，缓冲器仍采用影子槽与消费优先，序列检测仍保留完整匹配态，重试控制器
又出现不可达工作态、多重驱动和未驱动输出；倒计数器与锁存器也发生非目标回归。

后续最小提示与专项路由实验同样没有让四个候选同时满足要求。归档响应显示模型即使收到了
“禁止影子槽”“禁止完整匹配态”“单一时序 owner”等明确规则，仍会返回相反结构。当前
`max_rounds=1`，宿主静态门只检查源码支持与接口，且 Vivado 不可用，所以错误候选没有独立
行为证据进入修复轮。这说明降分来自单次生成分布漂移和缺少验证反馈，不是评分脚本异常。

为避免保留已知回归，所有尚未通过效果验收的运行时 Skill、特征路由及其投影测试已撤回，
恢复到上述留档 1065/1200 对应的 Skill 文件哈希与 1791/5574 字符投影基线；12 题脚本和
失败归档保留。该动作恢复已验证基线，不宣称四道题已经修好。若继续提升，应在既有验证边界
接入独立行为 oracle/可用仿真器并开放有界修复轮，再用新的冻结 off/on 对照验收；不应继续
把更多题型模板堆入常驻提示词。

## 2026-10-12：四道题第二阶段优化

用户授权继续优化后，常驻 `core` 保持 1791 字符，不再扩大所有题都会收到的提示。
五深度存储器和单项 ready/valid 缓冲器改为强化条件包；可重叠序列检测与重试控制器
各有一个新条件包。四类专项包在最多两包的选择结果中排到通用组合/时序包之后，使最相关
规则靠近题面，同时不改变无关题型的包顺序。

规则按可迁移语义编写：存储器把写入和每拍读出分开并给出同址旁路方程；单项缓冲器用
`in_ready = !out_valid || out_ready` 驱动一个槽位的原地替换；序列检测器用最近 L-1 个已接受
比特与当前比特组成窗口比较并保留重叠后缀；重试控制器固定单一时序 owner、事件优先级和
恰好 `1+R` 次尝试边界。没有写入四道题的模块答案或参考 RTL。

后续冻结回放表明 Qwen3-14B 即使收到文字版单槽规则，仍会反复生成 consume-first 模板；
因此缓冲器条件包补充了与端口名无关的最小单槽代码骨架，明确公开 `out_valid/out_data`
就是唯一槽位，不再保留冗余 valid/data 镜像。该骨架仍需按题面适配复位和载荷宽度。

宿主同时只对可由源码直接证明的五类错误给出静态失败反馈，沿现有修复轮重新生成并重新
检查；序列重叠功能仍不能由该文本门禁证明。评测脚本增加 `target-4` 题集和显式
`MaxRounds`，用冻结的同题、同模型、同参数 off/on 对照验收。本节描述实现范围，最终收益
以留档实测报告为准。

最近一轮已完成的四题密封对照使用 `Qwen/Qwen3-14B`、temperature 0、thinking off 和最多
三轮修复。按生成前冻结的源码 Rubric，Skill-off 为 260/400，Skill-on 为 330/400，提升
70 分；其中 on 的存储器与 1011 检测均为 100 分，缓冲器 55 分，重试控制器 75 分。后两题
仍分别存在公开 valid/data 复制旧内部槽的一拍滞后，以及公开 `attempts_used` 未在 start 时
同步初始化。随后加入的精确门禁已在该归档上命中
`FODEX-STATIC-ELASTIC-MIRROR-001` 和 `FODEX-STATIC-RETRY-COUNT-MIRROR-001`，并接入既有
修复轮；因为这些门禁晚于本轮生成，330/400 不能当作最终门禁版本的得分。本机仍无 Vivado
2026.1，以上均为 `本地 Rubric 分（非官方）`，临时 Icarus 编译仅作补充证据。

### 1011 序列专项再优化

后续 12 题冻结复测中，Skill-on t10 虽收到 `sequence_detector` 包，仍把模式外形当作
状态编码：`4'b1001` 是唯一拉高 `match_pulse` 的 case 项，却没有任何赋值能进入该状态，
因此完整 `1011` 在 T10.5 漏报。问题不是特征识别或包路由，而是文字版窗口规则未被模型落实。

序列包现在给出完整的 accepted-history 模块：只在 `en` 接受时，用旧三位历史与当前位比较
`1011`，随后移入当前位；停顿只清脉冲，复位清历史，并明确禁止把三位窗口扩成四位枚举链。
它同时明确“state”一词不等于必须使用 FSM，并给出四个正确前缀含义与 `101` 的两条后缀转移。
宿主窄门禁拒绝可证明不可达的字面匹配 case，也拒绝“历史已经等于完整模式后才拉高脉冲”的
晚一拍形状，不把一般重叠答案硬编码成文本判分。效果仍须由冻结 off/on 实测和独立 Icarus
oracle 验收。

### ready/valid 专项再优化

归档调用证明 t09 已收到精确单槽骨架，但模型仍生成 `buffer_valid/buffer_data` 与
`out_valid/out_data` 两套寄存器。第一轮静态反馈只指出 ready 依赖内部 valid，修复响应仅把
ready 方程改为使用 `out_valid`，继续用非阻塞赋值把旧内部槽复制到公开输出，因而捕获和同拍
替换仍晚一拍。该失败不是条件包漏载，而是反馈只覆盖了症状的一部分。

当前把单槽规则从宽泛的 `fsm_handshake` 拆为独立 `elastic_buffer` 包；单槽题选择通用握手包
后再选择该专项包，使公开输出作为唯一槽位的骨架位于条件上下文末尾。条件包总数为十二，
常驻 core 与“最多两包”边界不变。`elastic_consume_first` 同时检查 valid 和 data 的非阻塞镜像，
一次反馈列出所有已证明的一拍滞后并给出同一个直接公开槽修复骨架，避免模型只修 ready 公式。

### 双入口 FIFO 与终止等待计数补强

新题集中，双入口 FIFO 只选中 memory/handshake 通用包，模型把异步复位拆成单独写进程，
三轮修复仍保留多过程 owner；超时重试候选虽消除了混合驱动，却在达到重试上限时没有按
R6 清零 `wait_count`。因此新增只由明确 `two-entry FIFO` 触发的结构包：公开 ready/valid/data
从 `level` 与当前握手组合导出，单一时序 owner 用 `{push,pop}` 覆盖入队、出队、一级替换和
满队列替换，并明确 `2'd2`，避免把十进制二误写成截断的 `2'h10`。固定 FIFO 不再仅凭名称
选中同步 memory 读写包；精确双入口题选择 handshake + two-entry FIFO 两包。

重试包同时收窄“保留计数”为仅保留题面明确要求的 `attempts_used`，不得把它扩展到
`wait_count`；每个终止分支按原题赋值，明确 failed-bound 清零不能继承先前等待值。该规则
仍不注入题目答案，最终效果必须由冻结 off/on 题集与独立 oracle 验收。

第一轮冻结复测证明“选中专项包”本身仍不足以约束 14B 模型：双入口候选注册了
`in_ready` 且未区分 level 1/2 的同时传输；重试候选继续使用 `state/current_*` 影子，并在
修复时把既有 ANSI 输出重新声明。专项包现给出 level 1/2 的直接更新形状，并明确 ready
不能使用 `<=`；重试包禁止 `state_t/current_*` 和尾部镜像赋值，修复常驻段用一条短规则
说明 ANSI output logic 已是变量。对应错误仍由独立窄门禁捕获，避免把整份参考答案或
测试台注入模型上下文。

第二轮生成再次表明模型会把公开 `level` 换成未连接的 `level_int`，并绕过已给出的
`push/pop` 骨架，直接用 `in_valid && out_ready` 判定“同时传输”。双入口包因此进一步要求
公开 level 本身就是唯一占用寄存器，显式定义两个完整握手事件且只对 `{push,pop}` 分支；
这同时覆盖空队列下游 ready 不能制造 pop、满队列输入 valid 不能在未 ready 时制造 push。

第三轮修复虽采用了正确 push/pop 方程，却把方程放在时序块内的局部声明初始化中。
双入口包现明确要求模块级事件声明，并用连续赋值或 `always_comb` 每周期求值；禁止把
`logic push = ...` 当作过程内逐拍赋值。该修订不改变 FIFO 数据所有权或公开接口。

第四轮还出现了不含任何 retry 路径、且直接使用实时 `timeout_limit` 的重试候选。重试包现把
“accepted start latches both limits”写成两个具名输入的强约束，忙期只准使用保存值；失败响应
或超时在 used attempts 未到保存上限时必须同沿加一并发 attempt pulse，不能统一直接 done。

第五轮 FIFO 候选表明模型仍会在三个转移分支间调换 head/tail。双入口包因此列出三条不可
互换的数据移动：empty push→head、full pop→head=tail、full simultaneous→head=tail 且
tail=input；它们仍是通用两元素队列不变量，而非测试向量或某道题的完整答案。

第六轮重试候选在其余路径正确时仍忘记新 start 清除保留成功位。重试包现在把
`success_out <= 0` 写进 accepted-start 的直接动作列表，与 reset/failed/cancel 的清零分开。

第七轮修复还把 cancel/response/timeout 放到 busy 判断之外，并让 timeout 无条件 done。重试包
现再次明确非复位外层必须先分 `!busy`，忙期事件只能在其 else arm；timeout 与 failed response
共用相同的 retry-versus-bound 决策，禁止每次 timeout 直接完成。

### 2026-10-13：t11 已用次数语义修复

新一轮冻结十二题复测中，t11 Skill-on 首轮和修复轮都把内部 `attempts_used_int` 初始化为
`max_retries + 1`，即“总允许次数”，而题面公开 `attempts_used` 的语义是“已经发出的次数”。
运行归档证明 sequential 与 retry_controller 两个专项包均已注入；静态门也准确返回
`FODEX-STATIC-RETRY-COUNT-INIT-001`，但模型只改写了表达式外形，未把 accepted start 的值改为
一，也未移除公开状态镜像。因此失分不是路由遗漏或判题器异常，而是通用 used-from-zero 表述与
公开 used-attempt 语义不够明确，且专项包缺少可直接落实的同一状态链。

当前常驻规则明确区分公开“已发出次数”和私有“已消耗重试数”；retry_controller 专项包把
accepted start 的 `attempts_used <= 1`、同沿锁存 `max_retries`、失败时比较并递增同一个公开计数
写成连续骨架，并明确禁止把 `1+R` 总额度赋给公开计数。R=0 首次失败必须以计数一结束，R=1
首次失败只发出一次重试并把计数变成二。生成和修复继续复用同一专项包；solver、静态门、
题目接口和外部运行合同均未改变。最终效果以修订后的 t11 冻结 off/on 独立对照为准。

### 2026-10-13：t11 事件脉冲默认清零补强

修复已用次数语义后的首次独立重跑中，Skill-on 候选已经正确实现 `1+R` 边界并可通过
Icarus 编译，但把 `attempt_pulse <= 0` 与 `done_pulse <= 0` 仅放在 busy 分支。完成事务的
边沿把 `done_pulse` 置一并清除 busy；下一拍进入 idle 且 `start=0` 时没有任何赋值，因而
`done_pulse` 保持为一，冻结 oracle 在该拍首先失败。

retry_controller 包现把两条默认清零写成非复位 arm 的首要字面骨架，并明确必须先清脉冲、
再分 idle/busy；生成与修复阶段会复用这一个条件包，避免在常驻 repair 指令再复制规则。该
改动不改变状态所有权、接口或重试边界，只补齐题面 R3 的单周期事件生命周期。对应窄静态门
负责在模型仍遗漏时触发既有修复轮，最终有效性仍由重新冻结的 off/on 对照及独立行为 oracle
验证。

### 2026-10-13：t11 边界操作符与单 limit 锁存补强

下一次冻结重跑已正确默认清零脉冲，却把重试条件写成
`attempts_used <= (max_retries + 1)` 并直接读取输入。由于 used 从一开始，`<= 1+R` 在 R=0
时仍允许第二次 attempt；合法等价式应为 `used <= latched_R` 或 `used < 1+latched_R`。首轮候选
曾引用未声明的保存值，修复轮为消除声明错误又退回实时输入，说明仅给更新片段不足以稳定保留
limit 状态。

retry_controller 条件包现直接给出匹配输入宽度的 `max_retries_latched` 声明，说明它是沿触发
寄存状态而非禁止的电平敏感 latch，并并列列出两个合法谓词、禁止 `<= 1+R`。窄静态门同时
区分 `<`/`<=` 与是否已加一，并让明确命名的单 limit 锁存要求也能触发，仍不把任意表达式
等价或完整功能验证冒充文本证明。

## 参考资料

下表保留前期整理采用的资料和方法，便于队友回看。

| 资料 | 采用的内容 |
| --- | --- |
| [rtl-skills vdesign](https://github.com/phamcuong21478/rtl-skills/blob/main/skills/vdesign/SKILL.md) | 保持接口、明确存储与时序、按行为选择结构 |
| [rtl-skills vfill](https://github.com/phamcuong21478/rtl-skills/blob/main/skills/vfill/SKILL.md) | 按设计要求完成实现 |
| [lowRISC Verilog Coding Style](https://github.com/lowRISC/style-guides/blob/master/VerilogCodingStyle.md) | 组合与时序赋值、明确优先级、位宽和符号处理 |
| [AMD ROSS Vivado RTL Lint](https://github.com/Xilinx/ross-ai-assistant/blob/main/skills/vivado-rtl-lint/SKILL.md) | 主指令与细节参考分开，工具结论对应实际报告 |
| [NVIDIA VerilogEval sv-generate](https://github.com/NVlabs/verilog-eval/blob/main/scripts/sv-generate) | 区分 spec-to-RTL 和代码补全，关注完整代码及组合逻辑写法 |
| [AMD UG901 2026.1 SystemVerilog Support](https://docs.amd.com/r/en-US/ug901-vivado-synthesis/SystemVerilog-Support) | 综合语言支持的官方依据 |
