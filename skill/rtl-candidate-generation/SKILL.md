---
name: rtl-candidate-generation
description: Generate the first complete RTL implementation from the original problem, ProblemDefinition and selected DesignGuidance. Preserve the required interface and cycle behavior, then hand the source to the host for archival as a CandidateAttempt.
---

# RTL Candidate Generation

Audience: the competition RTL agent after problem decomposition and optional
design-memory retrieval. Generate one complete initial RTL implementation per invocation. The coordinator
owns retries and stopping.

These instructions guide the model response. The host calls the model, extracts
the source and archives a CandidateAttempt before checks run.

## Inputs and Output

Use the original problem with requirement IDs annotated on its source lines,
the supplied interface and behavioral evidence, the compact model-facing view of
the ready ProblemDefinition, selected DesignGuidance, and supplied tool constraints.
The host retains the complete ProblemDefinition for audit and deterministic stages.
An empty DesignGuidance is sufficient: implement the requirements directly.

Return one complete `verilog` code fence containing the DUT and all required
helper modules. The host saves its contents as `candidate.sv`. Keep the source
self-contained for the current single-file flow. The response contains RTL only;
testbenches, constraints, archive records and verification results belong to
other stages.

## Generation Procedure

### 1. Confirm the Requirements

Use the explicit interface for the top name, ports and parameters, and the
original statement and supplied evidence for behavior. The compact problem view
maps requirement IDs to annotated source lines and records assumptions; DesignGuidance supplies
optional implementation advice. Apply guidance only where its conditions fit
this task and preserve the stated behavior.

Preserve port order, ranges, signedness, parameter defaults and allowed values.
Use the assumptions already recorded during decomposition. Resolve apparent
summary discrepancies against the original input while retaining every stated
obligation. A remaining conflict in the public contract belongs to decomposition
and the coordinator's existing stop policy.

Use the supplied language, target and clock constraints. The project requests
Vivado 2026.1; device and clock values come from run configuration. Keep the
specified clock names and interface latency when choosing the implementation.

### 2. Choose the Structure

For each output, identify the expression or stored value that drives it. For
each stored value, identify its width, update event, reset or initial value, and
hold condition. Use the existing requirement IDs to check coverage as you write.

Use combinational expressions for combinational behavior, registers for sampled
state, and a latch for required level-sensitive storage. Choose an FSM when the
behavior needs remembered phases. Keep required latency and throughput when
placing state. Follow explicitly requested hierarchy and coding constructs.

Choose a direct implementation that covers the whole task. Include any helper
modules in the same source, with matching port connections and parameters.

### 3. Implement the Logic

Apply the relevant rules below.

**Combinational logic and selection**

Give combinational outputs assignments on every required path. Preserve
intentional latches, specified X/Z behavior and selection priority. Distinguish
bit reversal from byte reversal, and logical from bitwise operations. Use
blocking assignments for combinational calculations. A constant output is
naturally expressed with a continuous assignment.

When current-state bits are inputs, implement the requested combinational
portion. Preserve simultaneous contributions when multiple state bits may be
active; priority selection is appropriate only when that priority is required.

**Arithmetic and parameters**

Establish operand and intermediate widths before arithmetic. Widen operands
before operations whose full result or carry must be retained. Preserve the
required truncation, number format and overflow behavior. Distinguish signed
overflow from unsigned carry. Signed comparisons and arithmetic right shifts
need operands with the intended width and sign.

Size storage for the represented range: a count through N includes N, whereas
an index into N entries ends at N-1. Population count must represent 0..N.
Keep declarations, slices and terminal conditions valid across the allowed
parameter domain, including depth one and non-power-of-two wrap where applicable.

**State and cycle behavior**

Use nonblocking assignments for clocked state and give each stored signal one
procedural owner. Match clock edge, reset polarity, synchrony, reset value and
initialization separately. Derive simultaneous updates from the appropriate
pre-edge state and express control priority consistently across affected values.

Trace accepted inputs through the active edge to the resulting outputs. Check
reset while disabled, simultaneous load and update, terminal transitions, pulse
duration and the earliest next transaction where relevant. Decimal carry enables
use the same pre-edge digit values. Preserve Moore/Mealy output timing, sequence
overlap, payload order and specified error recovery.

For feedback shifts, map tap numbering, topology, direction and seed explicitly.
For memories, preserve read latency, read/write collision behavior and reset scope.

### 4. Review Against the Task

Compare every requirement with the logic that implements it. Walk the supplied
tables, waveforms and examples through the implementation, including relevant
boundaries and transitions. Check output values and validity windows, all control
modes, parameter extremes and helper connections. This reasoning review prepares
the candidate; later tool stages provide verification evidence.

Confirm that the source contains the exact top definition, complete helpers and
finished logic. Keep interface timing unchanged when simplifying expressions or
sharing logic. Hardware timing and generation time are measured separately by
the later tools and runtime records.

### 5. Return the Complete Source

Return the entire implementation in one `verilog` code fence. Include complete
module bodies and declarations so the result can be saved directly as one source
file. Keep explanatory notes to useful RTL comments.

The host handles extraction, duplicate detection, hashes and archival. The next
stage checks the archived candidate. Model output ends with the complete RTL;
the CandidateAttempt is produced by the host.

## Stage Handoff

The coordinator admits generation after decomposition is ready, with the selected
experience or its approved fallback and an available generation budget. It owns
context limits, model calls, deadlines and subsequent verification or repair.

The existing [CandidateAttempt handoff](references/handoff.md) records the host's
result. [Generation guidance](references/guidance.md) provides maintenance detail.
The current loader includes this main file only; all essential model instructions
are above. The linked references describe the stage without adding model calls.
