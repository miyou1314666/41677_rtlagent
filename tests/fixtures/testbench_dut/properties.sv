module TopModule(input clk,rst_n,en,input [2:0] d,input req,
                 output reg [2:0] q,output reg ack,output pulse);
assign pulse=q[0];
always @(posedge clk or negedge rst_n)
 if(!rst_n) begin q<=0;ack<=0;end
 else begin if(en) q<=d;ack<=req;end
endmodule
