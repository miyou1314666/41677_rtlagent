module TopModule(
    input logic clk, rst, en, subtract,
    input logic [7:0] operand,
    output logic [7:0] acc,
    output logic sat_pulse
);
    logic [7:0] acc_next;
    logic sat_pulse_next;
    always_ff @(posedge clk) begin
        if (rst) begin acc <= 0; sat_pulse <= 0; end
        else begin acc <= acc_next; sat_pulse <= sat_pulse_next; end
    end
    always_comb begin
        acc_next = acc;
        sat_pulse_next = 0;
        if (en) begin
            if (subtract) begin
                if (operand > acc) begin acc_next = 0; sat_pulse_next = 1; end
                else acc_next = acc - operand;
            end else begin
                logic [8:0] sum_wide;
                sum_wide = {1'b0, acc} + {1'b0, operand};
                if (sum_wide > 9'h1FF) begin
                    acc_next = 8'hFF;
                    sat_pulse_next = 1;
                end else begin
                    acc_next = sum_wide[7:0];
                end
            end
        end
    end
endmodule
