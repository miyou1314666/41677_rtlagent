---
name: rtl-sequential-state
description: Preserve clocked ownership, old-value semantics and specified pipeline latency.
---

# rtl-sequential-state

Audience: the competition RTL agent during generation or candidate-owned repair.

## Model Instructions

Give each state variable one clocked owner. Registers triggered only by clock
edges retain their values between the specified edges.
`=` updates the left-hand variable immediately; subsequent statements can read
the new value. `<=` first determines the right-hand value without immediately
updating the left-hand variable; subsequent statements cannot read the new value
scheduled by that assignment before it takes effect.

```verilog
always @(posedge clk) begin
    a <= d;
    b <= a;
end
```

If a=0 and d=1 before the rising edge, `a <= d` captures 1 while a is still 0;
`b <= a` therefore captures 0. After the updates for this edge, a=1 and b=0.
Fixed-bound synthesizable `for` loops do not automatically add clock cycles;
assignments inside the loop follow the same rules.
For count-based decisions, use the pre-update or post-update count as required
by the specification.

Implement ordered operations as next-state phases. If removal precedes allocation
and permits reuse, clear the old object then let allocation write that slot;
an `if (remove) ... else if (allocate)` chain would discard the new object.
Keep old-object priority separate from later allocation. Scope enables/pauses
to specified states; active-work pause must not block idle acceptance unless required.

## Maintainer Reference

Routing and dependencies are declared in [the domain catalog](../domain-skills.json).
The host loads this body only after a relevant feature match or an explicit
knowledge dependency. Original task requirements take precedence over any
conditional example. This section is excluded from model context.
