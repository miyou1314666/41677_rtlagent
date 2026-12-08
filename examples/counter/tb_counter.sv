`timescale 1ns/1ps
module tb_counter;
    reg clk = 0;
    reg rst = 1;
    reg en = 0;
    wire [3:0] count;
    reg [3:0] expected = 0;
    integer checks = 0;
    integer i;

    counter dut (.clk(clk), .rst(rst), .en(en), .count(count));
    always #5 clk = ~clk;

    task automatic step(input bit reset_value, input bit enable_value);
        @(negedge clk);
        rst = reset_value;
        en = enable_value;
        @(posedge clk);
        if (reset_value)
            expected = 0;
        else if (enable_value)
            expected = expected + 1'b1;
        #1;
        if (count !== expected)
            $fatal(1, "count mismatch: expected=%0d actual=%0d", expected, count);
        checks = checks + 1;
    endtask

    initial begin
        step(1, 0);
        for (i = 0; i < 20; i = i + 1) step(0, 1);
        for (i = 0; i < 4; i = i + 1) step(0, 0);
        step(1, 1);
        step(0, 0);
        for (i = 0; i < 40; i = i + 1) step(0, (i % 3 != 0));
        $display("CHECKS=%0d", checks);
        $display("FODEX_TB_PASS");
        $finish;
    end

    initial begin
        #2000;
        $fatal(1, "watchdog: simulation did not finish");
    end
endmodule
