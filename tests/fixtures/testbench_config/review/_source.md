# 独立评审探针夹具

这些输入来自 `~/fodex-task-artifacts/testbench-library/t03/review/`（Codex 主评审与
三个独立测试代理的定向反例），逐字节复制进仓库，作为 T03 的永久回归测试输入。
它们不是题集随机采样，不用于推算准确率或 Agent 收益。

| 探针 | 来源 | 配置 SHA-256 | 题面 SHA-256 | 期望 |
| --- | --- | --- | --- | --- |
| `control_valid_fsm_else` | review/temporal | `15facc60df04…` | `1f21158ba25f…` | passed |
| `wildcard_conditional_incomplete` | review/temporal | `0120536dd05e…` | `1f21158ba25f…` | unknown / R-VAL-FSM-FULL |
| `false_transitions_incomplete` | review/temporal | `f6c16e535b7a…` | `1f21158ba25f…` | unknown / R-VAL-FSM-FULL |
| `complementary_flags_total` | review/temporal | `72f017a6feed…` | `1f21158ba25f…` | passed |
| `compare_partition_total` | review/temporal | `acd2c9c31dfa…` | `1f21158ba25f…` | passed |
| `fsm_unknown_condition_net` | review/temporal | `192b3804917a…` | `1f21158ba25f…` | unknown / R-VAL-006 |
| `fsm_unknown_condition_constant` | review/temporal | `2e40a8b95688…` | `1f21158ba25f…` | unknown / R-VAL-006 |
| `fsm_reads_dut_output` | review/temporal | `08364b96cbea…` | `1f21158ba25f…` | unknown / R-VAL-CONN-004 |
| `fsm_indirect_self_committed` | review/temporal | `33ee3355f249…` | `1f21158ba25f…` | unknown / R-VAL-FSM-WHEN,R-VAL-STATE-CYCLE |
| `control_direct_input_cycle` | review/temporal | `fe174f3df645…` | `1f21158ba25f…` | unknown / R-VAL-STATE-CYCLE |
| `sparse_encoding_width3` | review/temporal | `fe128afc9fd5…` | `1f21158ba25f…` | passed |
| `sparse_encoding_width1` | review/temporal | `493e8bf86e1e…` | `1f21158ba25f…` | unknown / R-VAL-CONN-002 |
| `counter_step_self_committed` | review/temporal | `03fecf2078f1…` | `dd0fed4ad378…` | unknown / R-VAL-STATE-CYCLE |
| `initialized_before_delayed_check` | review/temporal | `4d5811e063d9…` | `6277570f9184…` | passed |
| `duplicate_transition_priorities` | review/temporal | `b7752846816e…` | `1f21158ba25f…` | unknown |
| `baseline-ex1` | review/root | `2a7e8f1fe0a4…` | `2199a4dc5116…` | passed |
| `sequence-value-overflows-3-bit-port` | review/root | `f1cd7855b647…` | `2199a4dc5116…` | unknown |
| `inherited-reset-overflows-8-bit-state` | review/root | `6fd85da819ab…` | `7bfc83474f8f…` | unknown |
| `free-message-is-not-a-backend` | review/root | `c0875a3871b8…` | `2199a4dc5116…` | passed |
| `same-id-in-distinct-namespaces` | review/root | `8a4b05e478df…` | `2199a4dc5116…` | passed |
| `disjoint-reset-pulses-reverse-order` | review/root | `3aaeb74bf579…` | `7bfc83474f8f…` | passed |
| `missing-lut-input-a` | review/root | `d27fb61abd1b…` | `2199a4dc5116…` | unknown |
| `scalar-component` | review/regression | `5e7d419cd8c1…` | `2199a4dc5116…` | unknown |
| `unknown-key-slash` | review/regression | `ba96629b1797…` | `2199a4dc5116…` | unknown |
| `numeric-map-key` | review/regression | `ad55eaeff675…` | `2199a4dc5116…` | unknown |
| `non-discriminator-union` | review/regression | `d94f0c1938e4…` | `7bfc83474f8f…` | unknown |
| `union-missing-kind` | review/regression | `49b6d8fb5fe7…` | `2199a4dc5116…` | unknown |
| `counter-large-range` | review/root | `dd2a3eff5af6…` | `2199a4dc5116…` | unknown / R-VAL-BUDGET-EXPAND |

## 第二轮（recheck-round1）新增反例

来源：`~/fodex-task-artifacts/testbench-library/t03/review/recheck-round1/`（二审主评审 + 两个独立测试代理）。
期望由 `review/recheck-round1/expected_authored.json` **依契约原文与输入中的违规位置手写**，再由 `review/install_recheck_probes.py` 落盘；`review/verify_probes.py` 只做核对、不写文件。第一版那个从实现输出反写期望的 `freeze_expectations.py` 已撤回删除。

| 探针 | 项 | 来源 | 配置 SHA-256 | 题面 SHA-256 | 期望 |
| --- | --- | --- | --- | --- | --- |
| `after-reset-final-value` | R05 | `after-reset-final-value` | `469d35e4790309062993ce85be65d4298434480f0c71e33938f7ac7abd2f64a2…` | `6277570f918462b946f3e1ce163eb46a3d2fc2dae444027fa0441cb3cf7c3be8…` | passed |
| `control_large_space_else_hold` | R02 control | `temporal` | `30d4a455ef71957f9ef75e226d27a62b5012c6ca9894c9c7c18b749da9b0cccc…` | `8dc6f4e51db82aedd2c3ea3ca2e7075b7afc53a68ade8b7b01e97b766f16ff54…` | passed |
| `control_shift_amount_input_only` | R03 control | `temporal` | `0dfa67f130b087b36b0743d31a97903f283f3662be8e936ada1744145dd7d62d…` | `558b2d3e9633bf49a9f4f8f0164b70cf16458364da939626657ce1c1c76df677…` | passed |
| `counter-huge-schedule-cycles` | R04 | `counter-huge-schedule-cycles` | `6906a36ce2062fe9035f32b1454a6c1eb27ffec8cd09c37bef158a250a4d3ed9…` | `2199a4dc5116dd8af7a4830dbbb0daf6bb7a6a9c0ba5838f4b65822f7406009a…` | unknown |
| `counter_step_via_shift_amount_self` | R03 | `temporal` | `8ac400aeb6140b243062bd8ef2d1f7e51e56d6f508bc03e9c5ab6f4d17229a57…` | `e0808c603dd08ba19e70cf2119010a95c90bfb05d0ff90a492501492212258a4…` | unknown |
| `duplicate_transition_priorities` | R06 | `temporal` | `b7752846816e226465066f03558f92be6d266847d62b7783ed885a03c3f2c49f…` | `1f21158ba25f1924495fd4d44604b99c8c8642a4915b7821f3b737f4aad28cd8…` | unknown |
| `fsm_committed_through_shift_amount` | R03 | `temporal` | `4d73618a3b074bfbae796243b3885f5f79e47ee55b4601c58cb8eacf0002321f…` | `a1e877d9a1f4193a1b2cf946c0ddffdbf198263b4052397074e04d44035284ae…` | unknown |
| `net_equality_different_widths` | R01 | `temporal` | `e809171911dfc022de22a01435cc6c890aab6196804f447aa057311b989538f9…` | `afb8dfd1519f2b91199187909b81b1733c72d3fb21f05b44acc6946c5a08e109…` | unknown |
| `net_equality_three_values` | R01 | `temporal` | `67af2a0712f05b374e68314500ca98fb11d7744746c47fed6a083ef20af18f3e…` | `6114246680044ca3dd618bb478eac12cc53495df07287c4b3683d3d8cf81d5f9…` | unknown |
| `signed_one_bit_negative_endpoint` | R01 | `temporal` | `ce1b3a73d5d043deba1db4dacb10ee94c76d15d3eea1283268ba9ce74bf373f0…` | `eb19406066ca34f875083ed6d521384d23c954e0b343a25fb8af04a2487adc9b…` | unknown |
| `totality_beyond_proof_budget` | R02 | `temporal` | `921dd251659f6d5bd184d848d78e8cb4af5fa1d64ba1689dce07aaffe61ed21a…` | `6114246680044ca3dd618bb478eac12cc53495df07287c4b3683d3d8cf81d5f9…` | unknown |
| `totality_over_assignment_limit` | R02 | `temporal` | `f332e056b7f3066d6f539cd465ef77ee41dae70552fe6c8ccde67f30264de26e…` | `7117011c76b6f531a628e597b4fc3e1397bc781a4aef6d74a651d79d0235f7c7…` | unknown |

`totality_beyond_proof_budget` 是我自己派生的：把二审的 `net_equality_three_values` 三条比较网从 2 位改成 12 位（网-网相等使代表值捷径不可靠，精确空间 4096×4096），用来钉住「判不动时必须给诊断、不得返回 passed」这一条。
