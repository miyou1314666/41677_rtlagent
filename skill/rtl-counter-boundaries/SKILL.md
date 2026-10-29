---
name: rtl-counter-boundaries
description: Preserve inclusive count ranges, terminal transitions and task-specified pulses.
---

# rtl-counter-boundaries

Audience: the competition RTL agent during generation or candidate-owned repair.

## Model Instructions

Size inclusive counts separately from indices. Derive one effective event from
request, enable, OLD state and higher-priority suppression, including cancel.
Reuse it for the state action, pulse and total; eligibility alone is not an event.
A transition pulse uses the pre-update count and exact boundary; clear on reset,
load, hold and non-target updates. For a non-wrapping counter pulsing only at
1-to-0, inside the accepted decrement use `done_pulse <= (count == 1);`.
Do not equate every decrement or increment with that transition.
Trace old counts 2, 1, and 0: pulses 0, 1, 0.
If cancel suppresses a channel's fire, it also suppresses that fire's contribution
to a shared total. Count retries, gaps and attempts once at their stated event.

## Maintainer Reference

Routing and dependencies are declared in [the domain catalog](../domain-skills.json).
The host loads this body only after a relevant feature match or an explicit
knowledge dependency. Original task requirements take precedence over any
conditional example. This section is excluded from model context.
