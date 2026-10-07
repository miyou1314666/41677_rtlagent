// Independently authored from positive/prompts/ex1_prompt.txt.
module TopModule(input [2:0] a, output reg [3:0] y);
always @* case(a)
3'd0:y=4'h2; 3'd1:y=4'h7; 3'd2:y=4'hc; 3'd3:y=4'h0;
3'd4:y=4'hb; 3'd5:y=4'h6; 3'd6:y=4'h8; 3'd7:y=4'h5;
endcase
endmodule
