---
name: rtl-overlapping-1011-example
description: Use the narrow overlapping 1011 detector example only when its exact sampling, reset, pulse and interface contract applies.
---

# rtl-overlapping-1011-example

Audience: the competition RTL agent during generation or candidate-owned repair.

## Model Instructions

For an overlapping `1011` FSM, proper prefixes
are empty, `1`, `10`, `101`: from `101`, zero returns to `10`, while one matches
and retains prefix `1`. This example does not prescribe ports or a fixed module.

The following complete example applies only to an overlapping `1011` detector
with this exact interface, synchronous active-high reset, enabled sampling and
an accepting-edge pulse. Adapt other patterns and contracts from their requirements;
for patterns matching reset padding, track the number of accepted bits.

```systemverilog
module TopModule(
    input  logic clk,
    input  logic rst,
    input  logic en,
    input  logic bit_in,
    output logic match_pulse
);
    logic [2:0] accepted_history;

    always_ff @(posedge clk) begin
        if (rst) begin
            accepted_history <= 3'b000;
            match_pulse      <= 1'b0;
        end else begin
            match_pulse <= 1'b0;
            if (en) begin
                match_pulse      <= ({accepted_history, bit_in} == 4'b1011);
                accepted_history <= {accepted_history[1:0], bit_in};
            end
        end
    end
endmodule
```

## Maintainer Reference

Routing and dependencies are declared in [the domain catalog](../domain-skills.json).
The host loads this body only after a relevant feature match or an explicit
knowledge dependency. Original task requirements take precedence over any
conditional example. This section is excluded from model context.
