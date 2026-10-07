module TopModule(input clk,reset,input [1:0] cmd,input [7:0] data,output reg [7:0] q);
wire [7:0] step = {4'b0,data[3:0]} + 8'd1;
always @(posedge clk)
 if(reset) q<=0;
 else case(cmd)
  2'd0:q<=q;
  2'd1:q<=data;
  2'd2:q<=q+step;
  2'd3:q<=q-step;
 endcase
endmodule
