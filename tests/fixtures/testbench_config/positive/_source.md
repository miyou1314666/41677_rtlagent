# 正例夹具来源与校验值

这些文件是 T03 校验器的正规测试输入（评审 2026-10-04 定案：必要题面入 `tests/fixtures/`）。
测试只读本目录，不访问 `/mnt/d` 或任务证据目录。参考 RTL、参考测试台、`_meta` 与生成脚本一律不复制。

| 配置 | 配置 SHA-256 | 题面文件 | 题面来源 | 题面 SHA-256 | 字节 |
| --- | --- | --- | --- | --- | --- |
| `ex1_combinational_lut_Prob001.json` | `025453d733da71d2…` | `prompts/ex1_prompt.txt` | `/mnt/d/AMD/题集/VerilogEval_10_Sets_20261003/VerilogEval_10_Sets_20261003/set_01/Prob001_boolean_network_v01_prompt.txt` | `2199a4dc5116dd8a…` | 664 |
| `ex2_two_stage_register_synthetic.json` | `12091a131c11d1cb…` | `prompts/ex2_prompt.txt` | `/home/yl/fodex-task-artifacts/testbench-library/t02/traces/ex2_design_note.md` | `7bfc83474f8f8a75…` | 2640 |
| `ex3_counter_Prob076.json` | `d170eb695c4863c9…` | `prompts/ex3_prompt.txt` | `/mnt/d/AMD/题集/VerilogEval_10_Sets_20261003/VerilogEval_10_Sets_20261003/set_01/Prob076_bounded_bidirectional_counter_wrap256_binary_v01_prompt.txt` | `eccdf94762ba65cc…` | 1195 |
| `ex4_queue_Prob115.json` | `4a3e08f96d634d04…` | `prompts/ex4_prompt.txt` | `/mnt/d/AMD/题集/VerilogEval_10_Sets_20261003/VerilogEval_10_Sets_20261003/set_01/Prob115_four_word_queue_with_overflow_policy_reject_newest_binary_v01_prompt.txt` | `48e57630d2991583…` | 1496 |
| `ex5_event_timer_Prob085.json` | `ecc8d871df51ff37…` | `prompts/ex5_prompt.txt` | `/mnt/d/AMD/题集/VerilogEval_10_Sets_20261003/VerilogEval_10_Sets_20261003/set_01/Prob085_retriggerable_pulse_timer_restart_binary_v01_prompt.txt` | `8fa64e2f18da25f7…` | 1386 |
| `ex6_generic_entry_no_dataset.json` | `8d5f55f9eb974ce9…` | `prompts/ex6_prompt.txt` | `/home/yl/fodex-task-artifacts/testbench-library/t02/examples/ex6_prompt_text.txt` | `2bcc1cd2fa914a93…` | 682 |

每份题面的 `prompt_text_sha256` 与对应配置内记录逐字节相符（构建时断言）。
配置副本与 `t02/examples/` 逐字节一致；`clocking` 等字段未作任何修改。
