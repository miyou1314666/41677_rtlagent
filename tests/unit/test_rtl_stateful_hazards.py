"""Conservative source hazards for the four stateful ablation tasks."""

import unittest

from agent.solver.routing import next_stage
from agent.solver.stages import static_observation
from agent.tools.rtl import (
    check_arithmetic_right_shift_signedness,
    check_bcd_increment_encoding,
    check_cleared_output_values,
    check_elastic_consume_first,
    check_gray_uses_new_binary,
    check_handshake_timeout_progress,
    check_handshake_timeout_busy_hold,
    check_handshake_timeout_limit_use,
    check_invalid_procedural_syntax,
    check_memory_read_write_exclusion,
    check_mixed_output_drivers,
    check_one_cycle_done_pulse_clear,
    check_priority_selection_encoding,
    check_sequence_match_state_reachability,
    check_retry_attempt_bound,
    check_retry_event_pulse_defaults,
    check_retry_idle_scope,
    check_retry_latched_limits,
    check_retry_public_state_ownership,
    check_retry_start_clears_result,
    check_retry_terminal_wait_clear,
    check_retry_timeout_path,
    check_reset_event_control,
    check_same_edge_next_shadow,
    check_serial_transmitter_progress,
    check_transparent_latch_structure,
    check_uncommitted_next_state,
    check_retry_undriven_state,
    check_source_delimiters,
    check_two_entry_fifo_structure,
)
from agent.verification.rtl import review_semantics


class StatefulHazardTests(unittest.TestCase):
    def test_unmatched_literal_delimiter_is_repairable_source_error(self):
        bad = ("module TopModule(input logic a, output logic y);\n"
               "always_comb if ((a) == 1'b1)) y = 1'b1;\nendmodule\n")
        result = check_source_delimiters(bad)
        self.assertEqual(result.status, "failed")
        self.assertEqual(result.evidence["diagnostic_code"],
                         "FODEX-STATIC-DELIMITER-001")
        self.assertEqual(check_source_delimiters(
            bad.replace("1'b1))", "1'b1)" )).status, "passed")

    def test_synchronous_reset_rejects_reset_edge_in_event_control(self):
        prompt = "rst_n is an active-low synchronous reset. All state uses clk."
        bad = ("module TopModule(input logic clk, input logic rst_n, output logic q);\n"
               "always_ff @(posedge clk or negedge rst_n) begin\n"
               "  if (!rst_n) q <= 0; else q <= 1;\nend\nendmodule\n")
        good = bad.replace(" or negedge rst_n", "")
        result = check_reset_event_control(
            bad, prompt, "TopModule", ["sequential"])
        self.assertEqual(result.status, "failed")
        self.assertEqual(result.evidence["diagnostic_code"],
                         "FODEX-STATIC-RESET-EVENT-001")
        self.assertEqual(check_reset_event_control(
            good, prompt, "TopModule", ["sequential"]).status, "passed")
        self.assertIsNone(check_reset_event_control(
            bad, prompt, "TopModule", []))

        subjectless_prompt = (
            "Use rising-edge updates and active-low synchronous reset.")
        self.assertEqual(check_reset_event_control(
            bad, subjectless_prompt, "TopModule", ["sequential"]).status,
            "failed")
        ambiguous = bad.replace(
            "input logic clk, input logic rst_n,",
            "input logic clk, input logic rst_n, input logic reset,")
        self.assertIsNone(check_reset_event_control(
            ambiguous, subjectless_prompt, "TopModule", ["sequential"]))

    def test_unsigned_operand_requires_cast_for_arithmetic_right_shift(self):
        prompt = (
            "When right is one, shift right arithmetically by treating data "
            "as signed two's complement.")
        bad = (
            "module TopModule(input logic [15:0] data, input logic [3:0] amount, "
            "output logic [15:0] y);\n"
            "always_comb y = data >>> amount;\nendmodule\n")
        result = check_arithmetic_right_shift_signedness(
            bad, prompt, "TopModule", ["arithmetic_signedness"])
        self.assertEqual(result.status, "failed")
        self.assertEqual(result.evidence["diagnostic_code"],
                         "FODEX-STATIC-ARSHIFT-SIGNEDNESS-001")
        good = bad.replace("data >>> amount", "$signed(data) >>> amount")
        self.assertEqual(check_arithmetic_right_shift_signedness(
            good, prompt, "TopModule", ["arithmetic_signedness"]).status,
            "passed")
        dual_mode_prompt = (
            "When arithmetic_mode is zero, shift right logically with zero fill. "
            "When it is one, shift right arithmetically by treating data as "
            "signed two's complement.")
        dual_mode = (
            "module TopModule(input logic [15:0] data, input logic [3:0] amount, "
            "input logic arithmetic_mode, output logic [15:0] y);\n"
            "always_comb begin if (arithmetic_mode) "
            "y = $signed(data) >>> amount; else y = data >>> amount; end\n"
            "endmodule\n")
        self.assertEqual(check_arithmetic_right_shift_signedness(
            dual_mode, dual_mode_prompt, "TopModule",
            ["arithmetic_signedness"]).status, "passed")
        logical_only = (
            "module TopModule(input logic [15:0] data, input logic [3:0] amount, "
            "input logic arithmetic_mode, output logic [15:0] y);\n"
            "always_comb begin if (!arithmetic_mode) y = data >> amount; "
            "else y = (data >> amount) & 16'hffff; end\nendmodule\n")
        missing_signed = check_arithmetic_right_shift_signedness(
            logical_only, dual_mode_prompt, "TopModule",
            ["arithmetic_signedness"])
        self.assertEqual(missing_signed.status, "failed")
        self.assertIn("no signed arithmetic shift", missing_signed.summary)
        explicit_fill = logical_only.replace(
            "(data >> amount) & 16'hffff",
            "(data >> amount) | ({16{data[15]}} << (16-amount))")
        self.assertEqual(check_arithmetic_right_shift_signedness(
            explicit_fill, dual_mode_prompt, "TopModule",
            ["arithmetic_signedness"]).status, "passed")
        self.assertIsNone(check_arithmetic_right_shift_signedness(
            bad, prompt, "TopModule", []))


    def test_explicit_clear_contract_rejects_nonzero_aliased_output_state(self):
        prompt = (
            "Active-high synchronous reset has highest priority, followed by "
            "clear; either clears have_value, minimum, and maximum.")
        bad = """module TopModule(
input logic clk, rst, clear,
output logic have_value, output logic [7:0] minimum, maximum);
logic [7:0] current_min, current_max;
always_ff @(posedge clk) begin
  if (rst) begin have_value <= 0; current_min <= 8'hff; current_max <= 0; end
  else if (clear) begin have_value <= 0; current_min <= 8'hff; current_max <= 0; end
end
assign minimum = current_min;
assign maximum = current_max;
endmodule
"""
        result = check_cleared_output_values(
            bad, prompt, "TopModule", ["sequential"])
        self.assertEqual(result.status, "failed")
        self.assertEqual(result.evidence["diagnostic_code"],
                         "FODEX-STATIC-CLEAR-VALUE-001")
        self.assertIn("`current_min <= '0`", result.summary)
        self.assertIn("all reset and clear branches", result.summary)
        good = bad.replace("current_min <= 8'hff", "current_min <= 8'h00")
        self.assertEqual(check_cleared_output_values(
            good, prompt, "TopModule", ["sequential"]).status, "passed")
        self.assertIsNone(check_cleared_output_values(
            bad, prompt, "TopModule", []))


    def test_same_edge_nonblocking_next_shadow_is_repairable(self):
        prompt = (
            "On each enabled rising edge, increment count and update the output "
            "to the new value.")
        bad = (
            "module TopModule(input logic clk, input logic en, "
            "output logic [7:0] count);\n"
            "logic [7:0] count_next;\n"
            "always_ff @(posedge clk) begin if (en) begin "
            "count_next <= count + 1'b1; count <= count_next; end end\n"
            "endmodule\n")
        result = check_same_edge_next_shadow(
            bad, prompt, "TopModule", ["sequential"])
        self.assertEqual(result.status, "failed")
        self.assertEqual(result.evidence["diagnostic_code"],
                         "FODEX-STATIC-NBA-NEXT-SHADOW-001")
        good = bad.replace(
            "count_next <= count + 1'b1; count <= count_next;",
            "count <= count + 1'b1;")
        self.assertEqual(check_same_edge_next_shadow(
            good, prompt, "TopModule", ["sequential"]).status, "passed")
        pipeline_prompt = prompt + " The required pipeline latency is one cycle."
        self.assertIsNone(check_same_edge_next_shadow(
            bad, pipeline_prompt, "TopModule", ["sequential"]))

        aliased = (
            "module TopModule(input logic clk, input logic en, output logic q);\n"
            "logic current_q, next_q; assign q = current_q;\n"
            "always_ff @(posedge clk) begin if (en) begin "
            "next_q <= ~current_q; current_q <= next_q; end end\n"
            "endmodule\n")
        alias_result = check_same_edge_next_shadow(
            aliased, prompt, "TopModule", ["sequential"])
        self.assertEqual(alias_result.status, "failed")
        self.assertIn("state `current_q <= next_q`", alias_result.summary)
        controller_prompt = (
            "All updates are on rising clk with active-high synchronous reset.")
        controller = (
            "module TopModule(input logic clk, output logic [3:0] state);\n"
            "logic [3:0] next_state;\nalways_ff @(posedge clk) begin "
            "next_state <= 4'b0010; state <= next_state; end\nendmodule\n")
        self.assertEqual(check_same_edge_next_shadow(
            controller, controller_prompt, "TopModule", ["sequential"]).status,
            "failed")


    def test_invalid_procedural_syntax_is_repairable_before_vivado(self):
        bad_latch = (
            "module TopModule(input logic rst_n, gate, d, output logic q);\n"
            "always_latch @(rst_n or gate or d) begin "
            "if (!rst_n) q <= 0; else if (gate) q <= d; end\nendmodule\n")
        latch = check_invalid_procedural_syntax(bad_latch)
        self.assertEqual(latch.status, "failed")
        self.assertEqual(latch.evidence["diagnostic_code"],
                         "FODEX-STATIC-ALWAYS-EVENT-001")
        good_latch = bad_latch.replace("always_latch @(rst_n or gate or d)",
                                       "always_latch")
        self.assertEqual(check_invalid_procedural_syntax(good_latch).status,
                         "passed")

        bad_literal = (
            "module TopModule(input logic signed [7:0] a, "
            "output logic signed [7:0] y);\n"
            "always_comb if (a < 8'd-128) y = -8'sd128; else y = a;\nendmodule\n")
        literal = check_invalid_procedural_syntax(bad_literal)
        self.assertEqual(literal.status, "failed")
        self.assertEqual(literal.evidence["diagnostic_code"],
                         "FODEX-STATIC-NEGATIVE-LITERAL-001")
        self.assertIn("`-9'sd128`", literal.summary)
        self.assertEqual(check_invalid_procedural_syntax(
            bad_literal.replace("8'd-128", "-9'sd128")).status, "passed")
        wide_literal = check_invalid_procedural_syntax(
            bad_literal.replace("8'd-128", "16'sd-128"))
        self.assertIn("`-16'sd128`", wide_literal.summary)


    def test_transparent_latch_rejects_edge_triggered_gate_substitution(self):
        prompt = (
            "Implement an active-high transparent eight-bit latch with an "
            "active-low asynchronous reset. Use level-sensitive storage, not an "
            "edge-triggered flip-flop.")
        bad = (
            "module TopModule(input logic rst_n, gate, input logic [7:0] d, "
            "output logic [7:0] q);\n"
            "always @(posedge gate or negedge rst_n) begin "
            "if (!rst_n) q <= '0; else q <= d; end\nendmodule\n")
        result = check_transparent_latch_structure(bad, prompt)
        self.assertEqual(result.status, "failed")
        self.assertEqual(result.evidence["diagnostic_code"],
                         "FODEX-STATIC-LATCH-EDGE-001")
        self.assertIn("`always_latch` without an event control", result.summary)
        good = bad.replace(
            "always @(posedge gate or negedge rst_n) begin if (!rst_n) q <= '0; else q <= d;",
            "always_latch begin if (!rst_n) q <= '0; else if (gate) q <= d;")
        self.assertEqual(
            check_transparent_latch_structure(good, prompt).status, "passed")
        generic = good.replace(
            "always_latch", "always @(rst_n or gate or d)")
        self.assertEqual(
            check_transparent_latch_structure(generic, prompt).status, "passed")
        self.assertIsNone(check_transparent_latch_structure(
            bad, "Implement an edge-triggered register."))


    def test_fsm_next_state_must_be_committed(self):
        bad = """module TopModule(input logic clk, start, output logic busy);
typedef enum logic {IDLE, ACTIVE} state_t;
state_t state, next_state;
always_ff @(posedge clk) begin
  if (!start) state <= IDLE;
  else begin
    next_state = state;
    if (state == IDLE) next_state = ACTIVE;
  end
end
assign busy = state == ACTIVE;
endmodule
"""
        result = check_uncommitted_next_state(bad, ["sequential"])
        self.assertEqual(result.status, "failed")
        self.assertEqual(result.evidence["diagnostic_code"],
                         "FODEX-STATIC-NEXT-STATE-COMMIT-001")
        self.assertIn("`state <= next_state`", result.summary)
        good = bad.replace("else begin", "else begin\n    state <= next_state;")
        self.assertEqual(check_uncommitted_next_state(
            good, ["sequential"]).status, "passed")
        self.assertIsNone(check_uncommitted_next_state(bad, []))


    def test_one_cycle_done_pulse_requires_default_and_no_late_overwrite(self):
        prompt = (
            "Assert done_pulse for one cycle. Clear done_pulse on every other "
            "non-reset edge.")
        sticky = """module TopModule(input logic clk, rst, start,
output logic busy, done_pulse);
logic busy_reg, done_reg;
always_ff @(posedge clk) begin
  if (rst) begin busy_reg<=0; done_reg<=0; end
  else begin
    if (busy_reg) begin busy_reg<=0; done_reg<=1; end
    else begin if (start) begin busy_reg<=1; done_reg<=0; end end
  end
end
assign busy=busy_reg; assign done_pulse=done_reg;
endmodule
"""
        result = check_one_cycle_done_pulse_clear(
            sticky, prompt, "TopModule")
        self.assertEqual(result.status, "failed")
        self.assertEqual(result.evidence["diagnostic_code"],
                         "FODEX-STATIC-DONE-PULSE-CLEAR-001")
        cleared = sticky.replace(
            "else begin\n    if (busy_reg)",
            "else begin\n    done_reg<=0;\n    if (busy_reg)")
        self.assertEqual(check_one_cycle_done_pulse_clear(
            cleared, prompt, "TopModule").status, "passed")
        overwritten = """module TopModule(input logic clk, rst, finish,
output logic done_pulse);
always_ff @(posedge clk) begin
 if(rst) done_pulse<=0; else begin
  done_pulse<=0;
  if(finish) begin done_pulse<=1; end
  if(finish) begin done_pulse<=0; end
 end
end
endmodule
"""
        overwritten_result = check_one_cycle_done_pulse_clear(
            overwritten, prompt, "TopModule")
        self.assertEqual(overwritten_result.status, "failed")
        self.assertEqual(overwritten_result.evidence["diagnostic_code"],
                         "FODEX-STATIC-DONE-PULSE-OVERWRITE-001")


    def test_timeout_uses_same_next_elapsed_value_for_output_and_decision(self):
        prompt = (
            "Without ack, when the next elapsed value would equal timeout_limit, "
            "complete on that edge and update elapsed.")
        bad = """module TopModule(input logic clk, input logic [7:0] timeout_limit,
output logic [7:0] elapsed);
logic [7:0] elapsed_reg, timeout_counter;
always_ff @(posedge clk) begin
 if(timeout_counter == timeout_limit) elapsed_reg <= elapsed_reg;
 else begin timeout_counter <= timeout_counter + 1; elapsed_reg <= timeout_counter; end
end
assign elapsed=elapsed_reg;
endmodule
"""
        result = check_handshake_timeout_progress(
            bad, prompt, "TopModule")
        self.assertEqual(result.status, "failed")
        self.assertEqual(result.evidence["diagnostic_code"],
                         "FODEX-STATIC-TIMEOUT-NEXT-ELAPSED-001")
        self.assertIn("elapsed_reg + 1'b1", result.summary)
        good = bad.replace(
            "timeout_counter <= timeout_counter + 1; elapsed_reg <= timeout_counter;",
            "elapsed_reg <= elapsed_reg + 1'b1;")
        self.assertEqual(check_handshake_timeout_progress(
            good, prompt, "TopModule").status, "passed")
        held = bad.replace(
            "timeout_counter <= timeout_counter + 1; elapsed_reg <= timeout_counter;",
            "timeout_counter <= timeout_counter - 1; elapsed_reg <= elapsed_reg;")
        held_result = check_handshake_timeout_progress(
            held, prompt, "TopModule")
        self.assertEqual(held_result.status, "failed")
        self.assertEqual(held_result.evidence["diagnostic_code"],
                         "FODEX-STATIC-TIMEOUT-ELAPSED-HOLD-001")
        old_elapsed = bad.replace(
            "timeout_counter <= timeout_counter + 1; elapsed_reg <= timeout_counter;",
            "elapsed_reg <= elapsed_reg + 1'b1;").replace(
                "timeout_counter == timeout_limit", "elapsed_reg == timeout_limit")
        old_result = check_handshake_timeout_progress(
            old_elapsed, prompt, "TopModule")
        self.assertEqual(old_result.status, "failed")
        self.assertEqual(old_result.evidence["diagnostic_code"],
                         "FODEX-STATIC-TIMEOUT-OLD-ELAPSED-001")


    def test_serial_transmitter_launches_current_data_and_drives_index(self):
        prompt = (
            "Accepting start captures data and immediately presents data[0]. "
            "While busy, present one captured bit per cycle in LSB-first order.")
        bad = """module TopModule(input logic clk, start, input logic [7:0] data,
output logic tx, busy, done_pulse);
logic [7:0] data_reg; logic [3:0] bit_index; logic tx_reg;
always_ff @(posedge clk) begin
 if(start) begin data_reg <= data; tx_reg <= data_reg[bit_index]; busy <= 1; end
 else if(busy) tx_reg <= data_reg[bit_index];
end
assign tx=tx_reg;
endmodule
"""
        old_payload = check_serial_transmitter_progress(
            bad, prompt, "TopModule")
        self.assertEqual(old_payload.status, "failed")
        self.assertEqual(old_payload.evidence["diagnostic_code"],
                         "FODEX-STATIC-SERIAL-OLD-PAYLOAD-001")
        comb_alias = bad.replace("assign tx=tx_reg;", "always_comb tx=tx_reg;")
        self.assertEqual(check_serial_transmitter_progress(
            comb_alias, prompt, "TopModule").evidence["diagnostic_code"],
            "FODEX-STATIC-SERIAL-OLD-PAYLOAD-001")
        undriven = bad.replace(
            "data_reg <= data; tx_reg <= data_reg[bit_index];",
            "data_reg <= data; tx_reg <= data[0];")
        undriven_result = check_serial_transmitter_progress(
            undriven, prompt, "TopModule")
        self.assertEqual(undriven_result.status, "failed")
        self.assertEqual(undriven_result.evidence["diagnostic_code"],
                         "FODEX-STATIC-SERIAL-INDEX-UNDRIVEN-001")
        good = undriven.replace(
            "data_reg <= data; tx_reg <= data[0];",
            "data_reg <= data; tx_reg <= data[0]; bit_index <= 1;").replace(
                "else if(busy) tx_reg <= data_reg[bit_index];",
                "else if(busy) begin tx_reg <= data_reg[bit_index]; "
                "bit_index <= bit_index + 1'b1; end")
        self.assertEqual(check_serial_transmitter_progress(
            good, prompt, "TopModule").status, "passed")
        self.assertIsNone(check_serial_transmitter_progress(
            bad, "Send bytes in parallel.", "TopModule"))


    def test_timeout_rejects_old_increment_shadow_and_premature_busy_clear(self):
        prompt = (
            "While busy, ignore start. Complete when the next elapsed value "
            "would equal timeout_limit, with ack priority.")
        bad = """module TopModule(input logic clk, rst, start, ack,
input logic [7:0] timeout_limit, output logic busy, done_pulse, success,
output logic [7:0] elapsed);
logic [7:0] elapsed_reg;
always_ff @(posedge clk) begin
 if(rst) begin busy<=0; done_pulse<=0; success<=0; elapsed<=0; end
 else begin
  busy<=0; done_pulse<=0;
  if(!busy) begin if(start) begin busy<=1; elapsed<=0; success<=0; end end
  else begin
   if(ack) begin busy<=0; done_pulse<=1; success<=1; end
   else if(timeout_limit==0) begin busy<=0; done_pulse<=1; success<=0; end
   else begin
    elapsed_reg<=elapsed+1'b1;
    if(elapsed_reg+1'b1==timeout_limit) begin busy<=0; done_pulse<=1; success<=0; end
    else begin elapsed<=elapsed_reg; end
   end
  end
 end
end
endmodule
"""
        shadow = check_handshake_timeout_progress(bad, prompt, "TopModule")
        self.assertEqual(shadow.status, "failed")
        self.assertEqual(shadow.evidence["diagnostic_code"],
                         "FODEX-STATIC-TIMEOUT-NEXT-ELAPSED-001")
        hold = check_handshake_timeout_busy_hold(bad, prompt, "TopModule")
        self.assertEqual(hold.status, "failed")
        self.assertEqual(hold.evidence["diagnostic_code"],
                         "FODEX-STATIC-TIMEOUT-BUSY-HOLD-001")
        good = bad.replace("busy<=0; done_pulse<=0;\n  if(!busy)",
                           "done_pulse<=0;\n  if(!busy)").replace(
            "elapsed_reg<=elapsed+1'b1;", "elapsed<=elapsed+1'b1;").replace(
                "if(elapsed_reg+1'b1==timeout_limit)",
                "if(elapsed+1'b1==timeout_limit)").replace(
                    "else begin elapsed<=elapsed_reg; end", "")
        self.assertEqual(check_handshake_timeout_progress(
            good, prompt, "TopModule").status, "passed")
        self.assertEqual(check_handshake_timeout_busy_hold(
            good, prompt, "TopModule").status, "passed")
        explicit_keep = bad.replace("else begin\n   if(ack)",
                                    "else begin busy<=1;\n   if(ack)")
        self.assertEqual(check_handshake_timeout_busy_hold(
            explicit_keep, prompt, "TopModule").status, "passed")


    def test_timeout_zero_based_counter_mirror_is_old_in_either_source_order(self):
        prompt = "Complete when the next elapsed value would equal timeout_limit."
        source = """module TopModule(input logic clk, start, busy,
input logic [7:0] timeout_limit, output logic [7:0] elapsed);
logic [7:0] elapsed_reg;
always_ff @(posedge clk) begin
 elapsed <= elapsed_reg;
 if(start) begin elapsed_reg <= 0; end
 else if(busy) begin elapsed_reg <= elapsed_reg + 1; end
end
endmodule
"""
        result = check_handshake_timeout_progress(source, prompt, "TopModule")
        self.assertEqual(result.status, "failed")
        self.assertEqual(result.evidence["diagnostic_code"],
                         "FODEX-STATIC-TIMEOUT-NEXT-ELAPSED-001")
        # A lookahead counter starts at one, not zero: this narrow rule does not
        # reject that potentially equivalent encoding without behavioral proof.
        ahead = source.replace("elapsed_reg <= 0", "elapsed_reg <= 1")
        self.assertEqual(check_handshake_timeout_progress(
            ahead, prompt, "TopModule").status, "passed")


    def test_timeout_limit_only_zero_tests_cannot_implement_nonzero_deadlines(self):
        prompt = "Complete when the next elapsed value would equal timeout_limit."
        source = """module TopModule(input logic clk, input logic [7:0] timeout_limit,
output logic [7:0] elapsed, output logic done_pulse);
logic [7:0] limit_copy, limit_alias;
assign limit_alias=limit_copy;
always_ff @(posedge clk) begin
 limit_copy<=timeout_limit;
 if(limit_alias==8'd0) begin done_pulse<=1; end
 else begin elapsed<=elapsed+1'b1; end
end
endmodule
"""
        missing = check_handshake_timeout_limit_use(source, prompt, "TopModule")
        self.assertEqual(missing.status, "failed")
        self.assertEqual(missing.evidence["diagnostic_code"],
                         "FODEX-STATIC-TIMEOUT-NONZERO-PATH-001")
        for decision in ("elapsed+1'b1==limit_alias", "elapsed<timeout_limit"):
            good = source.replace("elapsed<=elapsed+1'b1;",
                                  "elapsed<=elapsed+1'b1; if(" + decision
                                  + ") begin done_pulse<=1; end")
            self.assertEqual(check_handshake_timeout_limit_use(
                good, prompt, "TopModule").status, "passed")


    def test_bcd_binary_increment_and_invalid_carry_are_repairable(self):
        prompt = (
            "Treat bcd[7:4] and bcd[3:0] as decimal tens and ones. If either "
            "digit is greater than 9, output 00 and clear carry. 09 becomes 10.")
        bad = """module TopModule(
input logic [7:0] bcd, input logic enable,
output logic [7:0] next_bcd, output logic carry);
always_comb begin
  carry = 0;
  if (bcd[7:4] > 9 || bcd[3:0] > 9) begin next_bcd = 0; carry = 1; end
  else if (enable) next_bcd = bcd + 1;
  else next_bcd = bcd;
end
endmodule
"""
        invalid = check_bcd_increment_encoding(
            bad, prompt, "TopModule", ["combinational"])
        self.assertEqual(invalid.status, "failed")
        self.assertEqual(invalid.evidence["diagnostic_code"],
                         "FODEX-STATIC-BCD-INVALID-CARRY-001")
        binary_only = bad.replace("carry = 1", "carry = 0")
        binary = check_bcd_increment_encoding(
            binary_only, prompt, "TopModule", ["combinational"])
        self.assertEqual(binary.status, "failed")
        self.assertEqual(binary.evidence["diagnostic_code"],
                         "FODEX-STATIC-BCD-BINARY-INCREMENT-001")
        good = """module TopModule(
input logic [7:0] bcd, input logic enable,
output logic [7:0] next_bcd, output logic carry);
always_comb begin
  next_bcd = bcd; carry = 0;
  if (bcd[7:4] > 9 || bcd[3:0] > 9) next_bcd = 0;
  else if (enable && bcd == 8'h99) begin next_bcd = 0; carry = 1; end
  else if (enable && bcd[3:0] == 9) begin
    next_bcd[7:4] = bcd[7:4] + 1; next_bcd[3:0] = 0;
  end else if (enable) next_bcd[3:0] = bcd[3:0] + 1;
end
endmodule
"""
        self.assertEqual(check_bcd_increment_encoding(
            good, prompt, "TopModule", ["combinational"]).status, "passed")
        self.assertIsNone(check_bcd_increment_encoding(
            bad, prompt, "TopModule", []))


    def test_gray_must_use_same_edge_new_binary_value(self):
        prompt = (
            "Increment binary and update gray to the reflected Gray encoding "
            "of the new binary value.")
        bad = """module TopModule(input logic clk, en,
output logic [3:0] binary, gray);
logic [3:0] next_binary;
always_ff @(posedge clk) begin if (en) begin
  next_binary = binary + 1; binary <= next_binary;
  gray <= binary ^ (binary >> 1);
end end
endmodule
"""
        result = check_gray_uses_new_binary(
            bad, prompt, "TopModule", ["sequential"])
        self.assertEqual(result.status, "failed")
        self.assertEqual(result.evidence["diagnostic_code"],
                         "FODEX-STATIC-GRAY-OLD-BINARY-001")
        good = bad.replace(
            "gray <= binary ^ (binary >> 1)",
            "gray <= next_binary ^ (next_binary >> 1)")
        self.assertEqual(check_gray_uses_new_binary(
            good, prompt, "TopModule", ["sequential"]).status, "passed")
        self.assertIsNone(check_gray_uses_new_binary(
            bad, prompt, "TopModule", []))


    def test_priority_order_and_round_robin_encoding_are_repairable(self):
        priority_prompt = (
            "Implement a priority encoder. index is the highest numbered "
            "asserted bit.")
        priority_bad = (
            "module TopModule(input logic [7:0] req, output logic [2:0] index);\n"
            "always_comb begin index=7; if(req[6]) index=6; "
            "if(req[5]) index=5; if(req[4]) index=4; end\nendmodule\n")
        result = check_priority_selection_encoding(
            priority_bad, priority_prompt, "TopModule", ["combinational"])
        self.assertEqual(result.status, "failed")
        self.assertEqual(result.evidence["diagnostic_code"],
                         "FODEX-STATIC-PRIORITY-ORDER-001")
        priority_good = priority_bad.replace(
            "if(req[5])", "else if(req[5])").replace(
            "if(req[4])", "else if(req[4])")
        self.assertEqual(check_priority_selection_encoding(
            priority_good, priority_prompt, "TopModule", ["combinational"]).status,
            "passed")
        zero_fallback = (
            "module TopModule(input logic [7:0] req, output logic [2:0] index);\n"
            "always_comb begin index=7; if(req[7] == 1'b0) index=6; "
            "if(req[6] == 1'b0) index=5; if(req[5] == 1'b0) index=4; end\n"
            "endmodule\n")
        zero_result = check_priority_selection_encoding(
            zero_fallback, priority_prompt, "TopModule", ["combinational"])
        self.assertEqual(zero_result.status, "failed")
        self.assertIn("zero", zero_result.summary)

        arbiter_prompt = (
            "Search in cyclic order starting at the pointer. Move the pointer "
            "to the requester immediately after the granted one.")
        arbiter_bad = (
            "module TopModule(input logic clk, input logic [3:0] request, "
            "output logic [3:0] grant); logic [1:0] pointer; integer idx;\n"
            "always_comb begin grant=0; idx=pointer; if(request[idx]) grant=idx; end\n"
            "always_ff @(posedge clk) pointer <= pointer + 1'b1;\nendmodule\n")
        arbiter = check_priority_selection_encoding(
            arbiter_bad, arbiter_prompt, "TopModule", ["combinational"])
        self.assertEqual(arbiter.status, "failed")
        self.assertEqual(arbiter.evidence["diagnostic_code"],
                         "FODEX-STATIC-ROUND-ROBIN-SELECT-001")
        self.assertIn("one-hot", arbiter.summary)
        self.assertIn("selected requester", arbiter.summary)
        self.assertIn("`pointer <= selected_idx + 1`", arbiter.summary)
        fixed_priority = (
            "module TopModule(input logic clk, input logic [3:0] request, "
            "output logic [3:0] grant); logic [1:0] start_ptr, selected_idx; "
            "integer idx;\n"
            "always_comb begin grant=0; selected_idx=0; for(idx=0;idx<4;idx++) "
            "if(request[idx]) begin grant[idx]=1; selected_idx=idx; break; end end\n"
            "always_ff @(posedge clk) start_ptr <= selected_idx + 1'b1;\nendmodule\n")
        fixed_result = check_priority_selection_encoding(
            fixed_priority, arbiter_prompt, "TopModule", ["combinational"])
        self.assertEqual(fixed_result.status, "failed")
        self.assertEqual(fixed_result.evidence["diagnostic_code"],
                         "FODEX-STATIC-ROUND-ROBIN-POINTER-001")
        self.assertIn("fixed priority", fixed_result.summary)
        cyclic = fixed_priority.replace(
            "request[idx]", "request[(start_ptr + idx) % 4]").replace(
            "selected_idx=idx", "selected_idx=(start_ptr + idx) % 4")
        self.assertEqual(check_priority_selection_encoding(
            cyclic, arbiter_prompt, "TopModule", ["combinational"]).status,
            "passed")
        stale_wrap = cyclic.replace(
            "start_ptr <= selected_idx + 1'b1;",
            "begin start_ptr <= selected_idx + 1'b1; "
            "if (start_ptr == 3) begin start_ptr <= 0; end end")
        wrap_result = check_priority_selection_encoding(
            stale_wrap, arbiter_prompt, "TopModule", ["combinational"])
        self.assertEqual(wrap_result.status, "failed")
        self.assertEqual(wrap_result.evidence["diagnostic_code"],
                         "FODEX-STATIC-ROUND-ROBIN-WRAP-001")
        self.assertIn("sampled-old", wrap_result.summary)


    def test_public_output_cannot_mix_continuous_and_procedural_drivers(self):
        bad = ("module TopModule(input logic clk, input logic d, output logic q);\n"
               "logic q_reg;\nalways_ff @(posedge clk) q <= d;\n"
               "assign q = q_reg;\nendmodule\n")
        result = check_mixed_output_drivers(bad, "TopModule")
        self.assertEqual(result.status, "failed")
        self.assertEqual(result.evidence["diagnostic_code"],
                         "FODEX-STATIC-MIXED-DRIVER-001")
        good = bad.replace("always_ff @(posedge clk) q <= d;\n", "")
        self.assertEqual(check_mixed_output_drivers(good, "TopModule").status,
                         "passed")
        comparison_only = good.replace(
            "endmodule", "always_comb if (q == q_reg) q_reg = 1'b0;\nendmodule")
        self.assertEqual(check_mixed_output_drivers(
            comparison_only, "TopModule").status, "passed")
        two_processes = (
            "module TopModule(input logic clk, input logic d, output logic q);\n"
            "always_ff @(posedge clk) begin q <= d; end\n"
            "always_comb begin q = d; end\nendmodule\n")
        self.assertEqual(check_mixed_output_drivers(
            two_processes, "TopModule").status, "failed")
        two_process_result = check_mixed_output_drivers(
            two_processes, "TopModule")
        self.assertIn("one `always_ff`", two_process_result.summary)
        self.assertIn("delete writes to those signals from `always_comb`",
                      two_process_result.summary)
        self.assertIn("one-cycle pulse", two_process_result.summary)
        aliased_two_processes = (
            "module TopModule(input logic clk, input logic d, output logic q);\n"
            "logic q_reg; assign q = q_reg;\n"
            "always_ff @(posedge clk) begin q_reg <= d; end\n"
            "always_comb begin q_reg = d; end\nendmodule\n")
        self.assertEqual(check_mixed_output_drivers(
            aliased_two_processes, "TopModule").status, "failed")
        internal_two_processes = (
            "module TopModule(input logic clk, d, output logic q);\n"
            "logic state_reg; assign q=state_reg;\n"
            "always_ff @(posedge clk) state_reg <= d;\n"
            "always_comb state_reg = d;\nendmodule\n")
        internal_result = check_mixed_output_drivers(
            internal_two_processes, "TopModule")
        self.assertEqual(internal_result.status, "failed")
        self.assertIn("retained internal signal `state_reg`",
                      internal_result.summary)
        repeated_self_assignments = (
            "module TopModule(input logic clk, input logic d, "
            "output logic q, output logic pulse);\n"
            "always_ff @(posedge clk) begin q <= d; pulse <= q; end\n"
            "assign q = q;\nassign pulse = pulse;\nendmodule\n")
        aggregate = check_mixed_output_drivers(
            repeated_self_assignments, "TopModule")
        self.assertEqual(aggregate.status, "failed")
        self.assertIn("`q`", aggregate.summary)
        self.assertIn("`pulse`", aggregate.summary)
        self.assertIn("every listed", aggregate.summary)

    def test_sequence_match_state_must_be_assignable(self):
        prompt = (
            "Detect the accepted-bit sequence 1,0,1,1 with overlap. On enabled "
            "edges retain the longest suffix that is also a prefix.")
        bad = """module TopModule(
input logic clk,rst,en,bit_in, output logic match_pulse);
logic [3:0] state;
always_ff @(posedge clk) begin
  if (rst) begin state <= 4'b0000; match_pulse <= 1'b0; end
  else if (en) begin
    case (state)
      4'b0000: begin if (bit_in) state <= 4'b1000; else state <= 4'b0000; match_pulse <= 0; end
      4'b1000: begin if (bit_in) state <= 4'b0000; else state <= 4'b1000; match_pulse <= 0; end
      4'b1001: begin state <= 4'b1011; match_pulse <= 1'b1; end
      4'b1011: begin state <= 4'b0011; match_pulse <= 0; end
      default: begin state <= 4'b0000; match_pulse <= 0; end
    endcase
  end else match_pulse <= 0;
end
endmodule
"""
        result = check_sequence_match_state_reachability(
            bad, prompt, "TopModule", ["sequence_detector"])
        self.assertEqual(result.status, "failed")
        self.assertEqual(
            result.evidence["diagnostic_code"],
            "FODEX-STATIC-SEQUENCE-UNREACHABLE-MATCH-001")
        self.assertIn("only branch that asserts the match pulse", result.summary)

        reachable = bad.replace(
            "else state <= 4'b1000; match_pulse <= 0; end",
            "else state <= 4'b1001; match_pulse <= 0; end", 1)
        self.assertEqual(check_sequence_match_state_reachability(
            reachable, prompt, "TopModule", ["sequence_detector"]).status,
            "passed")

        window = """module TopModule(
input logic clk,rst,en,bit_in, output logic match_pulse);
logic [2:0] history;
always_ff @(posedge clk) begin
  if (rst) begin history <= '0; match_pulse <= 0; end
  else begin
    match_pulse <= 0;
    if (en) begin
      match_pulse <= ({history, bit_in} == 4'b1011);
      history <= {history[1:0], bit_in};
    end
  end
end
endmodule
"""
        self.assertEqual(check_sequence_match_state_reachability(
            window, prompt, "TopModule", ["sequence_detector"]).status,
            "passed")
        self.assertIsNone(check_sequence_match_state_reachability(
            bad, prompt, "TopModule", []))

        delayed = """module TopModule(
input logic clk,rst,en,bit_in, output logic match_pulse);
logic [3:0] accepted_history;
always_ff @(posedge clk) begin
  if (rst) begin accepted_history <= 0; match_pulse <= 0; end
  else begin
    match_pulse <= 0;
    if (en) begin
      if (accepted_history == 4'b1011) begin match_pulse <= 1; end
      accepted_history <= {accepted_history[2:0], bit_in};
    end
  end
end
endmodule
"""
        delayed_result = check_sequence_match_state_reachability(
            delayed, prompt, "TopModule", ["sequence_detector"])
        self.assertEqual(delayed_result.status, "failed")
        self.assertEqual(
            delayed_result.evidence["diagnostic_code"],
            "FODEX-STATIC-SEQUENCE-MATCH-OMITS-CURRENT-001")
        self.assertIn("later accepted edge", delayed_result.summary)


    def test_write_branch_cannot_suppress_independent_memory_read(self):
        prompt = ("Implement a synchronous read memory. If a legal read and write target "
                  "the same address, use write-first behavior.")
        header = ("module TopModule(input logic clk, input logic we, "
                  "input logic [2:0] waddr, raddr, input logic [7:0] wdata, "
                  "output logic [7:0] rdata);\nlogic [7:0] mem [0:4];\n")
        bad = (header + "always_ff @(posedge clk) begin\n"
               "  if (we) begin\n"
               "    mem[waddr] <= wdata;\n"
               "    if (waddr == raddr) rdata <= wdata;\n"
               "  end else begin\n"
               "    rdata <= mem[raddr];\n"
               "  end\nend\nendmodule\n")
        good = (header + "always_ff @(posedge clk) begin\n"
                "  rdata <= (we && waddr == raddr) ? wdata : mem[raddr];\n"
                "  if (we) mem[waddr] <= wdata;\nend\nendmodule\n")
        result = check_memory_read_write_exclusion(
            bad, prompt, ["memory_parameter"])
        self.assertEqual(result.status, "failed")
        self.assertEqual(result.evidence["diagnostic_code"],
                         "FODEX-STATIC-MEM-RW-001")
        self.assertEqual(check_memory_read_write_exclusion(
            good, prompt, ["memory_parameter"]).status, "passed")
        missing_bypass = (header + "always_ff @(posedge clk) begin\n"
                          "  if (we) mem[waddr] <= wdata;\n"
                          "  rdata <= mem[raddr];\nend\nendmodule\n")
        self.assertEqual(check_memory_read_write_exclusion(
            missing_bypass, prompt, ["memory_parameter"]).status, "failed")

    def test_consume_first_elastic_branch_rejects_replacement_drop(self):
        prompt = ("Implement a one-entry buffer with in_valid, in_ready, out_valid, "
                  "out_ready and simultaneous replacement.")
        bad = ("module TopModule(input logic clk, input logic in_valid, out_ready, "
               "output logic in_ready, out_valid);\nlogic valid_reg;\n"
               "assign in_ready = !valid_reg || out_ready;\n"
               "assign out_valid = valid_reg;\n"
               "always_ff @(posedge clk) begin\n"
               "  if (out_ready && valid_reg) begin\n"
               "    valid_reg <= 1'b0;\n"
               "  end else if (in_valid && in_ready) begin\n"
               "    valid_reg <= 1'b1;\n"
               "  end\nend\nendmodule\n")
        result = check_elastic_consume_first(bad, prompt, ["handshake"])
        self.assertEqual(result.status, "failed")
        self.assertEqual(result.evidence["diagnostic_code"],
                         "FODEX-STATIC-ELASTIC-REPLACE-001")
        self.assertEqual(check_elastic_consume_first(
            bad, prompt.replace("one-entry", "one entry"),
            ["elastic_buffer"]).status, "failed")
        good = bad.replace(
            "if (out_ready && valid_reg) begin\n"
            "    valid_reg <= 1'b0;\n"
            "  end else if (in_valid && in_ready) begin\n"
            "    valid_reg <= 1'b1;\n"
            "  end",
            "if (in_ready) begin\n    valid_reg <= in_valid;\n  end")
        self.assertEqual(check_elastic_consume_first(
            good, prompt, ["handshake"]).status, "passed")
        overriding = (
            "module TopModule(input logic clk, input logic in_valid, out_ready, "
            "output logic in_ready, out_valid);\nlogic valid_reg;\n"
            "assign in_ready = !valid_reg || out_ready;\n"
            "assign out_valid = valid_reg;\n"
            "always_ff @(posedge clk) begin\n"
            "  if (in_ready) begin valid_reg <= in_valid; end\n"
            "  if (valid_reg && out_ready) begin valid_reg <= 1'b0; end\n"
            "end\nendmodule\n")
        self.assertEqual(check_elastic_consume_first(
            overriding, prompt, ["handshake"]).status, "failed")
        registered_ready = overriding.replace(
            "assign in_ready = !valid_reg || out_ready;",
            "always_ff @(posedge clk) in_ready <= !valid_reg || out_ready;")
        ready_result = check_elastic_consume_first(
            registered_ready, prompt, ["handshake"])
        self.assertEqual(ready_result.status, "failed")
        self.assertEqual(ready_result.evidence["diagnostic_code"],
                         "FODEX-STATIC-ELASTIC-READY-001")
        lagged_public_valid = overriding.replace(
            "assign out_valid = valid_reg;\n", "").replace(
            "valid_reg <= in_valid;", "valid_reg <= in_valid; out_valid <= valid_reg;")
        lag_result = check_elastic_consume_first(
            lagged_public_valid, prompt, ["handshake"])
        self.assertEqual(lag_result.status, "failed")
        self.assertEqual(lag_result.evidence["diagnostic_code"],
                         "FODEX-STATIC-ELASTIC-MIRROR-001")
        public_based_ready_lag = lagged_public_valid.replace(
            "assign in_ready = !valid_reg || out_ready;",
            "assign in_ready = !out_valid || out_ready;")
        self.assertEqual(check_elastic_consume_first(
            public_based_ready_lag, prompt, ["handshake"]).evidence["diagnostic_code"],
            "FODEX-STATIC-ELASTIC-MIRROR-001")
        lagged_public_data = (
            "module TopModule(input logic clk, input logic in_valid, out_ready, "
            "input logic [7:0] in_data, output logic in_ready, out_valid, "
            "output logic [7:0] out_data);\nlogic [7:0] data_reg;\n"
            "assign in_ready = !out_valid || out_ready;\n"
            "always_ff @(posedge clk) begin\n"
            "  if (in_ready) begin out_valid <= in_valid; "
            "if (in_valid) data_reg <= in_data; end\n"
            "  out_data <= data_reg;\nend\nendmodule\n")
        data_lag_result = check_elastic_consume_first(
            lagged_public_data, prompt, ["elastic_buffer"])
        self.assertEqual(data_lag_result.status, "failed")
        self.assertEqual(data_lag_result.evidence["diagnostic_code"],
                         "FODEX-STATIC-ELASTIC-MIRROR-001")
        self.assertIn("out_data <= data_reg", data_lag_result.summary)
        internal_alias = bad.replace(
            "assign out_valid = valid_reg;\n", "").replace(
            "if (out_ready && valid_reg)", "if (buffer_valid && out_ready)").replace(
            "valid_reg <= 1'b0;", "buffer_valid <= 1'b0;").replace(
            "logic valid_reg;", "logic valid_reg, buffer_valid;")
        self.assertEqual(check_elastic_consume_first(
            internal_alias, prompt, ["handshake"]).status, "failed")
        nested_accept = bad.replace(
            "end else if (in_valid && in_ready) begin",
            "end else begin\n    if (in_valid && in_ready) begin").replace(
            "valid_reg <= 1'b1;\n  end\nend\nendmodule",
            "valid_reg <= 1'b1;\n    end\n  end\nend\nendmodule")
        self.assertEqual(check_elastic_consume_first(
            nested_accept, prompt, ["handshake"]).status, "failed")

    def test_two_entry_fifo_requires_current_ready_and_ordered_full_replacement(self):
        prompt = "Build an exact two-entry ready/valid FIFO."
        bad = (
            "module TopModule(input logic clk, in_valid, out_ready, "
            "input logic [7:0] in_data, output logic in_ready, out_valid, "
            "output logic [7:0] out_data, output logic [1:0] level);\n"
            "logic push, pop; logic [7:0] head, tail;\n"
            "assign out_valid = level != 0; assign out_data = head;\n"
            "always_ff @(posedge clk) begin\n"
            "  push = in_valid && in_ready; pop = out_valid && out_ready;\n"
            "  in_ready <= (level < 2) || pop;\n"
            "  if (push && pop) begin head <= in_data; tail <= tail; "
            "level <= level; end\nend\nendmodule\n")
        result = check_two_entry_fifo_structure(
            bad, prompt, "TopModule", ["two_entry_fifo"])
        self.assertEqual(result.status, "failed")
        self.assertEqual(result.evidence["diagnostic_code"],
                         "FODEX-STATIC-FIFO2-STRUCTURE-001")
        self.assertIn("`in_ready`", result.summary)
        self.assertIn("old tail", result.summary)

        good = (
            "module TopModule(input logic clk, in_valid, out_ready, "
            "input logic [7:0] in_data, output logic in_ready, out_valid, "
            "output logic [7:0] out_data, output logic [1:0] level);\n"
            "logic push, pop; logic [7:0] head, tail;\n"
            "always_comb begin out_valid = level != 0; out_data = out_valid ? head : 0; "
            "in_ready = (level < 2) || (out_valid && out_ready); "
            "push = in_valid && in_ready; pop = out_valid && out_ready; end\n"
            "always_ff @(posedge clk) begin level <= level; case ({push,pop})\n"
            "2'b11: begin if (level == 2) begin head <= tail; tail <= in_data; end "
            "else if (level == 1) head <= in_data; end\n"
            "2'b10: begin if (level == 0) head <= in_data; else if (level == 1) "
            "tail <= in_data; level <= level + 1; end\n"
            "2'b01: begin if (level == 2) head <= tail; else if (level == 1) "
            "head <= 0; level <= level - 1; end endcase end\nendmodule\n")
        self.assertEqual(check_two_entry_fifo_structure(
            good, prompt, "TopModule", ["two_entry_fifo"]).status, "passed")
        self.assertIsNone(check_two_entry_fifo_structure(
            bad, prompt, "TopModule", []))

        truncated = good.replace("level < 2", "level < 2'h10")
        self.assertEqual(check_two_entry_fifo_structure(
            truncated, prompt, "TopModule", ["two_entry_fifo"]).status, "failed")

        unaliased_level = bad.replace(
            "output logic [1:0] level);",
            "output logic [1:0] level);\nlogic [1:0] level_int;").replace(
            "in_ready <= (level < 2)", "in_ready <= (level_int < 2)").replace(
            "level <= level;", "level_int <= level_int;")
        level_result = check_two_entry_fifo_structure(
            unaliased_level, prompt, "TopModule", ["two_entry_fifo"])
        self.assertEqual(level_result.status, "failed")
        self.assertIn("public `level` has no driver", level_result.summary)

        raw_handshake = good.replace(
            "case ({push,pop})", "if (in_valid && out_ready) begin").replace(
            "2'b11:", "")
        raw_result = check_two_entry_fifo_structure(
            raw_handshake, prompt, "TopModule", ["two_entry_fifo"])
        self.assertEqual(raw_result.status, "failed")
        self.assertIn("raw `in_valid`", raw_result.summary)

        initialized_events = good.replace(
            "always_ff @(posedge clk) begin",
            "always_ff @(posedge clk) begin logic push = in_valid && in_ready; "
            "logic pop = out_valid && out_ready;")
        init_result = check_two_entry_fifo_structure(
            initialized_events, prompt, "TopModule", ["two_entry_fifo"])
        self.assertEqual(init_result.status, "failed")
        self.assertIn("declaration initializer", init_result.summary)

        procedural_assign = good.replace(
            "always_ff @(posedge clk) begin",
            "always_ff @(posedge clk) begin logic push, pop; "
            "assign push = in_valid && in_ready; assign pop = out_valid && out_ready;")
        procedural_result = check_two_entry_fifo_structure(
            procedural_assign, prompt, "TopModule", ["two_entry_fifo"])
        self.assertEqual(procedural_result.status, "failed")
        self.assertIn("procedural continuous assignment", procedural_result.summary)

        reversed_shift = good.replace("head <= tail;", "tail <= head;")
        reversed_result = check_two_entry_fifo_structure(
            reversed_shift, prompt, "TopModule", ["two_entry_fifo"])
        self.assertEqual(reversed_result.status, "failed")
        self.assertIn("shifts head into tail", reversed_result.summary)

        if_style = (
            "module TopModule(input logic clk, in_valid, out_ready, "
            "input logic [7:0] in_data, output logic in_ready, out_valid, "
            "output logic [7:0] out_data, output logic [1:0] level);\n"
            "logic push, pop; logic [7:0] head, tail;\n"
            "assign in_ready = level < 2 || (out_valid && out_ready); "
            "assign out_valid = level != 0; assign out_data = head; "
            "assign push = in_valid && in_ready; assign pop = out_valid && out_ready;\n"
            "always_ff @(posedge clk) begin level <= level; "
            "if (push && pop) begin if (level == 2) begin head <= tail; "
            "tail <= in_data; end else if (level == 1) head <= in_data; end "
            "else if (push) begin if (level == 0) begin head <= in_data; end "
            "else if (level == 1) begin tail <= in_data; end level <= level + 1; end "
            "else if (pop) begin if (level == 2) begin head <= tail; end "
            "else if (level == 1) begin head <= 0; end level <= level - 1; end end\n"
            "endmodule\n")
        self.assertEqual(check_two_entry_fifo_structure(
            if_style, prompt, "TopModule", ["two_entry_fifo"]).status, "passed")

        tail_only_empty = if_style.replace(
            "if (level == 0) begin head <= in_data; end",
            "if (level == 0) begin tail <= in_data; end")
        empty_result = check_two_entry_fifo_structure(
            tail_only_empty, prompt, "TopModule", ["two_entry_fifo"])
        self.assertEqual(empty_result.status, "failed")
        self.assertIn("when level is zero", empty_result.summary)

        missing_full_shift = if_style.replace(
            "else if (pop) begin if (level == 2) begin head <= tail; end",
            "else if (pop) begin if (level == 2) begin tail <= tail; end")
        pop_result = check_two_entry_fifo_structure(
            missing_full_shift, prompt, "TopModule", ["two_entry_fifo"])
        self.assertEqual(pop_result.status, "failed")
        self.assertIn("when level is two", pop_result.summary)

    def test_retry_state_read_without_driver_is_candidate_error(self):
        bad = ("module TopModule(input logic clk, input logic start, "
               "output logic busy, output logic [2:0] attempts_used);\n"
               "logic busy_int;\nlogic [2:0] attempts_used_int;\n"
               "always_ff @(posedge clk) begin\n"
               "  if (start && !busy_int) busy <= 1;\n"
               "  else if (attempts_used_int < 3) attempts_used <= attempts_used_int + 1;\n"
               "end\nendmodule\n")
        result = check_retry_undriven_state(
            bad, "TopModule", ["retry_controller"])
        self.assertEqual(result.status, "failed")
        self.assertEqual(result.evidence["diagnostic_code"],
                         "FODEX-STATIC-RETRY-UNDRIVEN-001")
        self.assertIn("busy_int", result.summary)
        self.assertIn("attempts_used_int", result.summary)
        good = bad.replace(
            "always_ff @(posedge clk) begin\n",
            "always_ff @(posedge clk) begin\n  busy_int <= busy;\n"
            "  attempts_used_int <= attempts_used;\n")
        self.assertEqual(check_retry_undriven_state(
            good, "TopModule", ["retry_controller"]).status, "passed")

        undeclared = (
            "module TopModule(input logic clk, output logic busy);\n"
            "always_ff @(posedge clk) begin if (current_attempts_used == 0) "
            "busy <= 1; end\nendmodule\n")
        undeclared_result = check_retry_undriven_state(
            undeclared, "TopModule", ["retry_controller"])
        self.assertEqual(undeclared_result.status, "failed")
        self.assertEqual(undeclared_result.evidence["diagnostic_code"],
                         "FODEX-STATIC-RETRY-UNDECLARED-001")

    def test_retry_public_outputs_cannot_lag_nonblocking_shadow_state(self):
        bad = (
            "module TopModule(input logic clk, output logic busy, "
            "output logic [2:0] attempts_used, wait_count, output logic success_out);\n"
            "logic [1:0] state; logic [2:0] current_attempts_used, current_wait_count;\n"
            "always_ff @(posedge clk) begin state <= 2'd1; "
            "current_attempts_used <= 1; current_wait_count <= current_wait_count + 1; "
            "busy <= (state == 1); attempts_used <= current_attempts_used; "
            "wait_count <= current_wait_count; end\nendmodule\n")
        result = check_retry_public_state_ownership(
            bad, "TopModule", ["retry_controller"])
        self.assertEqual(result.status, "failed")
        self.assertEqual(result.evidence["diagnostic_code"],
                         "FODEX-STATIC-RETRY-PUBLIC-MIRROR-001")
        self.assertIn("`busy`", result.summary)
        self.assertIn("`attempts_used`", result.summary)
        self.assertIn("`wait_count`", result.summary)

        good = (
            "module TopModule(input logic clk, output logic busy, "
            "output logic [2:0] attempts_used, wait_count, output logic success_out);\n"
            "always_ff @(posedge clk) begin busy <= 1; attempts_used <= attempts_used + 1; "
            "wait_count <= 0; success_out <= 0; end\nendmodule\n")
        self.assertEqual(check_retry_public_state_ownership(
            good, "TopModule", ["retry_controller"]).status, "passed")
        self.assertIsNone(check_retry_public_state_ownership(
            bad, "TopModule", []))

    def test_retry_count_starting_at_one_cannot_compare_strictly_with_retry_limit(self):
        prompt = ("max_retries means retries after the initial attempt, so issue exactly "
                  "1 + max_retries attempts.")
        bad = ("module TopModule(input logic clk);\n"
               "logic [2:0] retry_count, max_retries_latched;\n"
               "always_ff @(posedge clk) begin\n"
               "  retry_count <= 3'b001;\n"
               "  if (retry_count < max_retries_latched) retry_count <= retry_count + 1;\n"
               "end\nendmodule\n")
        result = check_retry_attempt_bound(
            bad, prompt, ["retry_controller"])
        self.assertEqual(result.status, "failed")
        self.assertEqual(result.evidence["diagnostic_code"],
                         "FODEX-STATIC-RETRY-BOUND-001")
        good = bad.replace("retry_count < max_retries_latched",
                           "retry_count <= max_retries_latched")
        self.assertEqual(check_retry_attempt_bound(
            good, prompt, ["retry_controller"]).status, "passed")
        commuted = bad.replace(
            "retry_count < max_retries_latched",
            "retry_count < (3'd1 + max_retries_latched)")
        self.assertEqual(check_retry_attempt_bound(
            commuted, prompt, ["retry_controller"]).status, "passed")
        extra_retry = commuted.replace(
            "retry_count < (3'd1 + max_retries_latched)",
            "retry_count <= (3'd1 + max_retries_latched)")
        extra_result = check_retry_attempt_bound(
            extra_retry, prompt, ["retry_controller"])
        self.assertEqual(extra_result.status, "failed")
        self.assertEqual(extra_result.evidence["diagnostic_code"],
                         "FODEX-STATIC-RETRY-BOUND-001")
        self.assertIn("one extra retry", extra_result.summary)
        pulse_only = (
            "module TopModule(input logic clk, output logic attempt_pulse);\n"
            "always_ff @(posedge clk) attempt_pulse <= 1'b1;\nendmodule\n")
        self.assertEqual(check_retry_attempt_bound(
            pulse_only, prompt, ["retry_controller"]).status, "passed")
        shadow = bad.replace(
            "retry_count <= 3'b001;",
            "logic_placeholder <= 3'b001;").replace(
            "retry_count < max_retries_latched",
            "retry_count < (max_retries_latched + 1)")
        shadow_result = check_retry_attempt_bound(
            shadow, prompt, ["retry_controller"])
        self.assertEqual(shadow_result.status, "failed")
        self.assertEqual(shadow_result.evidence["diagnostic_code"],
                         "FODEX-STATIC-RETRY-COUNT-INIT-001")
        mirrored_public = bad.replace(
            "retry_count", "current_attempts_used").replace(
            "module TopModule(input logic clk);",
            "module TopModule(input logic clk, output logic [2:0] attempts_used);")
        mirror_result = check_retry_attempt_bound(
            mirrored_public, prompt, ["retry_controller"])
        self.assertEqual(mirror_result.status, "failed")
        self.assertEqual(mirror_result.evidence["diagnostic_code"],
                         "FODEX-STATIC-RETRY-COUNT-MIRROR-001")

        timeout_only = (
            "module TopModule(input logic clk, input logic [2:0] timeout_limit, "
            "output logic [2:0] attempts_used, wait_count);\n"
            "always_ff @(posedge clk) begin attempts_used <= 1; "
            "if (wait_count < timeout_limit) wait_count <= wait_count + 1; end\n"
            "endmodule\n")
        missing = check_retry_attempt_bound(
            timeout_only, prompt, ["retry_controller"])
        self.assertEqual(missing.status, "failed")
        self.assertEqual(missing.evidence["diagnostic_code"],
                         "FODEX-STATIC-RETRY-PATH-MISSING-001")
        self.assertNotIn("wait_count`, but that used-attempt", missing.summary)

    def test_retry_controller_must_latch_both_explicit_limits(self):
        prompt = "Accepted start latches both limits for the active transaction."
        bad = (
            "module TopModule(input logic clk, input logic [1:0] max_retries, "
            "input logic [2:0] timeout_limit, output logic busy);\n"
            "always_ff @(posedge clk) begin if (timeout_limit == 0) busy <= 0; end\n"
            "endmodule\n")
        result = check_retry_latched_limits(
            bad, prompt, ["retry_controller"])
        self.assertEqual(result.status, "failed")
        self.assertEqual(result.evidence["diagnostic_code"],
                         "FODEX-STATIC-RETRY-LIMIT-LATCH-001")
        self.assertIn("`max_retries`", result.summary)
        self.assertIn("`timeout_limit`", result.summary)

        good = bad.replace(
            "output logic busy);",
            "output logic busy); logic [1:0] saved_max_retries; "
            "logic [2:0] saved_timeout_limit;").replace(
            "always_ff @(posedge clk) begin if (timeout_limit == 0)",
            "always_ff @(posedge clk) begin saved_max_retries <= max_retries; "
            "saved_timeout_limit <= timeout_limit; if (saved_timeout_limit == 0)")
        self.assertEqual(check_retry_latched_limits(
            good, prompt, ["retry_controller"]).status, "passed")
        self.assertIsNone(check_retry_latched_limits(bad, prompt, []))

        single_prompt = "If start is 1, latch max_retries for this operation."
        single_bad = (
            "module TopModule(input logic clk, input logic [1:0] max_retries, "
            "output logic [2:0] attempts_used);\n"
            "always_ff @(posedge clk) begin "
            "if (attempts_used <= max_retries) attempts_used <= attempts_used + 1; "
            "end\nendmodule\n")
        single_result = check_retry_latched_limits(
            single_bad, single_prompt, ["retry_controller"])
        self.assertEqual(single_result.status, "failed")
        self.assertEqual(single_result.evidence["diagnostic_code"],
                         "FODEX-STATIC-RETRY-LIMIT-LATCH-001")
        self.assertIn("`max_retries` is never latched", single_result.summary)
        single_good = single_bad.replace(
            "output logic [2:0] attempts_used);",
            "output logic [2:0] attempts_used); logic [1:0] max_retries_latched;").replace(
            "always_ff @(posedge clk) begin ",
            "always_ff @(posedge clk) begin max_retries_latched <= max_retries; ").replace(
            "attempts_used <= max_retries)",
            "attempts_used <= max_retries_latched)")
        self.assertEqual(check_retry_latched_limits(
            single_good, single_prompt, ["retry_controller"]).status, "passed")

    def test_retry_busy_events_stay_scoped_and_timeout_can_retry(self):
        idle_prompt = "Idle ignores response and cancel. Busy handles timeout."
        bad_scope = (
            "module TopModule(input logic clk, rst_n, cancel, response_valid, "
            "output logic busy, done_pulse);\n"
            "always_ff @(posedge clk) begin if (!rst_n) begin busy <= 0; end "
            "else begin done_pulse <= 0; if (cancel) begin busy <= 0; "
            "done_pulse <= 1; end end end\nendmodule\n")
        scope = check_retry_idle_scope(bad_scope, idle_prompt, ["retry_controller"])
        self.assertEqual(scope.status, "failed")
        self.assertEqual(scope.evidence["diagnostic_code"],
                         "FODEX-STATIC-RETRY-IDLE-SCOPE-001")
        good_scope = bad_scope.replace(
            "if (cancel) begin", "if (!busy) begin if (1'b0) busy <= 1; end "
            "else if (cancel) begin")
        self.assertEqual(check_retry_idle_scope(
            good_scope, idle_prompt, ["retry_controller"]).status, "passed")

        timeout_prompt = "A failed response or timeout retries while below the bound."
        bad_timeout = (
            "module TopModule(input logic clk, output logic busy, done_pulse, "
            "attempt_pulse, output logic [2:0] attempts_used, wait_count);\n"
            "logic [2:0] saved_timeout; always_ff @(posedge clk) begin "
            "if (wait_count == saved_timeout) begin busy <= 0; done_pulse <= 1; end "
            "end endmodule\n")
        timeout = check_retry_timeout_path(
            bad_timeout, timeout_prompt, ["retry_controller"])
        self.assertEqual(timeout.status, "failed")
        self.assertEqual(timeout.evidence["diagnostic_code"],
                         "FODEX-STATIC-RETRY-TIMEOUT-PATH-001")
        good_timeout = bad_timeout.replace(
            "busy <= 0; done_pulse <= 1;",
            "if (attempts_used < 3) begin attempts_used <= attempts_used + 1; "
            "attempt_pulse <= 1; end else begin busy <= 0; done_pulse <= 1; end")
        self.assertEqual(check_retry_timeout_path(
            good_timeout, timeout_prompt, ["retry_controller"]).status, "passed")

    def test_retry_event_pulses_clear_on_idle_no_start_edge(self):
        prompt = (
            "attempt_pulse and done_pulse default to 0 on each non-reset edge "
            "and are asserted only for single-cycle events.")
        bad = (
            "module TopModule(input logic clk, rst_n, start, cancel, "
            "output logic busy, attempt_pulse, done_pulse);\n"
            "always_ff @(posedge clk) begin\n"
            "  if (!rst_n) begin busy <= 0; attempt_pulse <= 0; done_pulse <= 0; end\n"
            "  else begin\n"
            "    if (!busy) begin\n"
            "      if (start) begin busy <= 1; attempt_pulse <= 1; done_pulse <= 0; end\n"
            "    end else begin\n"
            "      attempt_pulse <= 0; done_pulse <= 0;\n"
            "      if (cancel) begin busy <= 0; done_pulse <= 1; end\n"
            "    end\n"
            "  end\n"
            "end\nendmodule\n")
        result = check_retry_event_pulse_defaults(
            bad, prompt, "TopModule", ["retry_controller"])
        self.assertEqual(result.status, "failed")
        self.assertEqual(result.evidence["diagnostic_code"],
                         "FODEX-STATIC-RETRY-PULSE-CLEAR-001")
        self.assertIn("`attempt_pulse`", result.summary)
        self.assertIn("`done_pulse`", result.summary)

        good = bad.replace(
            "  else begin\n    if (!busy)",
            "  else begin\n    attempt_pulse <= 0; done_pulse <= 0;\n    if (!busy)")
        self.assertEqual(check_retry_event_pulse_defaults(
            good, prompt, "TopModule", ["retry_controller"]).status, "passed")

        branch_clear = bad.replace(
            "end\n    end else begin",
            "end else begin attempt_pulse <= 0; done_pulse <= 0; end\n"
            "    end else begin", 1)
        self.assertEqual(check_retry_event_pulse_defaults(
            branch_clear, prompt, "TopModule", ["retry_controller"]).status,
            "passed")
        self.assertIsNone(check_retry_event_pulse_defaults(
            bad, prompt, "TopModule", []))


    def test_retry_accepted_start_must_clear_previous_success(self):
        prompt = "Clear success_out on every accepted start and on failed completion."
        header = ("module TopModule(input logic clk, input logic start, "
                  "output logic busy, attempt_pulse, success_out);\n")
        bad = (header + "always_ff @(posedge clk) begin\n"
               "  if (!busy) begin\n"
               "    if (start) begin busy <= 1'b1; attempt_pulse <= 1'b1; end\n"
               "  end\nend\nendmodule\n")
        result = check_retry_start_clears_result(
            bad, prompt, ["retry_controller"])
        self.assertEqual(result.status, "failed")
        self.assertEqual(result.evidence["diagnostic_code"],
                         "FODEX-STATIC-RETRY-START-CLEAR-001")
        good = bad.replace(
            "busy <= 1'b1; attempt_pulse <= 1'b1;",
            "busy <= 1'b1; attempt_pulse <= 1'b1; success_out <= 1'b0;")
        self.assertEqual(check_retry_start_clears_result(
            good, prompt, ["retry_controller"]).status, "passed")
        aliased = good.replace(
            "output logic busy, attempt_pulse, success_out);",
            "output logic busy, attempt_pulse, success_out);\nlogic result_reg;\n"
            "assign success_out = result_reg;").replace(
            "success_out <= 1'b0;", "result_reg <= 1'b0;")
        self.assertEqual(check_retry_start_clears_result(
            aliased, prompt, ["retry_controller"]).status, "passed")
        self.assertIsNone(check_retry_start_clears_result(bad, prompt, []))
        for wording in (
                "Clear success_out on new start.",
                "Accepted start latches both limits, sets busy, and clears success_out."):
            with self.subTest(wording=wording):
                self.assertEqual(check_retry_start_clears_result(
                    bad, wording, ["retry_controller"]).status, "failed")

    def test_retry_terminal_bound_must_clear_explicit_wait_state(self):
        prompt = (
            "At the bound, complete failed, reset wait_count to 0, and pulse "
            "done_pulse. Retain attempts_used after completion.")
        bad = (
            "module TopModule(input logic clk, input logic rst_n, "
            "output logic busy, done_pulse, output logic [2:0] attempts_used, "
            "output logic [2:0] wait_count);\n"
            "logic current_busy; logic [2:0] current_wait_count; "
            "logic [2:0] current_attempts_used; logic [1:0] max_retries;\n"
            "assign busy = current_busy; assign wait_count = current_wait_count;\n"
            "always_ff @(posedge clk) begin\n"
            "  if (!rst_n) begin current_busy <= 0; current_wait_count <= 0; "
            "done_pulse <= 0; end else begin\n"
            "    done_pulse <= 0;\n"
            "    if (current_attempts_used < (max_retries + 1)) begin\n"
            "      current_attempts_used <= current_attempts_used + 1; "
            "current_wait_count <= 0;\n"
            "    end else begin current_busy <= 0; done_pulse <= 1; end\n"
            "  end\nend\nendmodule\n")
        result = check_retry_terminal_wait_clear(
            bad, prompt, ["retry_controller"])
        self.assertEqual(result.status, "failed")
        self.assertEqual(result.evidence["diagnostic_code"],
                         "FODEX-STATIC-RETRY-WAIT-CLEAR-001")
        self.assertIn("current_wait_count", result.summary)

        explicit = bad.replace(
            "current_busy <= 0; done_pulse <= 1;",
            "current_busy <= 0; current_wait_count <= 0; done_pulse <= 1;")
        self.assertEqual(check_retry_terminal_wait_clear(
            explicit, prompt, ["retry_controller"]).status, "passed")

        defaulted = bad.replace(
            "done_pulse <= 0;\n",
            "done_pulse <= 0; current_wait_count <= 0;\n")
        self.assertEqual(check_retry_terminal_wait_clear(
            defaulted, prompt, ["retry_controller"]).status, "passed")
        self.assertIsNone(check_retry_terminal_wait_clear(
            bad, "Completion pulses done.", ["retry_controller"]))

    def test_semantic_failure_uses_existing_static_repair_route(self):
        prompt = "rst_n is an active-low synchronous reset."
        code = ("module TopModule(input logic clk, input logic rst_n, output logic q);\n"
                "always_ff @(posedge clk or negedge rst_n) begin\n"
                "if (!rst_n) q <= 0; else q <= 1; end\nendmodule\n")
        results = review_semantics(
            code, prompt, "TopModule", features=["sequential"])
        observation = static_observation(
            "attempt_001", "c" * 64,
            type("R", (), {"status": "passed", "evidence": {},
                             "retryable": False, "summary": "ok"})(),
            type("R", (), {"status": "passed", "evidence": {},
                             "retryable": False, "summary": "ok"})(),
            semantic_results=results, source=code)
        failed = [gate for gate in observation["gates"]
                  if gate["status"] == "failed"]
        self.assertEqual([gate["name"] for gate in failed],
                         ["reset_event_control"])
        self.assertEqual(next_stage(
            "static_check", observation, round_number=1, round_limit=2,
            remaining_s=10), "error_memory_retrieval")


if __name__ == "__main__":
    unittest.main()
