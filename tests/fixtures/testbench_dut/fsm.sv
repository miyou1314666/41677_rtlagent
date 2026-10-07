module TopModule(input clk,rst_n,input [1:0] cmd,input flag,
                 output reg [1:0] state,output reg enter_s2);
always @(posedge clk or negedge rst_n)
 if(!rst_n) begin state<=0;enter_s2<=0;end
 else begin
  enter_s2<=0;
  case(state)
   0:if(cmd==1) state<=1;
   1:if(flag) begin state<=2;enter_s2<=1;end
   2:if(cmd==2) state<=0;
  endcase
 end
endmodule
