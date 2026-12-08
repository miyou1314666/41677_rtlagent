---
name: verilog-error-memory
description: Capture, match, apply, and maintain verified error experience after a Verilog/SystemVerilog, RTL regression, or EDA-tool failure is observed. Use for post-failure diagnosis, verified resolution, and retained-incident audit; do not invoke merely because an RTL task starts.
---

# Verilog Error Memory

Audience: coding agents developing Fodex. This is a repository coding skill, outside the competition runtime; see
[skill ownership](../../../AGENTS.md).

Use this skill only after a concrete Verilog/SystemVerilog writing, execution,
compilation, simulation, synthesis, RTL regression, or EDA-tool failure has been
observed, or when the task explicitly audits a retained developer incident. Do
not query the catalog or create an incident merely because an RTL task starts.
Read [the shared experience catalog](references/error-memory.json) before
diagnosing or correcting the observed failure. Developer incidents belong under
`FODEX_INCIDENTS_DIR`, which should point outside the source tree. Candidate
failures retain evidence in their own task archives; they do not automatically
enter the developer incident queue.

## Failure Entry

1. Confirm that the task has concrete failure evidence or explicitly requests an
   audit of an existing developer incident. A routine RTL task or passing test
   run does not activate this procedure.
2. Identify the failed stage: `writing`, `preflight`, `compile`, `elaborate`,
   `simulate`, `synthesize`, regression testing, or another precise stage. For
   audit-only work, identify the retained incident and its original stage.
3. Search the shared catalog before attempting a correction. Match in this order:
   exact tool error code, exact stable error phrase, normalized keyword set,
   then stage and symptom. Prefer an experience verified with the same tool and
   language context.
4. If a matching verified experience exists, inspect its cause, actions,
   limitations, and verification. Apply it only when the current evidence
   supports the same cause. Rerun the failing stage and all dependent later
   stages; do not report success from the historical record alone.

## When an Error Occurs

Capture the failure before modifying source or configuration:

- stage, tool and version;
- command or operation, exit code, timeout state, and relevant input role;
- first causal error and stable diagnostic codes;
- source file, module, and line when available;
- concise diagnostic context and the evidence/log path.

Extract keywords that will survive path, timestamp, and machine changes. Prefer
tool codes such as `VRFC 10-xxx`, exception types, module names when relevant,
and distinctive diagnostic phrases. Exclude timestamps, temporary paths, user
names, random identifiers, and long raw logs.

Search the catalog and local incidents before attempting a fix. If a candidate
experience matches only by a broad word such as `error`, `failed`, or `syntax`,
treat it as unclassified and continue diagnosis from the original evidence.

For a developer test or tool defect, create a local incident record even when no solution is known. Use status
`unreviewed` or `unresolved`, retain the original evidence path, and never invent
a resolution. The developer `scripts.vivado_verify` command performs this through
`scripts/incident_memory.py`; for errors outside that runner, create a JSON record
under `$FODEX_INCIDENTS_DIR/` using the same core fields:

For RTL/Vivado adapter unit and contract tests, distinguish an intentional
fault-injection result that the test *expects* from a failed test assertion or
cleanup error. Record an unexpected failing test with its command, traceback,
and output before repair. A passing negative test is not a new unresolved bug.
Classify a negative test as `expected_fault_injection` only after its assertions
pass; retain its test ID, failed `result.json`, and classification evidence.

```json
{
  "stage": "compile",
  "keywords": ["VRFC 10-xxx", "distinctive phrase"],
  "resolution_status": "unreviewed",
  "error": "concise original failure",
  "evidence": "path to the log or result"
}
```

## After Resolution

Add or update a shared catalog entry only after the proposed fix has been
verified by rerunning the failed operation. For simulation or synthesis failures,
also rerun later stages required by the task. A reusable experience contains:

- a unique, stable `id` and optional stage/tool scope;
- precise match keywords;
- the evidence-based root cause;
- ordered corrective actions that preserve design requirements and checks;
- verification describing the successful rerun and relevant environment;
- limitations when the solution depends on a version, platform, device, or
  project structure.

If an existing entry has the same cause, extend it instead of creating a
duplicate. If the same symptom has a different cause, create a separate entry
with more discriminating keywords. Update the local incident to `resolved` and
set `resolution_lesson` to the verified catalog ID. Link the fresh successful
evidence in `verified_result_file`, `validation_result`, `validation_evidence`,
`validation`, or `verification`. A matched lesson alone is not proof that the
current failure was resolved.

## Executable Closeout

After repairing a developer regression or tool failure, run
`python -B -m scripts.closeout run` from the repository root as its closeout.
This reruns the maintained unit/contract suite, retains the full output under
`FODEX_INCIDENTS_DIR`, and writes a pending incident if the suite fails. It then
audits records under the configured developer incident/run roots.
Archived candidate failures remain solve evidence; when an archived result
explicitly links a developer incident, the audit checks that link and its result
identity. An unlinked candidate failure does not require a developer incident.
Use `python -B -m scripts.closeout check` to audit existing records without
running tests. Set `FODEX_TEST_VIVADO_ROOT` to include real Vivado tests; use
`run --require-vivado` when a real-tool regression is required. Without that
setting, the real-tool tests are skipped and the closeout covers only local
unit/contract tests and retained records.

The command exits nonzero for a failed suite, pending incident, resolved
incident without an explicit verified lesson and validation reference, or an
archived result with a missing or mismatched explicitly linked incident.
Review the cited evidence and
correct the record or report the unresolved blocker; do not change status just
to make the gate pass. The audit checks traceability and required fields, not
the truth of a root-cause explanation or coverage of arbitrary RTL behavior.

Never weaken assertions, suppress diagnostics, lower DRC severity, silently
change the FPGA part, or alter expected behavior merely to obtain a pass. Record
environment and license failures as environment experience; do not rewrite RTL
unless the evidence identifies RTL as the cause.

## Result Reporting

Report which experience entries matched, what current evidence confirmed the
match, what changed, and which fresh command or test verified the solution. If
no entry matched, say that a new incident was recorded. If the error remains,
preserve it as unresolved and report the blocker without claiming success.
