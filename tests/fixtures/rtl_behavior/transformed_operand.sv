// Independent five-bit arithmetic example; IMPLEMENTATION 2/3 are deliberate faults.
module transformed_operand #(parameter integer IMPLEMENTATION = 0) (
    input wire [4:0] payload,
    input wire decode,
    input wire [2:0] position,
    output wire [4:0] contribution
);
    generate
        if (IMPLEMENTATION == 1) begin : concurrent_correct
            wire [4:0] effective = decode ? payload ^ 5'd9 : payload;
            wire [7:0] product = {5'b0, position} * {3'b0, effective};
            assign contribution = product[4:0];
        end else begin : procedural
            reg [4:0] effective;
            reg [7:0] product;
            always @(*) begin
                effective = payload;
                product = {5'b0, position} * {3'b0, payload};
                if (decode) effective = payload ^ 5'd9;
                if (IMPLEMENTATION == 0)
                    product = {5'b0, position} * {3'b0, effective};
                else if (IMPLEMENTATION == 2)
                    // Wrong operand after the transform.
                    product = {5'b0, position} * {3'b0, payload};
                // IMPLEMENTATION 3 leaves the earlier procedural product stale.
            end
            assign contribution = product[4:0];
        end
    endgenerate
endmodule
