`timescale 1ns/1ps
module tb;
    parameter integer IMPLEMENTATION = 0;
    reg [4:0] payload;
    reg decode;
    reg [2:0] position;
    wire [4:0] contribution;
    integer file_handle, fields, raw_value, decode_value, position_value, expected;
    integer cases = 0, mismatches = 0;
    transformed_operand #(.IMPLEMENTATION(IMPLEMENTATION)) dut (.*);
    initial begin
        file_handle = $fopen("vectors.txt", "r");
        if (!file_handle) $fatal(1, "VECTOR_FILE_MISSING");
        while (!$feof(file_handle)) begin
            fields = $fscanf(file_handle, "%d %d %d %d\n",
                             raw_value, decode_value, position_value, expected);
            if (fields != 4) $fatal(1, "MALFORMED_VECTOR");
            payload = raw_value;
            decode = decode_value;
            position = position_value;
            #1;
            cases = cases + 1;
            if (contribution !== expected[4:0]) begin
                mismatches = mismatches + 1;
                if (mismatches <= 8)
                    $display("MISMATCH raw=%0d decode=%0d position=%0d expected=%0d actual=%0d",
                             raw_value, decode_value, position_value, expected, contribution);
            end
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
