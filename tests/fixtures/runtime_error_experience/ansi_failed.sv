module ansi_fixture(input clk, input d, output q);
    reg q;
    always @(posedge clk) q <= d;
endmodule
