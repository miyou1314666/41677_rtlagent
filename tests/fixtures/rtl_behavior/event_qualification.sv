// Independent sampled-event example. Variants 2..4 are deliberate faults.
module event_qualification #(parameter integer IMPLEMENTATION = 0) (
    input wire clk, reset, sample_enable, level_mode, sample,
    output reg accepted
);
    reg previous;
    wire qualifies = level_mode ? sample : (sample && !previous);
    always @(posedge clk) begin
        if (reset) begin
            previous <= 1'b0;
            accepted <= 1'b0;
        end else begin
            accepted <= 1'b0;
            if (sample_enable) begin
                previous <= sample;
                if (IMPLEMENTATION == 0 || IMPLEMENTATION == 4)
                    accepted <= qualifies;
                else if (IMPLEMENTATION == 1) begin
                    if (level_mode) accepted <= sample;
                    else if (!previous) accepted <= sample;
                end else if (IMPLEMENTATION == 2)
                    accepted <= sample && !previous;
                else if (IMPLEMENTATION == 3)
                    accepted <= sample;
            end
            if (IMPLEMENTATION == 4) previous <= sample;
        end
    end
endmodule
