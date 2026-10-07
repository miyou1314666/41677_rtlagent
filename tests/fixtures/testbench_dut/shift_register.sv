module TopModule(input clk,rst_n,input [3:0] si,output reg [7:0] q,output reg [3:0] so);
always @(posedge clk or negedge rst_n)
 if(!rst_n) begin q<=0;so<=0;end
 else begin so<=q[7:4];q<={q[3:0],si};end
endmodule
