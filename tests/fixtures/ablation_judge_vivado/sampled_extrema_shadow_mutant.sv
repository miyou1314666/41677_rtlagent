module TopModule(
    input logic clk, rst, clear, valid,
    input logic [7:0] data,
    output logic have_value,
    output logic [7:0] minimum, maximum
);
    logic [7:0] lo_state, hi_state;
    always_ff @(posedge clk) begin
        if (rst) begin
            have_value <= 0;
            minimum <= 0;
            maximum <= 0;
        end else if (clear) begin
            have_value <= 0;
            minimum <= 0;
            maximum <= 0;
        end else begin
            if (valid) begin
                if (!have_value) begin
                    have_value <= 1;
                    lo_state <= data;
                    hi_state <= data;
                end else begin
                    if (data < lo_state) lo_state <= data;
                    if (data > hi_state) hi_state <= data;
                end
            end
            minimum <= lo_state;
            maximum <= hi_state;
        end
    end
endmodule
