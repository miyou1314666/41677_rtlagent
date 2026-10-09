# Interpreting Vivado Evidence

Use this reference to turn one retained verification result into a bounded,
actionable observation. Keep the candidate hash, plan ID, input roles and actual
tool version attached to the result.

## Stage Meaning

Compilation checks source syntax and declarations. Elaboration resolves the
selected hierarchy and parameters and prepares a simulation snapshot. Behavioral
simulation evaluates the stimulus and expectations present in the frozen test.
Synthesis maps synthesizable logic for the selected device and reports the
resulting structure. These stages establish different facts.

The configured plan chooses the stages and artifacts. A DUT-only plan has no
behavioral testbench. A self-test plan elaborates the testbench top for simulation
and synthesizes only the DUT. Keep source roles clear when interpreting an error
in staged files such as `rtl_0.sv` and `tb_0.sv`.

## Read the First Causal Diagnostic

Start with the failed stage and its first explanatory error, then inspect nearby
diagnostics. Later unknown-module or unresolved-signal messages may follow from
an earlier declaration error. Preserve stable tool codes, the exact affected
module or signal, and trustworthy source locations.

| Evidence | Primary direction for diagnosis |
| --- | --- |
| Unsupported syntax or invalid declaration in DUT source | Candidate source, subject to configured language support |
| Unresolved DUT helper or wrong instance port | Candidate hierarchy and public interface |
| Error located in the frozen testbench | Testbench review with source-role evidence |
| Expected/actual mismatch from an executed assertion | Requirement, stimulus, sample time and DUT behavior |
| Missing executable or unsupported target installation | Tool or environment |
| License checkout denied | License |
| Incorrect command or invalid tool options | Invocation or configuration |
| Timeout, cancellation or unfinished cleanup | Execution budget and cancellation |
| Missing result data or changed source hash | Internal evidence integrity |

A successful license message is ordinary tool output. A missing pass marker
means the configured completion condition was not met; diagnose the retained
log before assigning a source-level cause.

## Simulation Coverage and Timing

Use only checks already present in the plan to describe coverage. Connect their
labels or assertions to the decomposition's verification obligations when that
mapping exists. Useful evidence includes reset behavior, simultaneous controls,
hold conditions, boundaries, state transitions and specified latency. Record
each only when the retained test actually exercises it.

For a sequential mismatch, inspect the order of clock edge, input drive,
nonblocking updates and output sampling. Preserve X/Z values and their check
semantics. Compare outputs during the valid interval required by the statement;
values outside that interval establish a failure only if the statement defines
them. A watchdog can bound a stalled simulation, but its expiration alone does
not identify which state or transaction caused the stall.

Keep the full waveforms as artifacts when produced. A waveform file proves that
signals were recorded; pass/fail comes from the required checks and completion
conditions. The model-origin self-test is useful local feedback, with its origin
and unreviewed coverage retained through candidate selection.

## Synthesis, Storage and Constraints

Read inferred storage in context. An unintended latch often points to missing
assignment paths; a required latch implements level-sensitive behavior. Likewise,
constant or direct-connection functions can legitimately leave few or no cells.
Classify an overly broad local synthesis policy separately from a functional
defect in the candidate.

Check unresolved black boxes against the supported dependencies. Use utilization
reports to state observed resource counts; apply limits only when the run's
requirements define them. A source-level estimate is not a resource report.

Identify the actual clocks and constraints in the retained script or XDC. Name
unconstrained paths or missing constraints when reported. Simulation timescale,
stimulus clock period and synthesis timing constraints are separate inputs.
Timing claims need the actual report, stage and constraints used. Synthesis
estimates do not establish place-and-route timing closure.

Preserve the configured DRC treatment. Board-related checks that the flow defers
remain visible with that disposition. Tool severity, policy disposition and
verified scope are separate facts in the retained evidence.

## Result and Repair Context

Build the summary from the failed stage, code, source role/location and observed
behavior. Include expected and actual values only when the assertion or report
provides them. Use `null` or an empty list for information that was not obtained.

Preserve a successful earlier stage when a later one fails. The current mapper
omits later dependent stages that never produced report records; a future schema
producer may add explicit `not_run` entries. A complete-plan pass requires all
required stage evidence for this candidate. Repair changes create a fresh
candidate that returns through static checks and the configured verification plan.

Archive before cleaning the workspace: structured results, logs, staged-input
identity, generated scripts and the artifacts that exist. Keep summaries short
enough for error retrieval and repair while retaining full files for inspection.
