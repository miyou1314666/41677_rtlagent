---
name: verilog-error-memory
description: Capture, match, apply, and maintain verified error experience for any Verilog or SystemVerilog writing, execution, compilation, simulation, synthesis, or Vivado workflow. Use whenever a Verilog-related task starts or encounters an error.
---

# Verilog Error Memory

Use this skill for every Verilog/SystemVerilog editing, execution, compilation,
simulation, synthesis, or EDA-tool task. Read
[the shared experience catalog](references/error-memory.json) before diagnosing
an error. Runtime failures recorded by the Fodex Agent are stored locally under
`agent/error-memory/`.

## Before Work

1. Identify the current stage: `writing`, `preflight`, `compile`, `elaborate`,
   `simulate`, `synthesize`, or another precise stage.
2. Search the shared catalog before changing code. Match in this order:
   exact tool error code, exact stable error phrase, normalized keyword set,
   then stage and symptom. Prefer an experience verified with the same tool and
   language context.
3. If a matching verified experience exists, inspect its cause, actions,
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

Create a local incident record even when no solution is known. Use status
`unreviewed` or `unresolved`, retain the original evidence path, and never invent
a resolution. The Vivado Agent performs this automatically through
`agent/error_memory.py`; for errors outside that runner, create a JSON record
under `agent/error-memory/` using the same core fields:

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
link the successful evidence when practical.

Never weaken assertions, suppress diagnostics, lower DRC severity, silently
change the FPGA part, or alter expected behavior merely to obtain a pass. Record
environment and license failures as environment experience; do not rewrite RTL
unless the evidence identifies RTL as the cause.

## Result Reporting

Report which experience entries matched, what current evidence confirmed the
match, what changed, and which fresh command or test verified the solution. If
no entry matched, say that a new incident was recorded. If the error remains,
preserve it as unresolved and report the blocker without claiming success.
