module TopModule (
    input clk,
    input reset,
    input [1:0] cmd,
    input [7:0] data,
    input serial_in,
    output reg [7:0] q
);

always @(posedge clk) begin
    if (reset) begin
        q <= 8'b0;
    end else begin
        case (cmd)
            2'b00: begin
                // Hold state, no change
            end
            2'b01: begin
                q <= data;
            end
            2'b10: begin
                q <= {q[7], q[7:1]};
            end
            2'b11: begin
                q <= {q[6:0], q[7]};
            end
        endcase
    end
endmodule
