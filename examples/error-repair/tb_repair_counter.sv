`timescale 1ns/1ps

module tb_repair_counter;
    reg clk = 1'b0;
    reg rst = 1'b1;
    reg en = 1'b0;
    wire [3:0] count;
    integer checks = 0;

    repair_counter dut (
        .clk(clk),
        .rst(rst),
        .en(en),
        .count(count)
    );

    always #5 clk = ~clk;

    task automatic step_and_check;
        input rst_value;
        input en_value;
        input [3:0] expected;
        begin
            @(negedge clk);
            rst = rst_value;
            en = en_value;
            @(posedge clk);
            #1;
            if (count !== expected)
                $fatal(1, "count mismatch: expected=%0d actual=%0d", expected, count);
            checks = checks + 1;
        end
    endtask

    initial begin
        step_and_check(1'b1, 1'b0, 4'd0);
        step_and_check(1'b0, 1'b1, 4'd1);
        step_and_check(1'b0, 1'b1, 4'd2);
        step_and_check(1'b0, 1'b0, 4'd2);
        step_and_check(1'b1, 1'b0, 4'd0);

        $display("CHECKS=%0d", checks);
        $display("FODEX_TB_PASS");
        $finish;
    end

    initial begin
        #1000;
        $fatal(1, "simulation watchdog timeout");
    end
endmodule
