module TopModule(input [5:0] req, input inhibit, output [2:0] index, output valid, output multiple);
    wire [5:0] polarity = 6'b010110;
    wire [5:0] active;
    wire [5:0] eligible_mask;
    wire [5:0] eligible_active;

    assign active = req ^ polarity;
    assign eligible_mask = inhibit ? 6'b111111 & ~6'b000011 : 6'b111111;
    assign eligible_active = active & eligible_mask;

    wire [5:0] priority_order = 6'b100000; // Lane 4 is highest priority (bit 4)
    wire [5:0] priority_mask = 6'b111111;

    wire has_active = |eligible_active;
    wire has_multiple = (eligible_active[4] & eligible_active[0]) |
                        (eligible_active[4] & eligible_active[1]) |
                        (eligible_active[4] & eligible_active[3]) |
                        (eligible_active[4] & eligible_active[5]) |
                        (eligible_active[4] & eligible_active[2]) |
                        (eligible_active[0] & eligible_active[1]) |
                        (eligible_active[0] & eligible_active[3]) |
                        (eligible_active[0] & eligible_active[5]) |
                        (eligible_active[0] & eligible_active[2]) |
                        (eligible_active[1] & eligible_active[3]) |
                        (eligible_active[1] & eligible_active[5]) |
                        (eligible_active[1] & eligible_active[2]) |
                        (eligible_active[3] & eligible_active[5]) |
                        (eligible_active[3] & eligible_active[2]) |
                        (eligible_active[5] & eligible_active[2]);

    wire [2:0] idx;
    assign idx[2:0] = {eligible_active[4], eligible_active[0], eligible_active[1], eligible_active[3], eligible_active[5], eligible_active[2]} ? 
        (eligible_active[4] ? 3'd4 : 
         (eligible_active[0] ? 3'd0 : 
          (eligible_active[1] ? 3'd1 : 
           (eligible_active[3] ? 3'd3 : 
            (eligible_active[5] ? 3'd5 : 3'd2)))) : 3'd0;

    assign valid = has_active;
    assign index = idx;
    assign multiple = has_multiple;
endmodule
