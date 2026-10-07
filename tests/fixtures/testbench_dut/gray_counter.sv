module TopModule(input clk,rst_n,en,output reg [3:0] q_binary,output [3:0] q_gray);
assign q_gray=q_binary ^ (q_binary>>1);
always @(posedge clk or negedge rst_n) if(!rst_n) q_binary<=0; else if(en) q_binary<=q_binary+1'b1;
endmodule
