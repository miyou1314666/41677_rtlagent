---
name: verilog-error-memory
description: Capture, match, resolve, and audit verified Verilog/SystemVerilog or EDA error experience. Use after an error is observed, when an existing incident is audited, or when closeout reports a failure; do not load for error-free RTL work.
---

# Verilog Error Memory

Audience: coding agents developing Fodex. This legacy location is not a
competition skill package; see [skill ownership](../../docs/skills.md).

Use this skill after a Verilog/SystemVerilog or EDA failure is observed, when an
existing incident must be audited or resolved, or when regression closeout
reports a failure. Do not load it at the start of error-free RTL authoring or a
successful verification run. Query the shared experience catalog through
`agent.error_memory`; do not read the complete catalog into context by default.
Runtime failures recorded by the Fodex Agent are stored locally under
`agent/error-memory/` as current-run audit evidence. Local incident files are
never an experience-matching source.

## Before Diagnosis Or Correction

1. Identify the current stage: `writing`, `preflight`, `compile`, `elaborate`,
   `simulate`, `synthesize`, or another precise stage.
2. For Agent-generated failures, start with the ranked
   `error_memory.lesson_summaries` in `result.json`. The result includes at most
   three shared lesson summaries by default; each summary previews at most three
   actions and omits the full verification history. For an external log,
   request the same compact search:

   ```text
   python -B -m agent.error_memory search --stage compile --log path/to/log
   ```

   Matching prioritizes exact tool codes, multiple stable phrases, and stage.
3. Expand only a candidate supported by the current diagnostics:

   ```text
   python -B -m agent.error_memory show --id rtl-syntax-error
   ```

   Inspect that lesson's full cause, actions, limitations, and verification. If
   correction and rerun enter scope, end this leaf and hand off the requirements,
   current failure evidence, input mapping, candidate lesson, and retry count to
   the self-contained `vivado-error-repair-loop` route. Do not load it alongside
   this skill; historical proof is not proof of the current repair.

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

Use only the compact shared-catalog query before attempting a fix. Do not scan
local incidents for candidate solutions: another clone will not have them. If a
candidate experience matches only by a broad word such as `error`, `failed`, or
`syntax`, treat it as unclassified and continue diagnosis from the current
error evidence. Expand a complete lesson only when its matched keywords make it
relevant.

Create a local record for the current incident even when no solution is known.
This record is audit evidence, not reusable experience. Use status
`unreviewed` or `unresolved`, retain the original evidence path, and never invent
a resolution. The Vivado Agent performs this automatically through
`agent/error_memory.py`; for errors outside that runner, create a JSON record
under `agent/error-memory/` using the same core fields:

For RTL/Vivado adapter unit, contract, and integration tests, distinguish an
intentional fault-injection result that the test *expects* from a failed test
assertion or cleanup error. Record an unexpected failing test with its command,
traceback, and output before repair. A passing negative test is not a new
unresolved bug. Classify a negative test as `expected_fault_injection` only
after its assertions pass; retain its test ID, failed `result.json`, and
classification evidence.

Automated incidents retain the full log path but embed only a causal diagnostic
window: the first strong diagnostics plus bounded surrounding lines. They are
not searched during later diagnosis. Do not copy full logs into `result.json`
or the prompt. Read the cited log only when this window is insufficient.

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

From the repository root, run `python -B -m agent.closeout run` after the
regression work. This runs the maintained `tests/unit`, `tests/contract`, and
`tests/integration` suites, prints a concise count/status summary, retains the
full output under `agent/error-memory/`, and writes a pending incident if the
suite fails. Use `run --verbose` only when streamed per-test output is needed.
Closeout then checks every local incident and archived failed Vivado attempt.
Use `python -B -m agent.closeout check` to audit existing records without
running tests. Set `FODEX_TEST_VIVADO_ROOT` to include real Vivado tests; use
`run --require-vivado` when a real-tool regression is required. Without that
setting, the real-tool integration tests are skipped and the closeout covers
the local unit/contract tests and retained records.

The command exits nonzero for a failed suite, pending incident, resolved
incident without an explicit verified lesson and validation reference, or an
archived Vivado failure without an incident. Review the cited evidence and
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
