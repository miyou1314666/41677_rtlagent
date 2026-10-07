module TopModule(input clk,reset,input [1:0] cmd,input [7:0] data,
                 output reg [7:0] remaining,output pulse);
assign pulse = (remaining != 0);
always @(posedge clk)
 if(reset) remaining<=0;
 else case(cmd)
  2'd1:remaining<=data;
  2'd2:if(remaining>0) remaining<=remaining-1'b1;
  2'd3:remaining<=0;
 endcase
endmodule
