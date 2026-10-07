// Independently authored two-stage enabled chain, both stages sample old state.
module TopModule(input clk, rst_n, en, input [7:0] d, output reg [7:0] q1,q2);
always @(posedge clk or negedge rst_n)
 if (!rst_n) begin q1<=0; q2<=0; end
 else if (en) begin q1<=d; q2<=q1; end
endmodule
