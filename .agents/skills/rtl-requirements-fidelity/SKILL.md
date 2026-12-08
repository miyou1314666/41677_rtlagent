---
name: rtl-requirements-fidelity
description: Preserve all specified functionality and constraints when implementing Verilog/SystemVerilog from a problem statement, changing RTL, designing tests, or repairing failures. Use to prevent silent feature omission, reduced capability, and acceptance-test weakening.
---

# RTL Requirements Fidelity

Audience: coding agents developing Fodex. This is a repository coding skill, outside the competition runtime; see
[skill ownership](../../../AGENTS.md).

Treat the user's problem statement and explicitly authorized revisions as the
acceptance contract throughout implementation, verification, optimization, and
repair. Passing a tool run alone does not establish that the problem is solved.

## Before Implementation

Read the complete problem statement, supplied interfaces, diagrams, timing tables,
and applicable attachments. Extract each mandatory requirement into a traceable
checklist. Keep it with the task's existing design notes or verification record,
outside the skill directory; for a small task, a concise task record is enough.

Use stable requirement IDs and record:

| ID | Requirement and source | RTL implementation | Test or other evidence | Status |
| --- | --- | --- | --- | --- |
| R1 | Exact behavior, condition, or constraint from the task | File/module/logic | Test case, assertion, report, or proof | Pending / implemented / verified / blocked |

Include required operations, modes, interfaces, widths, signedness, precision,
supported ranges and parameter values, reset behavior, priority, handshake,
latency, throughput, boundary cases, and resource/timing constraints wherever the
problem specifies them. Distinguish mandatory requirements from examples and
optional suggestions. Do not invent requirements for unspecified behavior.

When ambiguity affects observable behavior or acceptance, identify the exact gap
and seek clarification while continuing independent work. Keep assumptions
explicit; never silently choose a reduced interpretation. Existing explicit user
authorization is sufficient for a scope change: record it rather than requesting
the same authorization again.

## Preserve Functionality

- Implement every mandatory requirement. Do not omit modes, states, branches,
  exceptional cases, reset semantics, or protocol behavior because they are hard.
- Do not reduce width, precision, range, depth, parameter support, throughput, or
  allowed concurrency, or increase specified latency, to simplify implementation.
- Do not replace required logic with constants, placeholders, pass-throughs,
  hard-coded sample answers, or behavior that only handles visible test inputs.
- Do not silently change ports, protocols, the target device, constraints, or
  required verification stages to make the design pass.
- Allow internal simplification and optimization when the required observable
  behavior and constraints are preserved. Verify affected requirements after it.
- Resource limits, tool failures, retry limits, and schedule pressure do not
  authorize feature removal. Report incomplete or blocked requirements honestly;
  a partial implementation must not be presented as a completed solution.

## Verification And Repair

Derive expected results from the problem, independently of the implementation.
Map every mandatory requirement to meaningful evidence, including non-example
inputs, boundaries, mode transitions, and simultaneous conditions where relevant.
Use self-checking comparisons that detect X/Z and finite simulation watchdogs.
For performance or physical constraints, obtain the appropriate report or proof;
behavioral simulation alone cannot verify all such requirements.

Before accepting any repair, compare the change against the requirement checklist.
Preserve expectations and coverage. A testbench can be corrected only with a
documented explanation of how its old behavior conflicts with the problem or
simulation semantics; keep or strengthen the affected requirement's checks.
Never remove assertions, skip failing cases, relax tolerances, substitute expected
values with DUT outputs, or add a premature pass marker to hide missing behavior.

Invoke [Vivado Error Repair Loop](../vivado-error-repair-loop/SKILL.md) for Vivado
failures and [Verilog Error Memory](../verilog-error-memory/SKILL.md) for observed
errors. Hand over requirement IDs, original expectations, and evidence along with
the failure. Historical fixes must satisfy the current problem's contract.

## Completion Gate

Review every requirement against the final source and current verification
evidence. Mark untested, unsupported, omitted, or blocked items explicitly and
continue authorized work where possible. Do not claim complete success while a
mandatory item remains unverified or unmet. Report behavioral coverage separately
from tool-stage success and state any limits of the verification evidence.

If the user explicitly revises the scope, record the changed requirements and
their authorization, then update implementation and tests consistently. Never
retroactively rewrite the original contract to make a deficient result pass.
