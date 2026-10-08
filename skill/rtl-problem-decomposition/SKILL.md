---
name: rtl-problem-decomposition
description: Read an RTL problem and its supplied interface, tables and waveforms before code generation. Produce a ProblemDefinition containing the required interface, behavior, timing, constraints and unresolved questions.
---

# RTL Problem Decomposition

Audience: the competition RTL agent during the problem-decomposition stage.

Read the supplied RTL problem and produce a concise, complete ProblemDefinition
for code generation. Extract the requested behavior, exact interface, timing,
constraints and relevant boundaries. Use the same procedure for every input task.

## Inputs and Output

Read the complete prompt, any explicit interface, and supplied tables, waveforms
or diagrams. A prompt may contain the entire interface in prose. Use the current
run's environment constraints when interpreting tool or target requirements.

Return the existing ProblemDefinition below. Describe what the RTL must do and
any structure explicitly required by the task. Leave other implementation choices
open. Derive task requirements from the supplied sources rather than task IDs or
remembered benchmark solutions.

## Reading Procedure

### 1. Establish the Requested Circuit

Identify which module or part of a larger circuit the task asks to implement.
Identify which signals belong to this module and which belong to other modules.
Read examples and final paragraphs before resolving the meaning of earlier rules.

Classify the requested circuit as combinational, sequential, mixed or ambiguous.
A transition-equation task with current state as an input can be combinational;
a latch has state even without an edge-triggered clock.

### 2. Extract the Interface and Constraints

Preserve the exact top name and port declaration order, directions, widths,
range direction and signedness. Apply explicit scalar defaults and width
exceptions in prose lists. Retain parameter names, defaults and allowed values.
Use the supplied interface for port declarations and the prompt for behavior.
If they disagree, record where and how the disagreement affects the design.

Extract stated clock, device, language and structural requirements. Keep physical
clock periods separate from cycle latency. Interpret language restrictions using
the configured SystemVerilog tool capabilities. Exact reset semantics and timing
come from the task, not from a preferred coding template.

Use [interface normalization](references/interface.md) for prose declarations,
local names and mapping facts into the existing schema.

### 3. Extract Functional and Numeric Behavior

For each output, record how its value depends on inputs or stored state, and
when that value must be correct. List the operating modes, allowed inputs,
special cases and any required response to invalid inputs. Preserve the stated
number format, sign, encoding, range, truncation, rounding and overflow behavior.

Distinguish byte order from bit order, population count from parity, and output
validity from a value required at all times. Preserve explicit support for
simultaneously active state bits even when the encoding is described as one-hot.

### 4. Extract Events, Priority and Duration

Record clock edges, reset polarity/synchrony/value, initial state, enable, clear,
load and hold behavior. Keep initial-state requirements distinct from reset ports.
Resolve simultaneous controls using the stated priority. Attach words such as
"only", "until", "unless" and "otherwise" to the conditions they qualify.

For each phase of a transaction, record entry, accepted or ignored inputs,
duration, output validity, completion and restart. Preserve exact duration
expressions and units. Relate updates to the specified clock or acceptance event.
Check consecutive operations, transitions and relevant terminal values.

### 5. Interpret Supplied Evidence

Associate each table, waveform or equation with the correct module and output.
For truth tables and Karnaugh maps, preserve printed axis labels, order and cell
meanings. Resolve local symbols from their legend: a don't-care marker and a
same-named input can have different meanings. Distinguish present-state columns
from next-state columns, and complete tables from illustrative samples.

For waveforms, inspect input changes, relevant edges and level-sensitive windows.
Identify output changes and holds, compare current and previous values, and check
each inferred rule against every supplied observation. Retain startup unknowns
as observations and separate them from permitted don't-care values. Where the
trace supports several internal implementations, capture their common observable
behavior and any remaining uncertainty about required behavior.

Use [behavior cases](references/behavior.md) for conditional detail on maps,
framing, counters, spatial updates and timing.

### 6. Resolve Meaning and Record Real Gaps

Use the whole statement, examples and evidence to resolve local terminology and
clear typographical inconsistencies. Distinguish implementation freedom from
missing behavior. The implementation can choose an internal encoding when the
task leaves it open. An output marked don't-care outside a valid window needs
no extra rule there. A circuit without a requested reset needs no new reset port.

For each unresolved issue, record what is missing or conflicting, the affected
behavior, a minimal consistent assumption if available, and confidence. Mark an
issue blocking when writing a compatible module requires guessing its interface
or choosing between conflicting required behaviors. Continue recording the parts
of the task that are clear.

### 7. Build and Review the Handoff

Assign stable requirement IDs in source order. Join wrapped sentences and retain
table context. Give independently checkable behavior separate IDs; combine
repeated statements of the same obligation. Use conditions and dependencies for
shared control relationships rather than repeating paragraphs.

Check that every required part of the prompt appears in the result, and that
each recorded requirement has a source or a stated assumption. For each output, check
its value, validity and update event; for each control, verify active, inactive
and simultaneous behavior. Reconcile formulas with examples and table rows.

Summarize the task features used to find relevant experience. List what later
verification must check, using requirement IDs that exist in this result.
Keep the result proportional to the task while retaining every mandatory detail.
Use stable semantic feature names shared with retrieval. Current host-recognized
examples include `combinational`, `sequential`, `counter`, `pipeline`, `handshake`,
`level_sensitive_storage`, `vector_bitwise_logic`, `scalar_logical_logic` and
`vector_packing`; add one only when the problem text affirmatively establishes
that condition. A statement that forbids or removes a clock, reset, latency,
latch or other structure is a constraint against that feature, not positive
evidence for retrieving it. Preserve coordinated negation such as "no clock,
reset, state, or latency" across every listed term.

## ProblemDefinition Handoff

See [a complete example](references/example.md) for the expected level of detail
on a small problem. Scale the requirements to the task while keeping this format.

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
      "source_line": 1,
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

`source_line` is the one-based physical line in the original problem that supports
the requirement; several requirements may reference the same line. Use the existing
fields and enum values. Record parameter domains and structural
restrictions in requirements; record unresolved facts in ambiguities. Keep source
references concise and consistent with the source vocabulary. All dependency and
verification requirement IDs must resolve within this object.

The current host indexes exact source fragments without an extra model call.
It also records `source_span: {"start": 0, "end": 10}` using zero-based character
offsets and an exclusive end; these offsets must reproduce `requirement` exactly.
Long prose lines are split at sentence boundaries, while conditional clauses,
formulas, table rows and fenced code retain their context. Explicit leading
conditions are quoted, and table rows reference their header requirement.
Other dependencies remain unspecified unless supported by evidence. This source
index is not a claim that the host has inferred every behavioral relationship.
Only referenced fragments are labeled in model context; the original prompt
remains complete and requirement bodies are not duplicated as an extra checklist.
Prose fragments also retain a `source_paragraph` character range for their original
paragraph. This is source-layout context, not an inferred state scope or inherited
condition. Blank lines, tables and code boundaries end the prose group. A referenced
code fence is labeled on a separate preceding line to preserve the original block.

## Completion

- `ready`: the required public contract is complete and consistent.
- `ready_with_assumptions`: recorded assumptions allow progress while preserving
  every stated obligation.
- `blocked`: missing or conflicting public requirements prevent compatible
  generation without an unsupported choice.

Deliver the ProblemDefinition together with its original input sources.
