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

### Stateful source-hazard gates

The host also records these narrow checks through `agent.verification.rtl`:

- `reset_event_control` applies only when the problem explicitly identifies a
  reset as synchronous. It rejects that reset's edge in an `always` event list.
- `mixed_output_drivers` rejects supported public outputs that have both a
  direct continuous assignment and a procedural assignment, or assignments
  from two literal `always*` processes. A simple continuous output alias is
  followed one level to reject the same multi-process ownership internally.
  One result lists every proven conflicting public output so a repair cannot
  silently spend one round per redundant driver.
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
  one but compared strictly below the unadjusted latched retry limit, and a
  comparison counter that is never initialized for the initial attempt. When no
  semantic attempt/retry/used counter comparison exists, it also rejects a
  used-attempt value initialized to one but never incremented for any retry;
  timeout-only comparisons are not treated as attempt counters.
- `retry_latched_limits` applies only when the prompt explicitly requires both
  limits to be latched. It rejects either missing input-to-retained-state
  assignment and recognized control conditions that bypass an existing latch to
  compare a live limit input.
- `retry_idle_scope` applies only when the prompt explicitly says idle ignores
  response and cancel. Within a balanced synchronous-reset non-reset body it
  rejects a top-level cancel/response/timeout branch that is neither nested
  under busy nor an `else if` arm following the idle branch.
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
