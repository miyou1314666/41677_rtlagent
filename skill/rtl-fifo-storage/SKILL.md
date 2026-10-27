---
name: rtl-fifo-storage
description: Preserve arbitrary-depth FIFO pointer ranges, accepted operations and simultaneous boundary behavior.
---

# rtl-fifo-storage

Audience: the competition RTL agent during generation or candidate-owned repair.

## Model Instructions

Derive accepted events from OLD occupancy and the task's full/empty policy.
Write the complete request predicate: an ordinary stored read is
`read_event = enable && pop_request && old_readable`. `old_readable` alone
does not request a read. For a transactional queue, derive readability from the
OLD committed prefix when specified, not from uncommitted storage or a same-edge
commit. Adapt enable, visibility and bypass/replacement rules to the interface.
Distinguish accepted stored reads/writes from a bypass, when bypass is specified.
Use those actual stored-event flags on every memory, pointer and occupancy
update. A rejected operation leaves those states and its acceptance pulse held
or cleared as required; inspect the action guards as well as flag definitions.
Update occupancy once: stored write only adds one, stored read only subtracts
one, both/neither hold. An empty direct bypass may accept both requests while
performing neither stored action. Permit full replacement only under its stated
policy. Match acceptance pulses to accepted events, including declared bypass.
Map each rejection to its declared status bit index. Apply clear-then-new-error
ordering when specified. Expose occupancy-derived outputs from the committed
count or the same computed next count used by its register, on the required edge.
Preserve combinational head presentation versus registered read response,
read-before-write, empty outputs and accepted-data transforms. Check rejected
empty reads, rejected full writes, simultaneous cases and a complete pointer wrap.

## Maintainer Reference

Routing and dependencies are declared in [the domain catalog](../domain-skills.json).
Only an affirmed FIFO requirement selects this rule; plain ready/valid, RAM or
stack terminology does not. Two-entry FIFO tasks retain their existing scoped
rule. Index bounds are maintained in the shared dependency rather than repeated
here. No reference code or testbench is supplied to the model. This maintenance
section is excluded from model context.
