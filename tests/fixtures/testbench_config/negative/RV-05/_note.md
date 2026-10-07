# RV-05（基线 ex3）

改动：u_cnt.priority 改为 [load, reset, count, hold]（reset 仍在，合法变化）

期望：校验器**通过**。合法变化：契约只要求 priority 含 reset，不要求首位；顺序变化必须导致预期变化（load 压过 reset，c12 得 153 而不是 0）。判定点在 T05。
