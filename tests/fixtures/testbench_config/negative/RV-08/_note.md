# RV-08（基线 ex2）

改动：u_r2.inputs.d 从 n_q1_prev 改成 n_q1（committed）

期望：校验器**通过**。合法变化：读 committed 输出使次态依赖图出现 r1 -> r2 边但不成环，结果塌缩为 q2 == q1。结构合法、静默错误，判定点在 T05 与 L2/L3。
