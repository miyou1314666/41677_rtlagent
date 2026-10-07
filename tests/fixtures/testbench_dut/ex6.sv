module TopModule(input [2:0] a,output [2:0] y);
assign y = a[0] ? (a ^ 3'd5) : (a + 3'd1);
endmodule
