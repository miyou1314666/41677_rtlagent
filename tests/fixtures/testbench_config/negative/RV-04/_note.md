# RV-04（基线 ex3）

改动：删除 checks[chk_reset_priority]，保留 requirements[R3]

期望：`requirement_uncovered:R3` 一条。ex3 现在用 chk_decode_full_width / chk_step_uses_low_nibble 实际验证 R4，基线不再自带 R4 缺口，因此本例只报 R3。（收尾前该码是 `requirement_uncovered:R3,R4`，多出的 R4 来自基线冲突，见 T03 报告 §10 B1。）
