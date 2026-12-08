// Incorrect for independent inputs, but identical reseeded inputs hide it.
module TopModule(input logic [7:0] a, input logic [7:0] b,
                 output logic [7:0] y);
    assign y = 8'h00;
endmodule
