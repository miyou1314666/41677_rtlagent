# RV-10（基线 ex5）

改动：u_ne_zero.inputs.a 改读新增的 n_remaining_prev（u_cnt.q_prev, prior）；n_remaining 保持 committed 驱动（含新增输出声明与 prior 网）

期望：校验器**通过**。合法变化：只有 u_ne_zero.inputs.a 改读新增的 prior 网 n_remaining_prev，使 pulse 整体滞后一拍；n_remaining 保持 committed，remaining 输出的期望不受影响（评审 V12）。判定点在 T05，对照 traces/ex5_trace.md §2.1。
