module mod10_pulse (
    input  wire       clk,
    input  wire       rst,
    input  wire       clear,
    input  wire       en,
    output reg  [3:0] count,
    output reg        tick
);
    always @(posedge clk) begin
        if (rst) begin
            count <= 4'd0;
            tick  <= 1'b0;
        end else if (clear) begin
            count <= 4'd0;
            tick  <= 1'b0;
        end else if (en && count == 4'd9) begin
            count <= 4'd0;
            tick  <= 1'b1;
        end else begin
            if (en)
                count <= count + 4'd1;
            tick <= 1'b0;
        end
    end
endmodule
