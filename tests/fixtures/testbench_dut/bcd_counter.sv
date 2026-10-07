module TopModule(input clk,rst_n,en,output reg [7:0] q,output reg carry);
reg [7:0] next_decimal;
always @* next_decimal = (q[7:4]*8'd10 + q[3:0]) + 8'd50;
always @(posedge clk or negedge rst_n)
 if(!rst_n) begin q<=0;carry<=0;end
 else if(en && next_decimal>=100) begin
  q<={4'((next_decimal-100)/10),4'((next_decimal-100)%10)};carry<=1;
 end else if(en) begin q<={4'(next_decimal/10),4'(next_decimal%10)};carry<=0;end else carry<=0;
endmodule
