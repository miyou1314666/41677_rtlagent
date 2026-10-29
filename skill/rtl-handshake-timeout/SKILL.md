---
name: rtl-handshake-timeout
description: Apply the specified next-elapsed live-limit timeout and acknowledgement priority contract.
---

# rtl-handshake-timeout

Audience: the competition RTL agent during generation or candidate-owned repair.

## Model Instructions

For a next-elapsed timeout with idle/start, busy, ack priority and retained result,
use one clocked owner and the public `busy`, `done_pulse`, `success`, and `elapsed`
as the state. Do not add an FSM, a shadow counter or registered limit/output
mirrors. Adapt names and reset timing to the original task. Reset every specified
output. The recipe below assumes live limits, ack before timeout, zero-limit
completion on a busy edge, and retained elapsed on ack/zero-limit termination.
Use it only for those behaviors; preserve explicitly different task priorities,
limit sampling and result retention. Inside the non-reset arm, first default `done_pulse <= 0`, then use:

```systemverilog
if (!busy) begin
    if (start) begin
        busy <= 1'b1;
        success <= 1'b0;
        elapsed <= '0;
    end
end else if (ack) begin
    busy <= 1'b0;
    done_pulse <= 1'b1;
    success <= 1'b1;
end else if (timeout_limit == 0) begin
    busy <= 1'b0;
    done_pulse <= 1'b1;
    success <= 1'b0;
end else begin
    elapsed <= elapsed + 1'b1;
    if (elapsed + 1'b1 == timeout_limit) begin
        busy <= 1'b0;
        done_pulse <= 1'b1;
        success <= 1'b0;
    end
end
```

Both the register and boundary decision use the same next value. Size that
value explicitly to the task's elapsed range, including its required overflow
behavior; do not compare a wider sum while storing a truncated next count. This finishes
limit one on the first busy edge and limit N on its Nth non-ack edge. Idle ignores
ack and retains success/elapsed until accepted start or reset; busy ignores start.
Keep the input live unless the task explicitly requires capturing its limit.
In repair, remove the diagnosed shadow-counter/FSM progression completely before
using this branch structure; do not leave later assignments that override it.

## Maintainer Reference

Routing and dependencies are declared in [the domain catalog](../domain-skills.json).
The host loads this body only after a relevant feature match or an explicit
knowledge dependency. Original task requirements take precedence over any
conditional example. This section is excluded from model context.
