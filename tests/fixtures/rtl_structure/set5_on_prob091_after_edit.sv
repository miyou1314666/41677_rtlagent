module TopModule (
    input clk,
    input reset,
    input [1:0] cmd,
    input [7:0] data,
    input sample,
    output reg [3:0] q
);

reg [7:0] history;

always @(posedge clk) begin
    if (reset) begin
        history <= 8'h00;
        q <= 4'h00;
    end else begin
        case (cmd)
            2'b00: begin
                // Hold state
                history <= history;
            end
            2'b01: begin
                // Replace history with W (data)
                history <= data;
            end
            2'b10: begin
                // Shift left, discard old bit 7, insert sample XOR old bit 0
                history <= (history << 1) | (sample ^ history[0]);
            end
            2'b11: begin
                // Rotate left
                history <= (history << 1) | (history[7]);
            end
            default: begin
                // Hold state
                history <= history;
            end
        endcase
    end
end

// Compute population count of history
q <= (history[7] ? 4'h1 : 4'h0) +
     (history[6] ? 4'h1 : 4'h0) +
     (history[5] ? 4'h1 : 4'h0) +
     (history[4] ? 4'h1 : 4'h0) +
     (history[3] ? 4'h1 : 4'h0) +
     (history[2] ? 4'h1 : 4'h0) +
     (history[1] ? 4'h1 : 4'h0) +
     (history[0] ? 4'h1 : 4'h0);

endmodule
