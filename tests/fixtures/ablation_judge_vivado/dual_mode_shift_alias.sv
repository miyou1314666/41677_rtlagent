module TopModule(
    input  logic [15:0] data,
    input  logic [3:0] amount,
    input  logic right,
    input  logic arithmetic_mode,
    output logic [15:0] y
);
    always_comb begin
        if (amount == 0) y = data;
        else if (!right) y = data << amount;
        else if (!arithmetic_mode) y = data >>> amount;
        else begin
            logic [15:0] signed_data;
            signed_data = data;
            y = $signed(signed_data) >>> amount;
        end
    end
endmodule
