// Clocked read_first reference, matching read_latency=1/committed.
module TopModule(input clk,rst_n,wen,input [1:0] wa,input [7:0] wd,
                 input ren,input [1:0] ra,output reg [7:0] q);
reg [7:0] storage[0:3];
always @(posedge clk) if(wen) storage[wa]<=wd;
always @(posedge clk or negedge rst_n) if(!rst_n) q<=0; else if(ren) q<=storage[ra];
endmodule
