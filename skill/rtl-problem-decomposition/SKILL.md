---
name: rtl-problem-decomposition
description: Apply the current deterministic RTL problem parser to infer a simple top/interface, source-grounded requirements, conservative retrieval features, ambiguities, and verification obligations.
---

# RTL Problem Decomposition

Audience: the competition RTL agent after initialization. The host executes this
stage with deterministic Python rules; it does not call a decomposition model.

## Inputs

Read the complete problem string and optional explicit interface string retained
for this run. The explicit interface, when nonempty, is the preferred source for
module and port extraction. The complete original strings remain available to
candidate generation even though the structured decomposition is intentionally
limited.

## Current Parsing Behavior

### Top and simple ports

The parser obtains a top name from the explicit interface, or from the problem
when no interface is supplied. It certifies only a declaration shaped like
`module <name>(...) ;`. Comments, strings and escaped identifiers are masked for
lexical recognition. The supported
comma-separated simple ANSI-style list has:

- `input`, `output` or `inout`, including the SystemVerilog inheritance of
  direction, type, packed range and signedness on following bare names;
- optional `wire`, `reg`, `logic`, `signed` or `unsigned` tokens;
- an optional numeric packed range such as `[7:0]`;
- one plain identifier per list item.

It preserves the extracted item order, range direction and declared signedness,
and rejects duplicate names or partially supported declarations.
It labels only `clk`/`clock` as clock, names containing `reset` or beginning
with `rst` as reset, and all other ports as data. A fully consumed simple ANSI
header records `port_list.completeness=complete`; all fallback paths record
`unconfirmed`. Only a complete parse may be repeated in the compact model view.

If that declaration is not found, the parser can still infer a top from simple
phrases such as `module named X`, `implement module X`, `design module X` or
`write module X`; the name may be bare, backtick-delimited, or enclosed in
matching single or double quotes. With a nonempty explicit interface it also accepts a bare
`module X` as the top. Unsupported or parameterized declarations may therefore
produce a top with an empty `ports` list; this stage does not claim a complete
interface parse.

### Classification and retrieval features

The host scans only the problem text with fixed lexical regular expressions. It
recognizes affirmative occurrences of these features:

`sequential`, `combinational`, `reset`, `counter`, `pipeline`, `handshake`,
`vector_bitwise_logic`, `scalar_logical_logic`, `vector_packing`, and
`level_sensitive_storage`. It also recognizes generation-rule selectors:
`arithmetic_signedness`, `saturating_arithmetic`, `modulo_arithmetic`, `twos_complement_absolute`,
`counter_rollover`, `memory_parameter`, `finite_state_machine`, `elastic_buffer`,
`two_entry_fifo`, `sequence_detector`, `retry_controller`, and
`parameter_edge_cases`.
The broader `counter` and `memory` labels remain retrieval features and do not by
themselves select a conditional rule pack.

Bounded negation handling avoids treating phrases such as `no reset` or
`do not infer a latch` as positive evidence. This is lexical matching, not full
natural-language interpretation. Conditional selectors require stronger lexical
evidence than a related signal name: a bare reset does not establish sequential
logic, a valid flag alone does not establish a handshake, and `count` plus a
clock does not establish counter rollover. A direct request to implement,
design, create, make, or build a counter; increment/decrement/terminal/rollover
behavior; a numeric count range; or counting
for a stated number of cycles selects `counter_rollover`. A RAM, ROM, register
file, dimensioned memory, or memory with addressing, read/write, depth, port, or
collision behavior selects `memory_parameter`; a fixed FIFO remains coarse
`memory` unless separate parameter evidence applies. A flip-flop described only
as one bit of memory does not select the specialist pack. Valid and ready in the
same clause, handshake, or backpressure selects `handshake`; an explicit
one-entry elastic buffer and exact two-entry FIFO additionally select their
respective structural features. Fixed sequence detection and retry-controller
wording similarly select their dedicated features. The maintained Chinese demo
terms `计数器` and `回卷` provide the same explicit counter evidence. Population
count may retain the coarse retrieval feature `counter` without receiving the
conditional counter pack. Classification is `mixed` when
both sequential and combinational features match; domain retrieval
maps that class to combinational logic and the clocked-state foundation. Reset
rules additionally require affirmative reset evidence. Other tasks use the matching class, or
`ambiguous`.

Domain-specific features distinguish bit and symbol streams, WAIT/GAP and
completed-response retry protocols, write-first memory, signed arithmetic,
parameter bounds, sampling, pulses and first-sample initialization. Their use is
declared in [the domain catalog](../domain-skills.json); extraction does not read
every domain Skill body or add a model call.

### Requirements and obligations

The parser traverses the complete problem and indexes exact source fragments in
source order without another model call. IDs are `R1`, `R2`, and so on. Every
entry retains its one-based physical `source_line` and a zero-based,
end-exclusive `source_span`; slicing the original problem with that span must
reproduce the requirement exactly.

Long prose lines split only at sentence boundaries. Bracketed expressions,
formulas, table rows, fenced code and unfenced RTL statements retain their
context. Explicit leading conditions are quoted. Table rows depend only on the
identified table header. Prose entries also retain the character range of their
original paragraph as source-layout context; this does not imply inherited
conditions or behavioral dependencies. Blank lines, tables and code boundaries
end a prose paragraph.

Category is `interface` for recognized module/port fragments, `evidence` for
tables and code, and `behavior` otherwise. Other conditions and dependencies
remain empty unless the source explicitly establishes them. This is a source
index, not a claim that the host has inferred every behavioral relationship.

Each requirement receives one verification obligation whose observable text is
that same source fragment. Only referenced fragments are labeled in model
context; the original prompt remains complete and requirement bodies are not
duplicated as a second checklist.

The current implementation always emits empty `behavioral_evidence` arrays. It
does not normalize supplied tables, diagrams or waveforms into structured
observations, split compound obligations, join wrapped lines, extract parameters,
or resolve behavior conflicts.

## Status and Ambiguities

- Missing top: `status = blocked` and one blocking ambiguity.
- Top found with no separate interface: `status = ready_with_assumptions` and
  one nonblocking assumption that declarations come from the problem text.
- Top found with a separate interface: `status = ready`.

The current status rule does not prove that a prose-only interface is complete.
Later static and Vivado checks retain responsibility for the syntax they cover.

## ProblemDefinition Handoff

The host writes `state/problem-definition.json` with the existing fields:

```json
{
  "schema_version": 1,
  "status": "ready | ready_with_assumptions | blocked",
  "sources": {
    "problem": "present",
    "interface": "present | absent",
    "behavioral_evidence": []
  },
  "design_top": {"name": null, "basis": "explicit | inferred | missing", "source": null},
  "ports": [],
  "port_list": {
    "completeness": "complete | unconfirmed",
    "source": "interface | problem",
    "basis": "ansi_header_parser | not_established"
  },
  "classification": "combinational | sequential | mixed | ambiguous",
  "behavioral_evidence": [],
  "requirements": [],
  "ambiguities": [],
  "retrieval_features": [],
  "verification_obligations": []
}
```

`ready` and `ready_with_assumptions` route to design-memory retrieval. `blocked`
routes to candidate selection without generation. Richer interface and behavior
reading guidance in this Skill's references is design material for a future
parser; it is not a promise made by the current host stage.
