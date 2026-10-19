"""Organize core RTL text checks for candidate review."""

import re

from agent.tools import rtl
from agent.tools.rtl import code_tokens


def interface_ports(source: str, top: str):
    """Expose the shared, bounded public-interface reader to the solver."""
    return rtl.interface_ports(source, top)


# 纯文本快速完整性检查：验证 module 声明合法性与 module/endmodule 数量闭合平衡
def complete_module_text(code: str) -> bool:
    # 注释或字符串里出现的 module/endmodule 不算模块，先排除它们再计数。
    clean = code_tokens(code)
    return bool(re.search(r"\bmodule\s+" + rtl.IDENT, clean) and
                re.match(r"(?:module\b|package\b|`timescale\b|`default_nettype\b)", clean.lstrip()) and
                len(re.findall(r"\bmodule\b", clean)) == len(re.findall(r"\bendmodule\b", clean)))


# 候选代码分级初审：先执行独立性检查（禁主机操作），通过后再比对端口一致性
def review_text(code: str, prompt: str, interface: str, top: str, *, features=()):
    standalone = rtl.check_standalone(code)
    if standalone.status == "failed":
        return standalone, None, None, None
    return (standalone,
            rtl.check_interface(code, prompt, interface, top),
            rtl.check_saturating_add_width(code, top, features),
            rtl.check_counter_transition_pulse(code, prompt, top, features))


def review_semantics(code: str, prompt: str, top: str, *, features=(), source_result=None):
    """Run conservative requirement-triggered source hazards after interface review."""
    source_checks = (("slang", source_result),) if source_result is not None else ()
    if any(result.status != "passed" for _, result in source_checks):
        # Semantic patterns assume well-formed scopes. Do not derive secondary
        # behavioral diagnoses from a structurally broken candidate.
        return source_checks
    scoped = rtl.module_code_view(code, top)
    if scoped is None:
        return source_checks
    code = scoped
    checks = (
        *source_checks,
        ("transparent_latch_structure",
         rtl.check_transparent_latch_structure(code, prompt, features)),
        ("uncommitted_next_state",
         rtl.check_uncommitted_next_state(code, features)),
        ("one_cycle_done_pulse_clear",
         rtl.check_one_cycle_done_pulse_clear(code, prompt, top)),
        ("handshake_timeout_progress",
         rtl.check_handshake_timeout_progress(code, prompt, top)),
        ("handshake_timeout_busy_hold",
         rtl.check_handshake_timeout_busy_hold(code, prompt, top)),
        ("handshake_timeout_limit_use",
         rtl.check_handshake_timeout_limit_use(code, prompt, top)),
        ("serial_transmitter_progress",
         rtl.check_serial_transmitter_progress(code, prompt, top)),
        ("reset_event_control",
         rtl.check_reset_event_control(code, prompt, top, features)),
        ("cleared_output_values",
         rtl.check_cleared_output_values(code, prompt, top, features)),
        ("unreferenced_cleared_outputs",
         rtl.check_unreferenced_cleared_outputs(code, prompt, top, features)),
        ("arithmetic_right_shift_signedness",
         rtl.check_arithmetic_right_shift_signedness(
             code, prompt, top, features)),
        ("same_edge_next_shadow",
         rtl.check_same_edge_next_shadow(code, prompt, top, features)),
        ("priority_selection_encoding",
         rtl.check_priority_selection_encoding(code, prompt, top, features)),
        ("bcd_increment_encoding",
         rtl.check_bcd_increment_encoding(code, prompt, top, features)),
        ("gray_uses_new_binary",
         rtl.check_gray_uses_new_binary(code, prompt, top, features)),
        ("mixed_output_drivers", rtl.check_mixed_output_drivers(code, top)),
        ("sequence_match_reachability",
         rtl.check_sequence_match_state_reachability(
             code, prompt, top, features)),
        ("memory_read_write_exclusion",
         rtl.check_memory_read_write_exclusion(code, prompt, features)),
        ("elastic_consume_first",
         rtl.check_elastic_consume_first(code, prompt, features)),
        ("two_entry_fifo_structure",
         rtl.check_two_entry_fifo_structure(code, prompt, top, features)),
        ("retry_undriven_state",
         rtl.check_retry_undriven_state(code, top, features)),
        ("retry_public_state_ownership",
         rtl.check_retry_public_state_ownership(code, top, features)),
        ("retry_attempt_bound",
         rtl.check_retry_attempt_bound(code, prompt, features)),
        ("retry_latched_limits",
         rtl.check_retry_latched_limits(code, prompt, features)),
        ("retry_idle_scope",
         rtl.check_retry_idle_scope(code, prompt, features)),
        ("retry_event_pulse_defaults",
         rtl.check_retry_event_pulse_defaults(code, prompt, top, features)),
        ("retry_timeout_path",
         rtl.check_retry_timeout_path(code, prompt, features)),
        ("retry_terminal_wait_clear",
         rtl.check_retry_terminal_wait_clear(code, prompt, features)),
        ("retry_start_clears_result",
         rtl.check_retry_start_clears_result(code, prompt, features)),
    )
    return tuple((name, result) for name, result in checks if result is not None)
