module TopModule(
    input logic clk, rst_n, clear, event_valid,
    output logic [7:0] count,
    output logic overflow_pulse
);
    logic [7:0] next_count;
    logic next_overflow_pulse;
    always_ff @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin count <= 0; overflow_pulse <= 0; end
        else if (clear) begin count <= 0; overflow_pulse <= 0; end
        else begin count <= next_count; overflow_pulse <= next_overflow_pulse; end
    end
    always_comb begin
        next_overflow_pulse = 0;
        if (event_valid) begin
            if (count == 8'hFF) next_overflow_pulse = 1;
            else next_count = count + 1;
        end else next_count = count;
    end
endmodule
