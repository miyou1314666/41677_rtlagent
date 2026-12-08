"""Materialize independent ReferenceModule models for the built-in 30-task suite.

These developer-evaluation references are never loaded by the competition
runtime or placed under ``skill/``.  They exist only to build a local Vivado
judge for the coding-agent-authored ``official-30`` suite.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path


REFERENCES = {
"t01_comb_transform_raw_checksum": r'''
module ReferenceModule(input logic [15:0] word_in, input logic swap_bytes,
 input logic invert_low, output logic [15:0] transformed, output logic [7:0] raw_checksum);
 logic [15:0] selected;
 always_comb begin
  selected = swap_bytes ? {word_in[7:0],word_in[15:8]} : word_in;
  transformed = {selected[15:8], invert_low ? ~selected[7:0] : selected[7:0]};
  raw_checksum = word_in[15:8] ^ word_in[7:0];
 end
endmodule
''',
"t02_comb_signed_saturating_add": r'''
module ReferenceModule(input logic signed [7:0] a, input logic signed [7:0] b,
 output logic signed [7:0] y, output logic overflow);
 logic signed [8:0] sum;
 always_comb begin
  sum = a + b; overflow = 1'b0;
  if (sum > 9'sd127) begin y = 8'sd127; overflow = 1'b1; end
  else if (sum < -9'sd128) begin y = -8'sd128; overflow = 1'b1; end
  else y = sum[7:0];
 end
endmodule
''',
"t03_sync_low_mod10_counter": r'''
module ReferenceModule(input logic clk,input logic rst_n,input logic load,input logic en,
 input logic dir,input logic [3:0] load_value,output logic [3:0] count,output logic wrap_pulse);
 always_ff @(posedge clk) begin
  if (!rst_n) begin count<=0; wrap_pulse<=0; end
  else if (load) begin count <= load_value <= 9 ? load_value : 0; wrap_pulse<=0; end
  else if (en && dir) begin wrap_pulse <= count==9; count <= count==9 ? 0 : count+1; end
  else if (en) begin wrap_pulse <= count==0; count <= count==0 ? 9 : count-1; end
  else wrap_pulse<=0;
 end
endmodule
''',
"t04_sync_high_saturating_accumulator": r'''
module ReferenceModule(input logic clk,input logic rst,input logic en,input logic subtract,
 input logic [7:0] operand,output logic [7:0] acc,output logic sat_pulse);
 logic [8:0] total;
 always_ff @(posedge clk) begin
  if (rst) begin acc<=0; sat_pulse<=0; end
  else if (!en) sat_pulse<=0;
  else if (!subtract) begin
   total = {1'b0,acc}+{1'b0,operand};
   if (total>255) begin acc<=255; sat_pulse<=1; end
   else begin acc<=total[7:0]; sat_pulse<=0; end
  end else if (operand>acc) begin acc<=0; sat_pulse<=1; end
  else begin acc<=acc-operand; sat_pulse<=0; end
 end
endmodule
''',
"t05_async_low_reloadable_downcounter": r'''
module ReferenceModule(input logic clk,input logic rst_n,input logic load,input logic en,
 input logic [7:0] load_value,output logic [7:0] count,output logic done_pulse);
 always_ff @(posedge clk or negedge rst_n) begin
  if (!rst_n) begin count<=0; done_pulse<=0; end
  else if (load) begin count<=load_value; done_pulse<=0; end
  else if (en && count!=0) begin done_pulse<=count==1; count<=count-1; end
  else done_pulse<=0;
 end
endmodule
''',
"t06_async_high_shift_valid": r'''
module ReferenceModule(input logic clk,input logic rst,input logic en,input logic serial_in,
 output logic [7:0] q,output logic valid);
 always_ff @(posedge clk or posedge rst) begin
  if (rst) begin q<=0; valid<=0; end
  else if (en) begin q<={q[6:0],serial_in}; valid<=1; end
 end
endmodule
''',
"t07_sync_depth5_memory": r'''
module ReferenceModule(input logic clk,input logic rst,input logic we,input logic [2:0] waddr,
 input logic [7:0] wdata,input logic [2:0] raddr,output logic [7:0] rdata);
 logic [7:0] mem [0:4];
 always_ff @(posedge clk) begin
  if (rst) rdata<=0;
  else begin
   if (raddr<=4) begin
    if (we && waddr<=4 && waddr==raddr) rdata<=wdata; else rdata<=mem[raddr];
   end else rdata<=0;
   if (we && waddr<=4) mem[waddr]<=wdata;
  end
 end
endmodule
''',
"t08_async_low_transparent_latch": r'''
module ReferenceModule(input logic rst_n,input logic gate,input logic [7:0] d,output logic [7:0] q);
 always_latch begin if (!rst_n) q<=0; else if (gate) q<=d; end
endmodule
''',
"t09_async_low_elastic_buffer": r'''
module ReferenceModule(input logic clk,input logic rst_n,input logic in_valid,
 output logic in_ready,input logic [7:0] in_data,output logic out_valid,
 input logic out_ready,output logic [7:0] out_data);
 assign in_ready = !out_valid || out_ready;
 always_ff @(posedge clk or negedge rst_n) begin
  if (!rst_n) begin out_valid<=0; out_data<=0; end
  else if (in_ready) begin out_valid<=in_valid; if (in_valid) out_data<=in_data; end
 end
endmodule
''',
"t10_sync_overlapping_1011_detector": r'''
module ReferenceModule(input logic clk,input logic rst,input logic en,input logic bit_in,
 output logic match_pulse);
 logic [2:0] history;
 always_ff @(posedge clk) begin
  if (rst) begin history<=0; match_pulse<=0; end
  else if (en) begin match_pulse<={history,bit_in}==4'b1011; history<={history[1:0],bit_in}; end
  else match_pulse<=0;
 end
endmodule
''',
"t11_sync_retry_controller": r'''
module ReferenceModule(input logic clk,input logic rst_n,input logic start,
 input logic [1:0] max_retries,input logic attempt_done,input logic success,input logic cancel,
 output logic busy,output logic attempt_pulse,output logic done_pulse,
 output logic success_out,output logic [2:0] attempts_used);
 logic [1:0] saved_retries;
 always_ff @(posedge clk) begin
  if (!rst_n) begin busy<=0;attempt_pulse<=0;done_pulse<=0;success_out<=0;attempts_used<=0;saved_retries<=0; end
  else begin
   attempt_pulse<=0; done_pulse<=0;
   if (!busy) begin
    if (start) begin busy<=1;attempt_pulse<=1;success_out<=0;attempts_used<=1;saved_retries<=max_retries; end
   end else if (cancel) begin busy<=0;done_pulse<=1;success_out<=0;
   end else if (attempt_done && success) begin busy<=0;done_pulse<=1;success_out<=1;
   end else if (attempt_done && attempts_used < ({1'b0,saved_retries}+1'b1)) begin
    attempts_used<=attempts_used+1'b1;attempt_pulse<=1;
   end else if (attempt_done) begin busy<=0;done_pulse<=1;success_out<=0; end
  end
 end
endmodule
''',
"t12_sync_gated_rise_counter": r'''
module ReferenceModule(input logic clk,input logic rst,input logic sample_en,input logic level_in,
 output logic [3:0] rise_count,output logic rise_pulse);
 logic previous;
 always_ff @(posedge clk) begin
  if (rst) begin rise_count<=0;rise_pulse<=0;previous<=0; end
  else if (sample_en) begin rise_pulse<=!previous && level_in; if (!previous && level_in) rise_count<=rise_count+1'b1; previous<=level_in; end
  else rise_pulse<=0;
 end
endmodule
''',
"t13_comb_priority_encoder": r'''
module ReferenceModule(input logic [7:0] req,output logic valid,output logic [2:0] index);
 always_comb begin valid=|req;index=0; casex(req)
  8'b1xxxxxxx:index=7;8'b01xxxxxx:index=6;8'b001xxxxx:index=5;8'b0001xxxx:index=4;
  8'b00001xxx:index=3;8'b000001xx:index=2;8'b0000001x:index=1;default:index=0; endcase end
endmodule
''',
"t14_comb_masked_merge_popcount": r'''
module ReferenceModule(input logic [15:0] a,input logic [15:0] b,input logic [15:0] mask,
 output logic [15:0] y,output logic [4:0] replaced_count);
 integer k; always_comb begin y=(a&~mask)|(b&mask);replaced_count=0;for(k=0;k<16;k=k+1)replaced_count=replaced_count+mask[k];end
endmodule
''',
"t15_comb_bcd_increment": r'''
module ReferenceModule(input logic [7:0] bcd,input logic enable,output logic [7:0] next_bcd,output logic carry);
 always_comb begin carry=0;next_bcd=bcd;
  if (bcd[7:4]>9 || bcd[3:0]>9) next_bcd=0;
  else if (enable && bcd==8'h99) begin next_bcd=0;carry=1;end
  else if (enable && bcd[3:0]==9) next_bcd={bcd[7:4]+1'b1,4'h0};
  else if (enable) next_bcd={bcd[7:4],bcd[3:0]+1'b1};
 end
endmodule
''',
"t16_sync_loadable_updown_counter": r'''
module ReferenceModule(input logic clk,input logic rst,input logic load,input logic en,input logic dir,
 input logic [7:0] load_value,output logic [7:0] count,output logic wrap_pulse);
 always_ff @(posedge clk) begin
  if(rst)begin count<=0;wrap_pulse<=0;end else if(load)begin count<=load_value;wrap_pulse<=0;end
  else if(en&&dir)begin wrap_pulse<=count==255;count<=count+1'b1;end
  else if(en)begin wrap_pulse<=count==0;count<=count-1'b1;end else wrap_pulse<=0;
 end
endmodule
''',
"t17_async_low_sampled_edge_detector": r'''
module ReferenceModule(input logic clk,input logic rst_n,input logic sample_en,input logic signal_in,
 output logic rise_pulse,output logic fall_pulse);
 logic previous; always_ff @(posedge clk or negedge rst_n) begin
  if(!rst_n)begin previous<=0;rise_pulse<=0;fall_pulse<=0;end
  else if(sample_en)begin rise_pulse<=!previous&&signal_in;fall_pulse<=previous&&!signal_in;previous<=signal_in;end
  else begin rise_pulse<=0;fall_pulse<=0;end end
endmodule
''',
"t18_sync_retriggerable_pulse_stretcher": r'''
module ReferenceModule(input logic clk,input logic rst,input logic trigger,input logic [2:0] length,
 output logic active,output logic [2:0] remaining);
 always_ff @(posedge clk) begin
  if(rst)begin active<=0;remaining<=0;end
  else if(trigger)begin active<=length!=0;remaining<=length;end
  else if(active&&remaining==1)begin active<=0;remaining<=0;end
  else if(active)remaining<=remaining-1'b1;else remaining<=0;
 end
endmodule
''',
"t19_async_high_toggle_register": r'''
module ReferenceModule(input logic clk,input logic rst,input logic en,input logic toggle,
 output logic q,output logic changed_pulse);
 always_ff @(posedge clk or posedge rst) begin
  if(rst)begin q<=0;changed_pulse<=0;end else if(en&&toggle)begin q<=~q;changed_pulse<=1;end else changed_pulse<=0;
 end
endmodule
''',
"t20_sync_four_state_controller": r'''
module ReferenceModule(input logic clk,input logic rst,input logic start,input logic step,input logic abort,
 output logic [3:0] state,output logic done_pulse);
 always_ff @(posedge clk) begin
  if(rst)begin state<=4'b0001;done_pulse<=0;end else begin done_pulse<=0;case(state)
   4'b0001:if(start)state<=4'b0010;
   4'b0010:if(abort)state<=4'b0001;else if(step)state<=4'b0100;
   4'b0100:if(abort)state<=4'b0001;else if(step)state<=4'b1000;
   4'b1000:if(abort)state<=4'b0001;else if(step)begin state<=4'b0001;done_pulse<=1;end
   default:state<=4'b0001;endcase end end
endmodule
''',
"t21_sync_binary_gray_counter": r'''
module ReferenceModule(input logic clk,input logic rst_n,input logic en,output logic [3:0] binary,output logic [3:0] gray);
 logic [3:0] next_binary; always_comb next_binary=binary+1'b1;
 always_ff @(posedge clk) begin if(!rst_n)begin binary<=0;gray<=0;end else if(en)begin binary<=next_binary;gray<=next_binary^(next_binary>>1);end end
endmodule
''',
"t22_sync_running_parity": r'''
module ReferenceModule(input logic clk,input logic rst,input logic clear,input logic valid,input logic [7:0] data,
 output logic parity,output logic [7:0] byte_count);
 always_ff @(posedge clk) begin if(rst||clear)begin parity<=0;byte_count<=0;end else if(valid)begin parity<=parity^(^data);byte_count<=byte_count+1'b1;end end
endmodule
''',
"t23_async_low_watchdog": r'''
module ReferenceModule(input logic clk,input logic rst_n,input logic en,input logic kick,input logic [7:0] limit,
 output logic [7:0] count,output logic expired_pulse);
 always_ff @(posedge clk or negedge rst_n) begin
  if(!rst_n)begin count<=0;expired_pulse<=0;end else if(kick)begin count<=0;expired_pulse<=0;end
  else begin expired_pulse<=0;if(en)begin if(limit==0)count<=0;else if(({1'b0,count}+1'b1)>={1'b0,limit})begin count<=0;expired_pulse<=1;end else count<=count+1'b1;end end end
endmodule
''',
"t24_sync_minmax_tracker": r'''
module ReferenceModule(input logic clk,input logic rst,input logic clear,input logic valid,input logic [7:0] data,
 output logic have_value,output logic [7:0] minimum,output logic [7:0] maximum);
 always_ff @(posedge clk) begin if(rst||clear)begin have_value<=0;minimum<=0;maximum<=0;end
  else if(valid&&!have_value)begin have_value<=1;minimum<=data;maximum<=data;end
  else if(valid)begin if(data<minimum)minimum<=data;if(data>maximum)maximum<=data;end end
endmodule
''',
"t25_sync_round_robin_arbiter": r'''
module ReferenceModule(input logic clk,input logic rst,input logic [3:0] request,input logic advance,
 output logic [3:0] grant,output logic grant_valid);
 logic [1:0] pointer;integer k;integer idx;
 always_comb begin grant=0;grant_valid=0;for(k=0;k<4;k=k+1)begin idx=(pointer+k)%4;if(!grant_valid&&request[idx])begin grant[idx]=1;grant_valid=1;end end end
 always_ff @(posedge clk)begin if(rst)pointer<=0;else if(advance&&grant_valid)begin case(grant)4'b0001:pointer<=1;4'b0010:pointer<=2;4'b0100:pointer<=3;default:pointer<=0;endcase end end
endmodule
''',
"t26_sync_serial_transmitter": r'''
module ReferenceModule(input logic clk,input logic rst_n,input logic start,input logic [7:0] data,
 output logic tx,output logic busy,output logic done_pulse);
 logic [7:0] captured;logic [2:0] index;
 always_ff @(posedge clk)begin if(!rst_n)begin tx<=1;busy<=0;done_pulse<=0;captured<=0;index<=0;end
  else begin done_pulse<=0;if(!busy)begin tx<=1;if(start)begin captured<=data;index<=0;tx<=data[0];busy<=1;end end
  else if(index==7)begin tx<=1;busy<=0;done_pulse<=1;end else begin index<=index+1'b1;tx<=captured[index+1'b1];end end end
endmodule
''',
"t27_comb_barrel_shifter": r'''
module ReferenceModule(input logic [15:0] data,input logic [3:0] amount,input logic right,input logic arithmetic_mode,output logic [15:0] y);
 always_comb begin if(!right)y=data<<amount;else if(arithmetic_mode)y=$signed(data)>>>amount;else y=data>>amount;end
endmodule
''',
"t28_sync_moving_sum_four": r'''
module ReferenceModule(input logic clk,input logic rst,input logic sample_valid,input logic [7:0] sample,
 output logic [9:0] sum,output logic [2:0] sample_count);
 logic [7:0] samples[0:3];logic [1:0] pointer;integer k;
 always_ff @(posedge clk)begin if(rst)begin sum<=0;sample_count<=0;pointer<=0;for(k=0;k<4;k=k+1)samples[k]<=0;end
  else if(sample_valid)begin samples[pointer]<=sample;pointer<=pointer+1'b1;if(sample_count<4)begin sum<=sum+sample;sample_count<=sample_count+1'b1;end else sum<=sum-samples[pointer]+sample;end end
endmodule
''',
"t29_async_low_saturating_event_counter": r'''
module ReferenceModule(input logic clk,input logic rst_n,input logic clear,input logic event_valid,
 output logic [7:0] count,output logic overflow_pulse);
 always_ff @(posedge clk or negedge rst_n)begin if(!rst_n)begin count<=0;overflow_pulse<=0;end
  else if(clear)begin count<=0;overflow_pulse<=0;end else begin overflow_pulse<=0;if(event_valid)begin if(count==255)overflow_pulse<=1;else count<=count+1'b1;end end end
endmodule
''',
"t30_sync_handshake_timeout": r'''
module ReferenceModule(input logic clk,input logic rst,input logic start,input logic ack,input logic [7:0] timeout_limit,
 output logic busy,output logic done_pulse,output logic success,output logic [7:0] elapsed);
 logic [8:0] next_elapsed;
 always_ff @(posedge clk)begin if(rst)begin busy<=0;done_pulse<=0;success<=0;elapsed<=0;end
  else if(!busy)begin done_pulse<=0;if(start)begin busy<=1;success<=0;elapsed<=0;end end
  else begin done_pulse<=0;if(ack)begin busy<=0;done_pulse<=1;success<=1;end
   else if(timeout_limit==0)begin busy<=0;done_pulse<=1;success<=0;end
   else begin next_elapsed={1'b0,elapsed}+1'b1;elapsed<=next_elapsed[7:0];if(next_elapsed==timeout_limit)begin busy<=0;done_pulse<=1;success<=0;end end end end
endmodule
''',
}


def materialize(output_root: Path) -> Path:
    output_root.mkdir(parents=True, exist_ok=True)
    tasks = []
    for task_id, source in sorted(REFERENCES.items()):
        task_root = output_root / task_id
        task_root.mkdir(parents=True, exist_ok=True)
        path = task_root / "reference.sv"
        path.write_text(source.strip() + "\n", encoding="utf-8")
        tasks.append({
            "task_id": task_id,
            "reference": path.relative_to(output_root).as_posix(),
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        })
    manifest = {
        "schema_version": 1,
        "suite": "official-30",
        "task_count": len(tasks),
        "tasks": tasks,
    }
    manifest_path = output_root / "manifest.json"
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return manifest_path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-root", type=Path, required=True)
    args = parser.parse_args(argv)
    manifest = materialize(args.output_root.resolve())
    print(manifest)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
