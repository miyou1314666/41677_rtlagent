module TopModule(
    input  logic       clk,
    input  logic       rst,
    input  logic       start,
    input  logic       ack,
    input  logic [7:0] timeout_limit,
    output logic       busy,
    output logic       done_pulse,
    output logic       success,
    output logic [7:0] elapsed
);

    // Register outputs
    always_ff @(posedge clk) begin
        if (rst) begin
            busy <= 1'b0;
            done_pulse <= 1'b0;
            success <= 1'b0;
            elapsed <= 8'b0;
        end else begin
            // Default assignments
            done_pulse <= 1'b0;

            if (!busy) begin
                if (start) begin
                    busy <= 1'b1;
                    success <= 1'b0;
                    elapsed <= 8'b0;
                end
            end else begin
                if (ack) begin
                    busy <= 1'b0;
                    done_pulse <= 1'b1;
                    success <= 1'b1;
                    elapsed <= elapsed;
                end else if (timeout_limit == 8'b0) begin
                    busy <= 1'b0;
                    done_pulse <= 1'b1;
                    success <= 1'b0;
                    elapsed <= 8'b0;
                end else begin
                    elapsed <= elapsed + 1'b1;
                    if (elapsed + 1'b1 == timeout_limit) begin
                        busy <= 1'b0;
                        done_pulse <= 1'b1;
                        success <= 1'b0;
                    end
                end
            end
        end
    end

endmodule
