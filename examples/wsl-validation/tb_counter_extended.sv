`timescale 1ns/1ps
module tb_counter_extended;
    reg clk = 0;
    reg rst = 1;
    reg en = 0;
    wire [3:0] count;
    integer expected = 0;
    integer checks = 0;
    integer state_value, controls, i, j;
    integer coverage [0:15][0:3];
    reg [31:0] random_state = 32'h5eed1234;
    counter dut (.clk(clk), .rst(rst), .en(en), .count(count));
    always #5 clk = ~clk;

    task automatic step(input bit reset_value, input bit enable_value);
        @(negedge clk);
        rst = reset_value;
        en = enable_value;
        coverage[expected][{reset_value, enable_value}]++;
        @(posedge clk);
        if (reset_value) expected = 0;
        else if (enable_value) expected = (expected + 1) % 16;
        #1;
        if (count !== expected[3:0])
            $fatal(1, "count mismatch: check=%0d expected=%0d actual=%0d", checks, expected, count);
        checks++;
    endtask

    initial begin
        for (i = 0; i < 16; i++)
            for (j = 0; j < 4; j++) coverage[i][j] = 0;
        step(1, 0);
        // Every pre-state and reset/enable combination, including reset priority.
        for (state_value = 0; state_value < 16; state_value++) begin
            for (controls = 0; controls < 4; controls++) begin
                step(1, 0);
                for (j = 0; j < state_value; j++) step(0, 1);
                step(controls[1], controls[0]);
            end
        end
        for (i = 0; i < 256; i++) step(0, 1);
        for (i = 0; i < 64; i++) step(0, 0);
        // Deterministic pseudorandom sequence with an independent integer model.
        for (i = 0; i < 1024; i++) begin
            random_state = random_state ^ (random_state << 13);
            random_state = random_state ^ (random_state >> 17);
            random_state = random_state ^ (random_state << 5);
            step(random_state[7:4] == 0, random_state[0]);
        end
        // A synchronous reset must not change a nonzero output between edges.
        step(1, 0);
        step(0, 1);
        @(negedge clk);
        en = 0;
        rst = 1;
        #1;
        if (count !== 4'd1) $fatal(1, "reset acted before rising edge");
        checks++;
        @(posedge clk);
        #1;
        if (count !== 4'd0) $fatal(1, "synchronous reset did not clear count");
        expected = 0;
        checks++;
        for (i = 0; i < 16; i++)
            for (j = 0; j < 4; j++)
                if (coverage[i][j] == 0) $fatal(1, "uncovered state/control %0d/%0d", i, j);
        $display("STATE_CONTROL_BINS=64/64");
        $display("CHECKS=%0d", checks);
        $display("FODEX_TB_PASS");
        $finish;
    end
    initial begin
        #100000;
        $fatal(1, "watchdog: simulation did not finish");
    end
endmodule
