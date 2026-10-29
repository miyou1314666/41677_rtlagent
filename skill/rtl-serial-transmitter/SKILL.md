---
name: rtl-serial-transmitter
description: Preserve captured serial frame order, sampling boundaries, counters and completion pulses.
---

# rtl-serial-transmitter

Audience: the competition RTL agent during generation or candidate-owned repair.

## Model Instructions

Derive frame fields, lengths and transmission order from the specification.
Map each transmitted position to its field and bit. Derive termination from
the required length or end condition.

Define state and input conditions for request acceptance, input consumption
and bit emission. Identify events that may occur on the same edge. Sample each
input on its specified event.

Give each counter one meaning and size it for every reachable value, including
a stored terminal count. Distinguish current and next values in comparisons.

Scope each hold or stall to its specified states and signals. Preserve each
signal's update condition when combining branches. Resolve simultaneous writes
to the same signal by the specified priority; preserve independent updates.
When pause affects only busy work, derive separate events inside the required
reset/abort priority: `idle_accept = !busy && start` and
`busy_advance = busy && !pause`. An idle start is still accepted when pause=1.
Do not place idle acceptance under a global `else if (pause)` hold. If the task
instead pauses acceptance too, include pause there explicitly. Keep pulse clearing
on its required edges even when the active-work branch holds.

For packed frames, size each concatenation operand and verify the total width.
Use a one-bit expression or signal for each parity bit.

Clear pulses on their specified clearing edges. Assert each pulse on its
enabled event according to the specified priority.

Check simultaneous controls at acceptance, first emission, field transitions
and completion. Verify the resulting output values, final-bit duration and
post-transfer behavior.

## Maintainer Reference

Routing and dependencies are declared in [the domain catalog](../domain-skills.json).
The host loads this body only after a relevant feature match or an explicit
knowledge dependency. Original task requirements take precedence over any
conditional example. This section is excluded from model context.
