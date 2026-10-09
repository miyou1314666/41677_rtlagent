`timescale 1ns/1ps
module tb;
    reg clk = 0, reset, sample_enable, level_mode, sample;
    wire [4:0] accepted;
    integer failures [0:4];
    integer fh, fields, r, en, mode, value, expected, i;
    integer cases = 0;
    genvar variant;
    generate for (variant = 0; variant < 5; variant = variant + 1) begin : variants
        event_qualification #(.IMPLEMENTATION(variant)) dut (
            .clk(clk), .reset(reset), .sample_enable(sample_enable),
            .level_mode(level_mode), .sample(sample), .accepted(accepted[variant])
        );
    end endgenerate
    initial begin
        for (i = 0; i < 5; i = i + 1) failures[i] = 0;
        fh = $fopen("vectors.txt", "r");
        if (!fh) $fatal(1, "VECTOR_FILE_MISSING");
        while (!$feof(fh)) begin
            fields = $fscanf(fh, "%d %d %d %d %d\n", r, en, mode, value, expected);
            if (fields != 5) $fatal(1, "MALFORMED_VECTOR");
            clk = 0; reset = r; sample_enable = en; level_mode = mode; sample = value;
            #2; clk = 1; #2;
            for (i = 0; i < 5; i = i + 1)
                if (accepted[i] !== expected[0]) failures[i] = failures[i] + 1;
            cases = cases + 1;
        end
        $fclose(fh);
        for (i = 0; i < 5; i = i + 1)
            $display("EVENT_RESULT variant=%0d cases=%0d mismatches=%0d", i, cases, failures[i]);
        if (cases == 0 || failures[0] != 0 || failures[1] != 0)
            $fatal(1, "CORRECT_IMPLEMENTATION_REJECTED");
        if (failures[2] == 0 || failures[3] == 0 || failures[4] == 0)
            $fatal(1, "MUTANT_ESCAPED");
        $display("EVENT_CHECK_PASS");
        $finish;
    end
    initial begin
        #1000000;
        $fatal(1, "WATCHDOG");
    end
endmodule
