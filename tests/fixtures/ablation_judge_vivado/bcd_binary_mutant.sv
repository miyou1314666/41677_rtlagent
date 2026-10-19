// Intentional negative control: packed binary increment fails decimal rollover.
module TopModule(input logic [7:0] bcd, input logic enable,
                 output logic [7:0] next_bcd, output logic carry);
    always_comb begin
        carry = 0;
        next_bcd = bcd;
        if (bcd[7:4] > 9 || bcd[3:0] > 9)
            next_bcd = 0;
        else if (enable)
            next_bcd = bcd + 1;
    end
endmodule
