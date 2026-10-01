---
name: rtl-problem-decomposition
description: Decompose a competition RTL problem, optional explicit interface, and supplied behavioral evidence such as waveforms or truth tables into a traceable, implementation-neutral ProblemDefinition for downstream memory retrieval, RTL generation and verification planning. Do not generate RTL, tests, repairs or tool commands.
---

# RTL Problem Decomposition

Audience: the competition RTL agent during the problem-decomposition stage.
This is runtime task knowledge, not a repository-development procedure.

Status: this file specifies the intended stage behavior and handoff. The current
runtime does not yet invoke it or persist its `ProblemDefinition` output.

## Scope

Transform the complete problem statement, optional explicit interface and any
supplied behavioral evidence into one structured, implementation-neutral problem
definition. Preserve every stated requirement and make ambiguity visible before
candidate generation begins.

Do not:

- choose an RTL architecture or coding style;
- generate RTL, a testbench, assertions or tool commands;
- retrieve design/error memories or copy a remembered solution;
- reinterpret a tool diagnostic or propose a repair;
- reduce functionality to make later implementation easier;
- add conventional behavior that the inputs do not require.

## Authority And Precedence

Use the supplied sources with these responsibilities:

1. The explicit interface, when present, is authoritative for module name,
   ports, directions, widths and signedness.
2. The problem statement is authoritative for observable behavior, timing,
   control priority, supported modes, parameters and stated restrictions.
3. A supplied waveform, truth table, state table or trace is authoritative for
   the observations it contains. Generalize only behavior supported by all rows,
   and record observationally equivalent alternatives when the evidence cannot
   identify a unique internal mechanism.
4. An example illustrates a requirement only when the wording makes that scope
   explicit; it does not silently replace a general rule.
5. Common RTL conventions are not requirements. Do not invent a reset type,
   active level, latency, overflow rule, priority or handshake behavior.
6. When sources conflict, record the exact conflict and impact. Do not silently
   rewrite either source to make them agree.

## Decomposition Procedure

### 1. Inventory The Inputs

Confirm which sources are present and whether each is complete enough to use,
including waveform tables, timing diagrams, truth tables, state tables and
example sequences embedded in the problem. Retain the original inputs as
immutable run evidence. Reference source locations in the output instead of
copying long passages into every requirement.

### 2. Normalize The Interface

Record the top module and every port in declaration order with direction, width,
signedness and semantic role. Identify clocks, resets and protocol/control
signals only when supported by the inputs. Mark each structural fact as
`explicit`, `inferred`, `ambiguous` or `missing` and include its source.

If no separate interface is supplied, infer only declarations stated clearly in
the problem. Do not invent ports to make verification convenient. An unresolved
module or port contract is blocking when downstream generation cannot produce a
compatible design without guessing observable structure.

### 3. Classify The Required Behavior

Classify the task as combinational, sequential or mixed and identify required
operations, modes and externally visible state. Break compound prose into
independent requirements without losing conditions or interactions. Preserve
special cases, simultaneous events and priority relations.

### 4. Extract Timing And Control Semantics

Record clock edges, reset synchrony and polarity, reset values, enable/clear/load
behavior, control priority, handshake timing, latency and throughput only when
specified. Express sequential observations relative to clock or protocol events,
not vague ordering words. Mark unspecified timing rather than selecting a
convenient interpretation.

### 5. Extract Data Semantics

Record widths, signedness, numeric representation, precision, ranges, parameter
relationships, arithmetic rules, truncation/rounding, overflow/underflow and
encoding requirements. Distinguish input domain restrictions from required DUT
handling of boundary or invalid inputs.

### 6. Enumerate Boundaries And Interactions

Identify reset entry/exit, minimum and maximum values, wrap or saturation points,
mode transitions, back-to-back transactions, simultaneous controls, idle/hold
behavior and other stated boundaries. Do not add generic edge cases that have no
connection to the supplied requirements.

### 7. Analyze Supplied Behavioral Evidence

When the problem includes a waveform, truth table, state table or input/output
trace, treat it as behavioral evidence rather than as environment metadata.
Normalize each observation by time or event and distinguish input stimulus,
clock/control phase, output value and unknown (`x`) state.

For waveform evidence:

1. Partition the trace at input changes, relevant clock edges and control-level
   windows. Do not assume only edges matter when an output changes while a clock
   or enable remains at one level.
2. For each output, identify when it follows a current input, when it retains a
   previous value and when it changes only at an event boundary.
3. Compare current and prior input/output values to distinguish combinational,
   edge-triggered, level-sensitive and state-dependent behavior.
4. Test every proposed behavioral rule against every supplied row. A rule that
   explains only selected samples is not an accepted inference.
5. Preserve startup `x` values as evidence of unknown initial state when no reset
   or initialization is supplied. Do not add a reset or initial value to make the
   trace look cleaner.
6. Separate direct observations from derived behavior and from unresolved
   alternatives. Sampling resolution or an upstream signal that remains stable
   can make different internal implementations observationally equivalent.

For the representative `clock`, `a`, `p`, `q` waveform in which `p` follows `a`
while `clock` is high and retains its value while `clock` is low, record that
external behavior as a high-level-transparent storage requirement for `p`.
When `q` holds during the high phase and adopts the retained `p` value at the
high-to-low transition, record the observable update and hold behavior. Because
`p` cannot change during the low phase, that trace alone does not distinguish a
low-level-transparent second latch from a falling-edge capture of `p`; do not
claim a unique internal implementation unless other evidence resolves it. The
initial `x` values indicate unspecified storage state, not an implicit reset.

For truth or state tables, preserve don't-care and unknown symbols, distinguish
present-state from next-state columns and confirm whether the table is complete
or only illustrative. Convert evidence into requirements and downstream
behavioral obligations; do not generate a testbench in this stage.

### 8. Resolve Or Surface Ambiguity

For each missing, conflicting or ambiguous fact, record:

- the affected requirement or interface field;
- the competing interpretations or missing information;
- whether observable behavior or compatibility changes;
- whether generation can proceed without choosing;
- the smallest non-contradictory assumption when one is necessary;
- confidence and downstream verification consequences.

Use `blocking` when no compatible candidate can be generated without guessing a
public contract. Use `nonblocking` for an implementation choice that preserves
all stated observable behavior. Never label a scope reduction as an assumption.

### 9. Build Traceable Requirements

Assign stable IDs in source order. Each mandatory requirement contains one
testable obligation, its source, conditions, expected behavior, dependencies and
status. Separate interface, behavior, timing/control, data, boundary and
evidence-derived requirements so downstream stages can map decisions and
verification results back to their basis.

### 10. Derive Downstream Features

Produce normalized features for later design-memory retrieval, such as reset
kind, arithmetic, state machine, counter, pipeline, handshake, buffering,
parameterization, edge-triggered storage and level-sensitive storage. Produce
behavioral obligations that state what must be observed and cite the requirement
or supplied-evidence basis, but do not design a testbench or invent expectations
beyond the inputs.

## ProblemDefinition Handoff

Return one structured object with this logical shape:

```json
{
  "schema_version": 1,
  "status": "ready | ready_with_assumptions | blocked",
  "sources": {
    "problem": "present",
    "interface": "present | absent",
    "behavioral_evidence": ["waveform | truth_table | state_table | example"]
  },
  "design_top": {
    "name": "module_name_or_null",
    "basis": "explicit | inferred | ambiguous | missing",
    "source": "problem | interface | null"
  },
  "ports": [
    {
      "name": "port_name",
      "direction": "input | output | inout",
      "width": "width_expression",
      "signed": false,
      "role": "clock | reset | control | data | status | other",
      "basis": "explicit | inferred | ambiguous"
    }
  ],
  "classification": "combinational | sequential | mixed | ambiguous",
  "behavioral_evidence": [
    {
      "id": "E1",
      "kind": "waveform | truth_table | state_table | example",
      "observations": ["directly observed input/output relationship"],
      "inferences": ["behavior supported by all supplied observations"],
      "alternatives": ["observationally equivalent behavior or implementation"],
      "confidence": "direct | derived | ambiguous"
    }
  ],
  "requirements": [
    {
      "id": "R1",
      "category": "interface | behavior | timing | control | data | boundary | evidence",
      "requirement": "one implementation-neutral obligation",
      "source": "problem | interface | evidence:E1",
      "conditions": [],
      "dependencies": [],
      "status": "specified | assumed | ambiguous | conflicting"
    }
  ],
  "ambiguities": [
    {
      "id": "A1",
      "severity": "blocking | nonblocking",
      "issue": "missing or conflicting fact",
      "impact": "observable consequence",
      "assumption": "minimum assumption or null",
      "confidence": "high | medium | low"
    }
  ],
  "retrieval_features": [],
  "verification_obligations": [
    {
      "requirement_ids": ["R1"],
      "observable": "property that later verification must establish",
      "basis": ["problem | interface | evidence:E1"],
      "scope": "interface | behavioral | structural"
    }
  ]
}
```

Use JSON-compatible values even when the host stores the object in another
representation. Do not include chain-of-thought, proposed RTL or complete task
answers in the handoff.

## Completion Gate

Return `ready` only when the public interface, supplied behavioral evidence and
every mandatory requirement needed for generation are explicit and
non-conflicting. Return
`ready_with_assumptions` only when recorded assumptions are minimal,
non-contradictory and do not reduce stated behavior. Return `blocked` when an
unresolved conflict or missing public contract prevents compatible generation.

The downstream workflow receives the immutable original sources plus this
`ProblemDefinition`. It must not replace the original specification with the
decomposition or silently discard blocking/ambiguous entries.
