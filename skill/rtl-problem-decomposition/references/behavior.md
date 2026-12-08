# Behavioral Reading Guide (Future Semantic Parser Guidance)

This is design and review guidance for a future semantic parser. The current
host does not perform these table, waveform, timing or behavior transformations;
its actual line-based handoff is defined in the parent `SKILL.md`.

## Data Operations and Selection

Record the numeric meaning of each operation: set-bit count, parity, signed or
unsigned arithmetic, carry, overflow, truncation and ordering. For byte reversal,
track byte positions and ordering within each byte separately.

For priority selection, identify which match wins and the no-match result.
For independently active conditions, retain all required contributions. Check
boundary values derived from the operation, including zero and terminal values.

## Tables, Maps and Circuit Connections

Read table axes, printed bit labels and symbol legends before interpreting cells.
A Karnaugh map may use a nonstandard column permutation. Map each cell to its
input combination, preserving explicit don't-cares and required values.

Distinguish present-state and next-state columns. For transition-only tasks,
record the combinational relationship between state inputs and next-state outputs.
Preserve externally visible encodings and the supported domain, including multiple
active state bits when specified.

For a requested subcircuit, keep its interface separate from the surrounding
circuit. Record selector-to-input mappings and supplied component restrictions.
Associate each helper's equation or waveform with that helper, then trace the
stated connections to the public outputs.

## Storage, Initialization and Control

Extract clock edge, reset synchrony, polarity and value independently. Distinguish
initial state, runtime reset and synchronous loading. An initial value remains
part of the requirement even when there is no reset port.

For a latch, identify the transparent level and hold interval. Preserve an
explicitly required coding construct as a structural requirement. For registers,
identify the sampling event and the output's observation time.

Enumerate specified control encodings and simultaneous-control priorities.
For example, "reset takes priority over enable; hold when disabled" gives a hold
condition of reset inactive AND enable inactive. Keep that condition with the
hold requirement. Preserve separate hold encodings in direction controls.

## Counters and Timebases

Record legal range, encoding, digit order, terminal transition and visible enable
outputs. Identify whether a flag describes current state or an update event.
For cascaded counters, retain each digit's update condition and the relationships
between rollovers.

Use the specified timebase. An externally supplied once-per-second enable is
separate from the faster clock. For clock displays, distinguish hour wrap from
the AM/PM transition and preserve reset priority when enable is inactive.

## Streams and Multi-Phase Operations

For each phase, record entry, consumed inputs, ignored inputs, duration, outputs
and exit. Distinguish framing markers from payload, retain payload bit order,
and preserve malformed-frame recovery and earliest accepted next transaction.

Attach output validity to the data requirement. If data is specified only while
`done` is asserted, that window defines the obligation. Preserve whether completion
is a pulse or a level held until acknowledgement, and when recognition restarts.

Express durations relative to the specified acceptance or phase-entry event.
Retain formula offsets and units. Check examples against the general formula and
record a material timing ambiguity when the full statement cannot resolve it.

## Spatial Updates

Extract coordinate-to-vector mapping, neighborhood, boundary topology and update
frequency. Distinguish toroidal wrap from zero padding. A simultaneous generation
uses the same prior grid for every cell. Record synchronous loading separately
from ordinary evolution.

## Resolve Uncertainty

| Situation | Reading result |
| --- | --- |
| Complete prose interface without a separate file | Use the prose contract |
| Unspecified internal encoding | Leave the implementation choice open |
| Explicit output don't-care window | Retain the window's unconstrained meaning |
| Multiple implementations fit all waveform observations | Retain common behavior and relevant alternatives |
| Conflicting obligations for the same event | Check priority and context, then record any remaining conflict |
| Required behavior remains unspecified | Identify the exact gap and its effect on generation |

Use this review to clarify the task, keeping a concise record of uncertainty only
where it affects observable behavior or the required interface.
