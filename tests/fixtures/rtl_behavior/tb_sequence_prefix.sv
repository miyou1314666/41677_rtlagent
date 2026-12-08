`timescale 1ns/1ps
module tb;
    parameter integer IMPLEMENTATION = 0;
    reg clk = 0;
    reg reset, abort, valid;
    reg [1:0] token;
    wire hit;
    integer file_handle, fields, r, a, v, t, expected;
    integer cases = 0, mismatches = 0;
    sequence_prefix #(.IMPLEMENTATION(IMPLEMENTATION)) dut (.*);
    initial begin
        file_handle = $fopen("vectors.txt", "r");
        if (!file_handle) $fatal(1, "VECTOR_FILE_MISSING");
        while (!$feof(file_handle)) begin
            fields = $fscanf(file_handle, "%d %d %d %d %d\n", r, a, v, t, expected);
            if (fields != 5) $fatal(1, "MALFORMED_VECTOR");
            reset = r;
            abort = a;
            valid = v;
            token = t;
            #1; clk = 1;
            #1; // Sample after nonblocking assignments settle.
            cases = cases + 1;
            if (hit !== expected[0]) begin
                mismatches = mismatches + 1;
                if (mismatches <= 8)
                    $display("MISMATCH edge=%0d reset=%0d abort=%0d valid=%0d token=%0d expected=%0d actual=%0d",
                             cases, r, a, v, t, expected, hit);
            end
            clk = 0;
        end
        $fclose(file_handle);
        $display("BEHAVIOR_RESULT cases=%0d mismatches=%0d", cases, mismatches);
        if (cases == 0 || mismatches != 0) $fatal(1, "BEHAVIOR_REJECTED");
        $display("BEHAVIOR_PASS");
        $finish;
    end
    initial begin
        #10000000;
        $fatal(1, "WATCHDOG");
    end
endmodule
