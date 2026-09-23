`timescale 1ns/1ps
module tb_mod10_pulse;
    reg clk = 1'b0;
    reg rst = 1'b0;
    reg clear = 1'b0;
    reg en = 1'b0;
    wire [3:0] count;
    wire tick;
    reg [3:0] expected_count = 4'd0;
    reg expected_tick = 1'b0;
    integer checks = 0;
    integer i;

    mod10_pulse dut (
        .clk(clk), .rst(rst), .clear(clear), .en(en), .count(count), .tick(tick)
    );
    always #5 clk = ~clk;

    task automatic step(input bit next_rst, input bit next_clear, input bit next_en);
        @(negedge clk);
        rst = next_rst;
        clear = next_clear;
        en = next_en;
        @(posedge clk);
        if (next_rst || next_clear) begin
            expected_count = 4'd0;
            expected_tick = 1'b0;
        end else if (!next_en) begin
            expected_tick = 1'b0;
        end else if (expected_count == 4'd9) begin
            expected_count = 4'd0;
            expected_tick = 1'b1;
        end else begin
            expected_count = expected_count + 4'd1;
            expected_tick = 1'b0;
        end
        #1;
        if (count !== expected_count || tick !== expected_tick)
            $fatal(1, "mismatch at check %0d: count %0d/%0d tick %b/%b",
                   checks, count, expected_count, tick, expected_tick);
        if (count > 4'd9)
            $fatal(1, "count outside legal range: %0d", count);
        checks = checks + 1;
        $display("TRACE time_ns=%0d rst=%b clear=%b en=%b count=%0d tick=%b",
                 $time, rst, clear, en, count, tick);
    endtask

    initial begin
        step(1, 1, 1);              // reset has highest priority
        repeat (3) step(0, 0, 0);  // hold at zero
        repeat (9) step(0, 0, 1);  // reach nine
        step(0, 0, 0);              // hold at nine
        step(0, 0, 1);              // wrap and pulse
        step(0, 0, 0);              // pulse clears without enable
        repeat (4) step(0, 0, 1);
        step(0, 1, 1);              // clear wins over enable
        repeat (30) step(0, 0, 1); // three complete wrap cycles
        repeat (9) step(0, 0, 1);
        step(0, 1, 1);              // clear at terminal count
        repeat (9) step(0, 0, 1);
        step(1, 1, 1);              // reset at terminal count
        for (i = 0; i < 40; i = i + 1)
            step(i == 23, i % 13 == 4, i % 4 != 0);
        $display("CHECKS=%0d", checks);
        $display("FODEX_TB_PASS");
        $finish;
    end

    initial begin
        #3000;
        $fatal(1, "watchdog: simulation did not finish");
    end
endmodule
