---
name: rtl-static-check
description: Check an archived initial or repaired RTL candidate for source integrity, supported dependencies, module structure and interface compatibility before Vivado; return a StaticObservation for the same candidate.
---

# RTL Static Check

Audience: the competition RTL agent after candidate generation or repair.

Use the configured static checker to catch source and interface problems before
Vivado. The host runs the checks and records their results. This stage produces
one observation; RTL changes belong to `rtl-candidate-repair`.

## Inputs and Stage Relationship

- The archived candidate and its source hash. Accept the successful output of
  initial generation (`generated`) or repair (`repaired`), with origin
  `initial_generation` or `repair` respectively. These are the producers' logical
  status values; read the host archive's corresponding attempt record.
- The original interface and `ProblemDefinition`, including the required top,
  explicit port declarations, parameters and relevant requirement IDs.
- Configured checker capabilities and a deadline within `SolveState.time_budget.work_deadline`.

The current source package is one UTF-8 `candidate.sv`, containing the DUT and
its helpers. Its candidate hash is the SHA-256 of the extracted source, as
defined by candidate generation. Every repaired source receives fresh checks
under its own attempt identity.

## Procedure

### 1. Confirm the Archived Input

Resolve the candidate through the run archive and compare its source hash with
the attempt record. Check the recorded source role and encoding. Missing or
changed archived bytes produce an internal observation, with the archive
reference retained for diagnosis.

### 2. Check Source Support

Apply the source capabilities selected for this run. The current single-source
flow expects helper definitions in the same file. Report an external include,
memory file, custom library or IP dependency when the configured verifier cannot
resolve it. Keep the source location or matched construct in the observation.

Check source tokens with the configured parser or text checker. Comments and
quoted text need their language meaning preserved; a word in a comment is not a
declaration. A checker that cannot parse a valid form returns `unknown` for that
check and identifies the unsupported form.

### 3. Check Modules and the Public Interface

For supported syntax, compare the candidate with the authoritative interface:

- exact top name, complete module declarations and distinct helper names;
- required helper definitions or configured primitive/library bindings;
- port names, directions, declared ranges, signedness and parameters;
- declaration order when the supplied contract uses ordered ports;
- missing or extra public ports.

Keep declared range direction and numeric signedness separate from bus width.
Evaluate parameter expressions only in the supplied parameter context. Report
unresolved expressions and inferred interface fields with their limits; use
explicit requirements to establish a mismatch. Design experience supplies no
replacement interface.

When the configured checker covers only part of this list, name that part in
the result. Use [check interpretation](references/checks.md) for parameterized
interfaces, storage warnings and optional lint diagnostics.

### 4. Produce a Useful Diagnostic

For each attempted gate retain its status, checker diagnostic code, bounded
summary, archived source reference and trustworthy location. Attach current
requirement IDs when the observation directly concerns them. Include the
expected and observed interface difference in the summary when available.

Keep warnings as findings unless the configured gate treats them as errors.
Relate a storage or width warning to the required behavior before classifying
it as a candidate defect. Naming, formatting and other style preferences remain
advisory.

Use these cause owners:

| Owner | Meaning |
| --- | --- |
| `candidate` | Supported check establishes a source or interface violation |
| `input` | Required top or interface inputs are missing or contradictory |
| `tool` | Checker is unavailable or cannot handle the supplied syntax |
| `internal` | Archive identity, result format or orchestration failed |
| `none` | Required checks passed |

### 5. Return Eligibility

Return `passed` when all required configured gates completed successfully, and
list exactly the checks established. A known violation is `failed`; a missing
checker is `unavailable`; an inconclusive check is `unknown`.

Set `eligible_for_vivado` for a passing observation. Other results require a
separately recorded coordinator policy to proceed; the current runtime stops on
an unknown interface check. Static passage establishes eligibility for Vivado;
behavior, compilation, simulation and synthesis remain for their later stages.

The coordinator can route a candidate-owned, actionable failure through
`rtl-error-memory-retrieval` and `rtl-candidate-repair` when time and attempts
remain. The failed attempt stays archived, and the repaired attempt returns here.

## Output

The host retains one `StaticObservation` with the same attempt ID and candidate
hash. The [handoff definition](references/handoff.md) preserves the existing
fields, statuses and cause values. Detailed diagnostics stay in run-owned
evidence; the next stage receives the bounded observation.
