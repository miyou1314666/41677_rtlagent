---
name: rtl-static-check
description: Run conservative text gates on an archived RTL candidate for forbidden external dependencies, supported simple public-interface comparison, and proven narrow source hazards.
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

For a simple ANSI top, the interface gate also rejects a proven body
redeclaration of a port in the module declaration prefix. The prefix scanner can
pass over a simple enum typedef and a variable of that enum type before checking
later `wire`/`reg`/`logic` declarations; nested scopes and complex declarations
remain outside this text rule.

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

### `source_delimiters`

For simple sources without active preprocessor macros, this gate rejects an
unmatched literal parenthesis, bracket or brace after comments, strings and
escaped identifiers are masked. It is a syntax precheck, not a parser; balanced
delimiters do not establish compilability.

### `invalid_procedural_syntax`

This syntax precheck rejects two compiler-invalid forms with direct textual
proof: an explicit event control after `always_comb`/`always_latch`, and a sized
literal whose minus sign appears after its base specifier such as `8'd-128`.
Other syntax remains for the configured compiler.

### `transparent_latch_structure`

When the task explicitly requires a transparent or level-sensitive latch, this
gate rejects an `always`/`always_ff` process with a `posedge` or `negedge` event.
An edge-triggered gate samples once and cannot implement transparency while the
gate remains asserted. The repair must replace the whole storage process with
`always_latch` without an event control, or an equivalent level-sensitive event
list; reset, transparent assignment and omitted hold branch remain task-defined.

### `uncommitted_next_state`

For a sequential candidate that declares the conventional `state, next_state`
pair, assigns `next_state`, and branches or cases on `state`, this gate rejects
the proven absence of `state <= next_state`/`state = next_state`. Repair by adding
one clocked commit after the required reset priority, or remove `next_state` and
update `state` directly; do not leave the FSM permanently at its reset state.

### `one_cycle_done_pulse_clear`

When the contract explicitly clears `done_pulse` on every other edge/cycle or by
default, this gate follows a one-level output alias. It rejects an idle/no-start
path that retains a completed high pulse and two identical conditions where a
later nonblocking zero overwrites the intended high assignment. Repair with one
unconditional non-reset default clear followed by event-only high overrides.

### `handshake_timeout_progress`

When completion is defined by the next `elapsed` value equalling
`timeout_limit`, this gate rejects an elapsed output that is only cleared/held,
or a separate shadow counter that is incremented while sampled-old shadow data
is copied to `elapsed` and compared to the limit.
Compute one widened next-elapsed expression, register it, and compare that same
value, while preserving limit-zero and acknowledgement priority requirements.
It also rejects incrementing elapsed while comparing its sampled-old value alone.
The shadow may be assigned from elapsed plus one rather than from itself; it is
still old when read by another nonblocking assignment on the same edge.
A zero-based shadow initialized on accepted start also lags on its first busy
edge when copied to elapsed, regardless of textual assignment order. A lookahead
counter initialized to one is outside this zero-based pattern.

### `handshake_timeout_busy_hold`

For the explicit next-elapsed timeout that ignores start while busy, this gate
rejects an unconditional non-reset `busy <= 0` when the recognizable busy arm
has no write that can retain busy high. Only the pulse gets an unconditional
zero default; waiting state must hold busy until acknowledgement or timeout.

### `handshake_timeout_limit_use`

For an explicit next-elapsed timeout, this gate rejects the proven absence of a
nonzero-limit path when every limit use is only a simple copy or a test against
zero. Limits one and two must complete on different busy edges. Simple aliases
are followed; any remaining expression using the limit defers to behavioral
verification. Macro-dependent sources remain outside this text proof.

### `serial_transmitter_progress`

When the contract explicitly requires an accepted byte to present `data[0]`
immediately and then transmit captured bits LSB-first, this gate rejects reading
the newly captured nonblocking payload on the accepting edge and a captured-data
bit selector whose index is never assigned. Launch directly from live `data[0]`,
then use one initialized and incremented index/count for the remaining full-cycle
bits before completion.

### Stateful source-hazard gates

The host also records these narrow checks through `agent.verification.rtl`:

- `reset_event_control` applies only when the problem explicitly identifies a
  reset as synchronous. It rejects that reset's edge in an `always` event list.
  The bounded applicability accepts either `rst is an active-...` wording or an
  explicit active-high/low timing phrase with exactly one simple reset-named
  input port; ambiguous reset ports remain unknown.
- `cleared_output_values` applies only when a sequential contract explicitly
  says reset/clear "either clears" named public outputs. It follows a simple
  continuous alias one level and rejects a proven nonzero literal assigned to
  that output state in either control branch.
- `arithmetic_right_shift_signedness` applies only to an affirmed
  arithmetic/signedness task that explicitly requests a signed arithmetic right
  shift. It rejects a direct `unsigned_input >>> amount`, whose left operand
  still selects zero fill, and requests an operand cast such as `$signed(data)`.
  A dual-mode design with an explicit `$signed(input) >>> amount` arithmetic
  path may retain an unsigned zero-filling shift for its logical path. A
  dual-mode design that uses unsigned `>>` but contains no signed shift, signed
  alias, or explicit sign-bit fill is rejected as a logical-only encoding.
- `same_edge_next_shadow` applies to a non-pipelined sequential contract that
  explicitly associates updates with an edge. In one clocked process it rejects
  the recognizable `next_x <= expression; x <= next_x` form for a public `x`
  or its one-level continuous state alias: both right-hand sides sample old
  state, so the public result is delayed. Tasks that explicitly require pipeline
  latency are left to behavioral verification.
- `priority_selection_encoding` applies only to explicit combinational priority
  contracts. For a highest-numbered priority encoder it rejects independent
  high-to-low asserted-bit assignments whose later low bit overwrites the
  winner, plus the equivalent descending zero-test fallback chain. For a
  cyclic round-robin contract with equal-width `request`/`grant`, it rejects a
  binary index assigned to the whole one-hot grant vector and a pointer advanced
  from its old start instead of the granted requester. It also rejects a fixed
  `request[index]` scan that never derives the tested index from the current
  pointer; the same winning cyclic index must drive grant and pointer advance.
  For the four-requester/two-bit form it rejects a later wrap assignment guarded
  by the sampled-old pointer after an otherwise correct selected-index advance.
- `bcd_increment_encoding` applies only to an explicit packed two-digit BCD
  increment contract. It rejects an invalid-digit branch that asserts carry and
  a direct packed-byte `bcd + 1`, which makes 09 become 0A rather than 10.
- `gray_uses_new_binary` applies only when the task explicitly requires the
  reflected Gray encoding of the new registered binary value. Within a supported
  branch it rejects updating binary while deriving registered gray from the
  sampled-old binary instead of the shared new value.
- `mixed_output_drivers` rejects supported public outputs that have both a
  direct continuous assignment and a procedural assignment, or assignments
  from two literal `always*` processes. A simple continuous output alias is
  followed one level; simple internal `logic`/`reg` declarations are also
  rejected when two literal processes write the same retained signal. One
  result lists every proven conflict so a repair cannot
  silently spend one round per redundant driver.
- `sequence_match_reachability` applies only to affirmed sequence detectors.
  It rejects a match pulse guarded by a history/prefix register already equaling
  the complete literal pattern, because that omits the current accepted bit and
  delays the pulse. It also handles a simple identifier case selector, literal
  case labels, and exclusively known-literal assignments: if the pulse-producing
  label is never assigned, that branch is provably unreachable. Computed,
  symbolic, enum and next-state encodings are otherwise deferred rather than
  guessed.
- `memory_read_write_exclusion` applies only to affirmed memory tasks that
  explicitly require synchronous read and write-first behavior. It rejects a
  balanced write `if` whose immediate `else` contains the normal memory read,
  when the write arm has no independent normal read.
- `elastic_consume_first` applies only to an affirmed one-entry ready/valid
  task. It rejects a registered `in_ready`, a balanced consume-first branch
  that clears the slot-valid state before an `else if` input-accept arm, or a
  later consume-clear branch that overrides the accepted replacement. It also
  rejects the proven one-cycle lag from copying separately nonblocking-updated
  internal valid or data registers into `out_valid` or `out_data`.
- `two_entry_fifo_structure` applies only to an affirmed exact two-entry FIFO.
  It rejects an undriven public `level`, registered `in_ready`, the truncating
  capacity literal `2'h10`, declaration-initialized push/pop events, raw
  `in_valid && out_ready` transfer control without both handshake qualifiers,
  and recognized full/simultaneous branches that write `in_data` to head while
  retaining the old tail. For a balanced recognizable head/tail `if/else`
  implementation, it additionally requires empty push-only to write head and
  full pop-only to move tail into head; other encodings remain unproven.
- `retry_undriven_state` applies only to affirmed retry-controller tasks. It
  rejects a simple module-scope internal `logic` value that is read but has no
  assignment in the candidate. It also rejects used but undeclared semantic
  shadows with `current_`, `latched_` or `saved_` names tied to retry state.
- `retry_attempt_bound` applies only when a retry task explicitly states the
  `1 + max_retries` contract. It rejects a used-attempt counter initialized to
  one but compared strictly below the unadjusted latched retry limit, a
  non-strict comparison against the already adjusted `1 + limit` that permits
  one extra attempt, and a comparison counter that is never initialized for the
  initial attempt. It recognizes `count <= limit`, `count < limit + 1`, and
  `count < 1 + limit` as the equivalent valid forms.
  When no semantic attempt/retry/used counter comparison exists, it also rejects
  a used-attempt value initialized to one but never incremented for any retry;
  pulse outputs and timeout-only comparisons are not treated as attempt counters.
- `retry_latched_limits` applies when the prompt explicitly requires one named
  retry limit or both limits to be latched. It rejects each required missing
  input-to-retained-state assignment and recognized control conditions that
  bypass an existing latch to compare a live limit input.
- `retry_idle_scope` applies only when the prompt explicitly says idle ignores
  response and cancel. Within a balanced synchronous-reset non-reset body it
  rejects a top-level cancel/response/timeout branch that is neither nested
  under busy nor an `else if` arm following the idle branch.
- `retry_event_pulse_defaults` applies only when the retry contract explicitly
  says `attempt_pulse` and `done_pulse` default low on every non-reset edge. For
  a balanced synchronous-reset idle/start shape, it rejects a proven idle
  no-start path that has neither a dominating non-reset zero default, an idle
  zero default, nor an explicit no-start zero assignment. This catches a done
  pulse retained after completion without claiming arbitrary FSM coverage.
- `retry_timeout_path` applies only when the prompt explicitly says a failed
  response or timeout retries. It rejects a recognized timeout body that always
  clears busy and pulses done without any retry increment or attempt pulse.
- `retry_public_state_ownership` applies only to affirmed retry-controller
  tasks. It rejects a public retained output that procedurally samples an
  internal value which is itself nonblocking-updated, including a state-derived
  registered `busy`; this proven mirror exposes the old value for an edge and
  can override a branch result.
- `retry_terminal_wait_clear` applies only when the prompt explicitly requires
  `wait_count` to reset to zero at the failed retry bound. In a balanced
  attempt-limit `if` with an immediate terminal `else`, it rejects a branch that
  clears busy and pulses done but neither clears the public/directly aliased wait
  state nor inherits an earlier zero default on that same open control path.
- `retry_start_clears_result` applies only when a retry task explicitly requires
  `success_out` to clear on an accepted/new start, including either subject-verb
  order in the prompt. It rejects a balanced accepted
  start branch that sets busy and issues the initial attempt but does not clear
  the sole public or directly aliased retained success state.

The balanced scans support only literal parentheses and `begin`/`end` blocks;
preprocessor-dependent, generate, alias-heavy and algebraically equivalent
forms remain for compilation and behavioral verification. A pass establishes
only that the exact rejected source pattern was absent.

## StaticObservation

The host records the gates that actually ran. Gate diagnostics have a bounded
summary and attempt reference. Conditional anti-pattern gates also
record a stable `diagnostic_code` and source `location`; `requirement_ids` remain
empty.

The model-facing projection keeps the first failed gate's location but includes
the bounded summaries and diagnostic codes of every currently failed static gate.
The repair is therefore asked to remove all independently proven current faults
in one child; this does not merge Vivado diagnostics or infer additional causes.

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
The optional semantic gates establish only absence of their exact rejected
patterns; functional behavior, Vivado compilation, simulation and synthesis
remain unestablished.

See the exact [StaticObservation handoff](references/handoff.md). The broader
lint and parameterized-interface discussion in
[check interpretation](references/checks.md) describes future-capability or
review guidance; it does not add gates to the current runtime.
