// Ring buffer DUT; independent of the Python reference's list representation.
module TopModule(input clk,reset,input [1:0] cmd,input [7:0] data,
                 output reg [7:0] q,output reg [2:0] count);
reg [7:0] storage[0:3];
reg [1:0] rd,wr;
always @(posedge clk)
 if(reset) begin q<=0;count<=0;rd<=0;wr<=0;end
 else case(cmd)
  2'd1:begin storage[0]<=data;rd<=0;wr<=1;count<=1;end
  2'd2:if(count<4) begin storage[wr]<=data;wr<=wr+1'b1;count<=count+1'b1;end
  2'd3:if(count>0) begin q<=storage[rd];rd<=rd+1'b1;count<=count-1'b1;end
 endcase
endmodule
