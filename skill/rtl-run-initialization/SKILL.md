---
name: rtl-run-initialization
description: Prepare one RTL solve by capturing its original inputs, execution limits, model and verifier configuration, storage and fixed experience snapshot. Return SolveState for problem decomposition.
---

# RTL Run Initialization

Audience: the competition RTL agent at the first stage of one solve.
The host performs this stage before interpreting the problem or calling a model.

## Inputs and Result

Use the supplied problem, optional interface and evidence, execution policy,
model and verifier configuration, run storage and experience catalog selection.
Return a ready SolveState when these inputs support a bounded run, or a blocked
state identifying the missing or invalid input.

The stage establishes the conditions shared by later stages. Decomposition reads
the problem; the two retrieval stages select applicable experience.

## Initialization Procedure

### 1. Check the Supplied Configuration

Check that the problem is nonempty, model identity is configured, storage is
available, and the execution policy defines a deadline and finite attempt limits.
An interface supplied entirely in the problem is valid input; record a missing
separate interface as absent.

Read declared verifier capabilities: supported source packaging, language, target,
clock constraints and planned stages where supplied. Retain their configuration
identity for later checks. Actual tool availability is established when the host
probes or invokes that tool.

Capture non-secret settings through the injected configuration. Record identities
and relevant options in run evidence; authentication stays with the model or tool
client. The configuration remains fixed across candidate and repair attempts.

### 2. Create the Run and Retain Original Inputs

Obtain an internal run identity and create a fresh storage location through the
host's storage boundary. Store external task identifiers as metadata. Generated
source and logs belong to run storage outside repository source directories.

Retain the original problem, optional interface and supplied evidence with their
presence, kind, content hash and archive reference. Compute hashes before any
reading-stage normalization. Later stages receive these original inputs alongside
derived requirements, so formatting, table rows and evidence remain available.

Use the given task inputs to prepare the solve. Evaluation reference designs and
testbenches used by developers stay in the separate evaluation process.

### 3. Establish Deadlines and Attempt Limits

Use the host monotonic clock and one time unit. Calculate:

- hard deadline from the supplied absolute deadline or start plus duration;
- work deadline as hard deadline minus publication reserve;
- remaining work time as the nonnegative time until the work deadline.

Wall-clock timestamps are for display and audit. A later retry uses the same
deadlines. Each model or tool timeout is capped by remaining work time. The
reserve covers selection, required output, archival and process cleanup.

Keep generation, repair and total-candidate allowances explicit. A runnable solve
allows at least one generation and a positive work budget; repair may be disabled.
Incomplete model responses still consume their call allowance. Archive history
counts complete candidates. This distinction keeps repeated incomplete responses
within the execution limit.

Capture the configured unverified-publication policy. It affects selection when
verification is incomplete; the recorded evidence status remains unchanged.

### 4. Capture One Experience Snapshot

Read the configured design and error catalogs once and obtain one fixed view for
the solve. Catalog identity includes all configured sources in a fixed order.
Check that entry IDs are unique across them and keep eligible promoted entries
available to retrieval. The snapshot ID and content hash identify this view.

A valid catalog with no promoted entries is a usable empty snapshot. Intentionally
disabled memory follows the configured empty-snapshot policy. A configured catalog
that is unreadable or malformed produces a knowledge failure with its cause.

Record snapshot identity in SolveState. Retrieval receives the captured contents
through the host; the state holds references rather than duplicating lesson text.
New experience becomes available after separate promotion and a new snapshot
in a later solve.

### 5. Check the Initial State

Set the phase to initialized and start with empty attempt, observation and
retrieval histories and no selection. Record the skill identity and initialization
observations. Check original-source references, storage ownership, deadlines,
limits and snapshot identity before returning ready.

Classify a blocked result as input, configuration, storage, knowledge, deadline
or internal. Record the actual cause and retained evidence. If storage could not
be created, return the failure through the host response with no archive claim.

## Handoff

The [SolveState contract](references/handoff.md) retains the existing fields and
status values. Ready proceeds to problem decomposition. Blocked proceeds to the
coordinator's empty-result publication path with no candidate attempts.

The host enforces these rules. Current implementation coverage and remaining
mapping checks are recorded in the skill's project documentation.
