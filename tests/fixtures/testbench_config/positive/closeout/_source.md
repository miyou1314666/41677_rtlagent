# closeout 正例夹具来源与校验值（T04 收尾新增）

这些配置覆盖 T04 收尾新增的六类状态组件（`bcd_counter/gray_counter/fsm/timer/memory/shift_register`）。
全部为**人工撰写的合成题面**（`provenance.synthetic: true`，不属 VerilogEval 题集），
由 `~/fodex-task-artifacts/testbench-library/t04-closeout/build_fixtures.py` 生成并逐份
通过生产 T03 校验器（85 条规则，构建时断言）。

预期值来源：各组件的逐拍表先于实现手推，冻结在
`tests/unit/test_testbench_evaluate_closeout.py` 的判别测试注释中；oracle JSON 是这些
手推表的转录，**不是**求值器输出。语义缺口按 `PROPOSALS-C2.md` 的推荐读法定义；
评审否决任一读法时同步修订实现、用例与对应 oracle。

| 配置 | 组件 | 覆盖要点 | 题面 SHA-256（prompt_text） |
| --- | --- | --- | --- |
| `bcd_counter.json` | bcd_counter | 十进制 +50 级联、MSD 边界 carry 瞬态、打包 BCD | 见配置 `provenance.prompt_text_sha256` |
| `gray_counter.json` | gray_counter | 二进制内部计数、Gray 输出编码、复位作用于二进制 | 同上 |
| `fsm.json` | fsm | 编码状态机、else hold、of transition 输出（目标状态定位）、enable 恒 1 | 同上 |
| `timer.json` | timer | down 计数、done 脉宽 2、on_done reload、busy | 同上 |
| `memory.json` | memory | 1r1w 同步寄存读（read_latency=1/committed）的 read_first 冲突、ren=0 保持、复位不清阵列；真实 DUT 验收不覆盖边沿之间的组合读 | 同上 |
| `shift_register.json` | shift_register | 4 位串行左移、边界移出值；独立手算 01/12/23/34/45 | 同上 |

P-C2c 已在独立复核裁决，移位夹具由源码树外 t05/review/build_shift_fixture.py 生成。
BCD 原新 oracle 错把 initial=03 当成有效异步复位后的起点，已按题面 reset=00 手推
更正为 50/00/50/00；这不是六份既有 T02 oracle 的修改。BCD/Gray 合成题面补明
原配置已存在的 en 端口与使能行为，哈希及引文重新生成，原文件与错误证据保留在 t05/review/。

Memory 合成夹具原称组合 prior 读，实际手写 DUT 为同步读；独立复核已改为同步
读配置及相应题面，引文与哈希重算，六个独立数值预期不变。原夹具保留在外部
t05/review/before/memory-latency/，不以同数值采样冒充组合读验证。
