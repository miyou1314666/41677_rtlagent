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
            2'h0: begin
                // Hold state
                q <= q;
            end
            2'h1: begin
                // Replace history with W (reversed data)
                history <= {data[0], data[1], data[2], data[3], data[4], data[5], data[6], data[7]};
                q <= (history[7] + history[6] + history[5] + history[4] + history[3] + history[2] + history[1] + history[0]);
            end
            2'h2: begin
                // Shift left, discard old bit 7, insert sample XOR old bit 0 into bit 0
                history <= {history[6:0], sample ^ history[0]};
                q <= (history[7] + history[6] + history[5] + history[4] + history[3] + history[2] + history[1] + history[0]);
            end
            2'h3: begin
                // Rotate left by one
                history <= {history[6:0], history[7]};
                q <= (history[7] + history[6] + history[5] + history[4] + history[3] + history[2] + history[1] + history[0]);
            end
            default: begin
                // Hold state
                q <= q;
            end
        endcase
    end
endmodule
