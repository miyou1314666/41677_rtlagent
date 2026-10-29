---
name: rtl-pulse-timing
description: Preserve one-cycle pulse clearing, acceptance and completion latency including idle edges.
---

# rtl-pulse-timing

Audience: the competition RTL agent during generation or candidate-owned repair.

## Model Instructions

For one-cycle pulses, clear by default before conditional
assertions, including idle edges. Trace acceptance, payload phases and completion
against the required latency; preserve specified idle/busy input handling.
If a pulse must clear on EVERY non-reset clock edge, place its nonblocking zero
default before enable, valid, busy or state branches, and assert it later using
the SAME nonblocking assignment style. Do not mix a scheduled nonblocking clear
with a blocking set to that register: the deferred clear wins. Clearing a pulse
does not authorize clearing other retained outputs. Include a disabled edge and
the edge immediately after an event when tracing the pulse lifetime.

## Maintainer Reference

Routing and dependencies are declared in [the domain catalog](../domain-skills.json).
The host loads this body only after a relevant feature match or an explicit
knowledge dependency. Original task requirements take precedence over any
conditional example. This section is excluded from model context.
