module TopModule(input clk,rst_n,start,pause,output reg [7:0] value,output done,output reg busy);
reg [1:0] done_left;
reg pending_reload;
assign done=(done_left!=0);
always @(posedge clk or negedge rst_n)
 if(!rst_n) begin value<=0;busy<=0;done_left<=0;pending_reload<=0;end
 else begin
  if(done_left>0) done_left<=done_left-1'b1;
  if(start) begin value<=3;busy<=1;done_left<=0;pending_reload<=0;end
  else if(!pause && busy) begin
   if(pending_reload) begin value<=3;pending_reload<=0;end
   else if(value<=1) begin value<=0;done_left<=2;pending_reload<=1;end
   else value<=value-1'b1;
  end
 end
endmodule
