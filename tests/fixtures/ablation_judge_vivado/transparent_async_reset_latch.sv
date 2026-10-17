module TopModule(
    input  logic       rst_n,
    input  logic       gate,
    input  logic [7:0] d,
    output logic [7:0] q
);

always_comb begin
    if (!rst_n) begin
        q = 8'h00;
    end else if (gate) begin
        q = d;
    end else begin
        q = q;
    end
end

endmodule
