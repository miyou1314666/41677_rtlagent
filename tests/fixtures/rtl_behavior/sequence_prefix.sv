// Independent overlapping A,B,A detector, A=0 B=1 C=2.
// Implementations 2/3 intentionally violate a different sequence requirement.
module sequence_prefix #(parameter integer IMPLEMENTATION = 0) (
    input wire clk, reset, abort, valid,
    input wire [1:0] token,
    output reg hit
);
    generate
        if (IMPLEMENTATION == 1) begin : accepted_history
            reg [1:0] older, newer, count;
            always @(posedge clk) begin
                hit <= 1'b0;
                if (reset || abort) begin
                    older <= 2'd0;
                    newer <= 2'd0;
                    count <= 2'd0;
                end else if (valid) begin
                    hit <= count == 2 && older == 0 && newer == 1 && token == 0;
                    older <= newer;
                    newer <= token;
                    if (count < 2) count <= count + 1'b1;
                end
            end
        end else begin : prefix_fsm
            reg [1:0] prefix;
            always @(posedge clk) begin
                hit <= 1'b0;
                if (reset || abort) prefix <= 2'd0;
                else if (valid) begin
                    case (prefix)
                        0: prefix <= token == 0 ? 2'd1 : 2'd0;
                        1: begin
                            prefix <= token == 1 ? 2'd2 : token == 0 ? 2'd1 : 2'd0;
                            if (IMPLEMENTATION == 2 && token == 0) hit <= 1'b1;
                        end
                        2: begin
                            hit <= token == 0;
                            prefix <= token == 0 && IMPLEMENTATION != 3 ? 2'd1 : 2'd0;
                        end
                        default: prefix <= 2'd0;
                    endcase
                end
            end
        end
    endgenerate
endmodule
