---
name: rtl-retry-wait-gap
description: Preserve explicit WAIT/GAP elapsed edges, acknowledgement streaks and same-edge phase/output mapping.
---

# rtl-retry-wait-gap

Audience: the competition RTL agent during generation or candidate-owned repair.

## Model Instructions

For an explicit WAIT/GAP protocol, apply these rules only as specified:
- On entering a phase with zero elapsed edges, count its subsequent edges;
  do not also count the entry edge. For a positive limit N and zero initial
  elapsed count, the Nth counted edge has old elapsed N-1. Handle zero limits
  separately according to the task; do not invent their meaning.
- If success requires K consecutive acknowledged WAIT samples, require ack on
  the current sample as well as the completing streak count. A low ack clears
  the streak and cannot succeed even when K=1. Do not count ack on start or
  GAP-to-WAIT when those edges are explicitly excluded. Apply the stated
  success/expiration/cancel priority.
- For IDLE/WAIT/GAP with req=(phase==WAIT), busy=(phase!=IDLE), either decode
  the registered phase continuously or update registered outputs on the same
  edge as the phase. With registered outputs, assign them in the SAME branch
  as the destination phase: IDLE-to-WAIT and
  GAP-to-WAIT set `req <= 1; busy <= 1;`; WAIT-to-GAP sets
  `req <= 0; busy <= 1;`; any transition to IDLE sets both zero. This includes
  reset, cancel, success and exhausted retries. Hold the phase's values on
  non-transition edges. Do not set outputs only at the top of each old-state
  case arm: `IDLE: if (start) state <= WAIT;` alone leaves outputs in IDLE.
  Clocking a decode of the old phase into an output register adds one cycle
  and violates this mapping. Use one driver per output. These assignments
  apply to this phase-output mapping, not separately specified request pulses.

## Maintainer Reference

Routing and dependencies are declared in [the domain catalog](../domain-skills.json).
The host loads this body only after a relevant feature match or an explicit
knowledge dependency. Original task requirements take precedence over any
conditional example. This section is excluded from model context.
