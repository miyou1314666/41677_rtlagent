---
name: rtl-static-check
description: Run conservative text gates on an archived RTL candidate for forbidden external dependencies, supported simple public-interface comparison, and proven narrow saturation-width or counter-pulse hazards.
---

# RTL Static Check

Audience: the competition RTL agent after initial generation or repair. The host
executes this stage against the archived candidate; it is not a Verilog parser,
lint run, elaborator or functional checker.

## Inputs

Use the archived UTF-8 candidate source, its attempt ID and SHA-256 identity, the
original problem/interface and `ProblemDefinition.design_top.name`. A repaired
source is a new attempt and receives fresh gates.

The runtime validates the archive record and rereads the archived source before
calling these checks. The `StaticObservation` contains the applicable gates below;
it does not contain a separate archive-integrity or module-hierarchy gate.

## Current Gates

### `source_support`

The text checker masks comments, string literals and escaped identifiers while
preserving offsets, then rejects active uses of:

- `$system`, `$fopen`, `$fclose`, `$fwrite`, `$fread`;
- `$readmemb`, `$readmemh`, `$writememb`, `$writememh`;
- `` `include `` or `DPI`.

This gate only establishes that those recognized host operations and external
dependencies were not found. It does not prove that the source is standalone
under macro expansion or that all helper modules are present.

When this gate fails, the interface gate is not run.

### `interface`

The checker first requires a textual `module <required-top>` occurrence. For an
explicit interface it parses the required top and candidate using the supported
simple ANSI grammar, then compares the resulting dictionaries by port name,
direction, numeric packed-range endpoints and signedness. Port order is not
compared; `wire`, `reg` and `logic` are not treated as public-interface
differences.

When no explicit interface string exists, a complete prompt list is recognized
only when every port line has the form `- input|output|inout name` with an
optional numeric `(N bits)`/`(N 位)` width. That advisory comparison checks name,
direction and bit count only; it does not check signedness or range direction.
A prompt mismatch returns `unknown`, not `failed`.

Unsupported forms return `unknown` for the interface gate and are left for
Vivado. Current unsupported or incomplete areas include symbolic/parameterized
ranges, non-ANSI declarations, parameter contracts, declaration order, helper
hierarchy and general syntax/semantic analysis.

### `saturating_add_width`

This gate runs only when problem decomposition has an affirmed
`saturating_arithmetic` feature. It rejects a deliberately narrow, proven hazard:
two simple unsigned N-bit top-level ports are added directly and that expression
is compared with an all-ones N-bit sized literal. The addition can discard carry
before the comparison, so the diagnostic requests explicit zero extension into
N+1 bits before comparison and narrowing.

The gate masks comments and strings and records a stable diagnostic code and
source line. It does not claim that other saturation implementations are correct.
Signed arithmetic, internal/parameterized operands, casts, concatenations,
temporaries and algebraically different overflow tests remain outside this text
pattern and require later verification.

### `counter_transition_pulse`

This gate runs only when problem decomposition has an affirmed
`counter_rollover` feature and the original problem explicitly requires a named
one-bit output only on the 1-to-0 transition. It rejects one proven hazard: a
flat branch guarded by a positive counter value decrements that counter and
unconditionally assigns the transition-pulse signal to one. That implementation
pulses on 3-to-2 and 2-to-1 as well as 1-to-0.

The checker recognizes only the public count/pulse signals and common exact
`next_*`/`*_next`/`*_reg` aliases that have a simple direct assignment to the
public port. Nested qualification, arbitrary dataflow, different transition
directions and other counter encodings remain outside this text pattern. A pass
proves only that this exact unconditional assignment was not found.

## StaticObservation

The host records the gates that actually ran. Gate diagnostics have a bounded
summary and attempt reference. The two conditional anti-pattern gates also
record a stable `diagnostic_code` and source `location`; `requirement_ids` remain
empty.

Overall status is:

- `failed` when either recorded gate fails;
- otherwise `unavailable` or `unknown` when a gate has that status;
- `passed` only when all recorded gates pass.

A failed result is candidate-owned. `retryable` and `actionable` follow the
underlying gate's retryable flag. Unknown/unavailable results are tool-owned and
not repairable by the current route. Only overall `passed` sets
`eligible_for_vivado = true`.

For compatibility, a pass currently records `scope.established` as
`source_support` and `public_interface`. Interpret `public_interface` only as the
supported comparison described above, especially for prompt-only advisory lists.
The optional saturation and counter gates establish only absence of their exact
rejected patterns; functional behavior, Vivado compilation, simulation and
synthesis remain unestablished.

See the exact [StaticObservation handoff](references/handoff.md). The broader
lint and parameterized-interface discussion in
[check interpretation](references/checks.md) describes future-capability or
review guidance; it does not add gates to the current runtime.
