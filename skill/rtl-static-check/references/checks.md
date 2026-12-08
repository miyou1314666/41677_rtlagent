# Interpreting Static Checks and Future Checkers

Use this reference when interface details or lint findings need more context.
The configured checker's capabilities determine which checks can run. The gate
result records that scope; a richer checklist does not add a parser to the host.
The current runtime has the `source_support`, `interface`, and conditional narrow
source-hazard gates described in the parent `SKILL.md`. These include the existing
`saturating_add_width` and `counter_transition_pulse` checks plus the literal
delimiter, reset-event, explicit cleared-output-value, direct unsigned
arithmetic-right-shift and dual-mode logical-only shift, invalid specialized
event/negative-literal syntax,
output-driver, same-edge nonblocking next-shadow (including one-level public
aliases), packed-BCD increment, new-binary Gray encoding, memory, elastic-buffer
and retry-controller checks, plus narrow asserted/zero-fallback priority-order and round-robin
grant/pointer encodings,
including a literal sequence match-state reachability proof, exact
two-entry FIFO structure, retry public-state mirrors and
latched limits, busy-only event scope, retry-path presence, commuted plus-one retry
bounds with strict/non-strict operator pairing, explicit terminal wait-count
clear, and a proven idle no-start event-pulse
retention path when the prompt requires non-reset defaults. The pulse check accepts
a dominating non-reset zero default, an idle-arm zero default, or an explicit
no-start zero arm; a clear that exists only while busy does not cover the next idle
edge. Hierarchy, parameters and general lint below remain review guidance for a
future or separately configured checker.

## Source and Module Checks

Check the archived file after the host has extracted the code fence. Source
parsing should distinguish comments, strings, identifiers and active declarations.
Preserve the original line mapping when preprocessing is used.

Identify the design top from `ProblemDefinition`, then resolve its hierarchy.
Helper modules in the same source are normal for this project. Count definitions
with a syntax-aware checker when available. The current literal-delimiter precheck
can reject an unmatched parenthesis, bracket or brace in a simple non-macro source.
A separate sequence-only gate rejects a pulse guarded by a history/prefix register
already equaling the full literal pattern, which is one accepted edge late. It can
also prove one match-state case item unreachable when every assignment to the
simple selector is a known literal and none writes that label. Passes do not
establish general compilability, FSM reachability or complete hierarchy resolution.

Classify a missing dependency by what is actually missing:

- Missing helper definition in the candidate: candidate source issue.
- Requested primitive unsupported by the selected device or configured library:
  determine whether the source or configuration conflicts with the stated target.
- Valid source form outside the checker's grammar: unknown check result.
- Missing or changed archive content: internal integrity issue.

The default package contains one source; external headers, memory files and
custom libraries need an explicitly supported dependency path.

## Interface Comparison

Compare interface declarations before interpreting internal arithmetic:

- Packed range, direction and signedness describe the public declaration.
  Equal bit counts alone do not prove equivalent index ranges.
- Signed interpretation in a behavioral requirement can differ from the port's
  declared type. Compare the declaration with the declared interface and leave
  expression semantics to a capable semantic checker or later verification.
- Shared ANSI declarations can carry direction, type and range into later port
  entries. A parser must account for that inheritance.
- A supported ANSI port redeclared in the simple module declaration prefix is a
  compile error. The current conservative scanner also recognizes a simple enum
  typedef and its variable before a later duplicate port declaration.
- Non-ANSI declarations require connecting the port list to body declarations.
- Parameterized widths require the applicable parameter definitions and values.
  Keep the supported parameter range from the problem when reporting coverage.
- Port order matters when specified by the interface contract. Helpers may use
  their own internal connections without changing the public declaration.

When a prose interface is only partially understood, retain the original wording
and state the unresolved fields. A partial extraction supports checks on those
fields, not a complete-interface claim. Report actual differences instead of
rewriting either side during checking.

## Optional Lint Findings

Interpret findings only from the checker that actually ran. Preserve its rule
code, severity, module, source location and diagnostic wording. Use a structured
report when that checker provides one. Keep native rule names; different tools'
rules can cover different cases despite similar names.

Prioritize findings that may affect behavior or synthesis:

| Finding | What to inspect against the requirements |
| --- | --- |
| Width expansion or truncation | Operand sizing, result width, expected overflow and sign extension |
| Undriven signal or incomplete assignment | Required output branches and specified hold/storage behavior |
| Multiple drivers | Driver locations, overlapping written bits and process ownership |
| Inferred latch | Whether level-sensitive storage is required or a combinational assignment is missing |
| Incomplete case | Required input/state domain, default behavior and intentional hold |
| Missing module or port binding | Exact helper definition, instance connection and configured library |
| Unused port or signal | Whether it is required by the external interface or indicates missing logic |

A width warning can describe intentional truncation. A latch warning can
describe an intentional latch. Use the relevant requirement and concrete source
context to distinguish these from defects. Changes in reset polarity, added
reset ports or removed modes alter the design contract and belong outside a
style cleanup.

## Bounded Feedback

Keep the first causal finding, its location and the affected requirement visible.
Group repeated diagnostics only when they have the same code, cause and source
context. Preserve related driver or connection locations when both are needed
to understand the failure. The full report remains in the run archive.

The current handoff has `source_support`, `interface`, and the conditional gates
listed in the parent `SKILL.md` and `handoff.md`. Each optional gate proves only
the absence of its exact rejected source pattern. A future richer checker must
extend the runtime and handoff deliberately before emitting separate `integrity`,
`module_structure` or general lint gates; do not record those names as if they ran
today. The checker reports facts, and the coordinator decides the next stage.
