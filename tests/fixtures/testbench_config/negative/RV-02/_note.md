# RV-02（基线 ex3）

改动：checks[chk_q_all].latency_cycles 从 0 改成 1（合法变化）

期望：校验器**通过**。合法变化：latency_cycles 由 0 变 1，预期值必须整体右移一拍；校验器放行，若构建器不移位则为 build_defect。判定点在 T05，本样例移交 T05 验证。
