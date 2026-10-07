# RV-07（基线 ex3）

改动：给 u_cnt 增加 prior 输出 q_prev 并把 chk_q_all 的 expect.ref 指向它（一处语义改动）

期望：校验器**通过**。合法变化：改读 prior 输出后预期值变成上一拍状态（c1 得 0 而不是 42）。校验器不该拦；判定点在 T05。
