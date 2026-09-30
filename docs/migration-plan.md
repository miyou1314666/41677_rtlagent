# First Foundation Migration

This section records the completed *first foundation batch* at its original
scope. The later model/solver/service/Windows fusion is recorded in
[the architecture fusion record](fusion-record.md). Statements below that say
those components were "later" describe the first batch, not the current tree.

This is the first implementation batch of the approved [architecture](architecture.md),
not a whole-project refactor. It starts at remote `main`
`46b790676dfb678e5df685458ae198e6145c58bc` in
`/home/yl/Fodex-agent-foundation` on `refactor/agent-foundation`. The original
`/home/yl/Fodex` checkout remains the uncommitted source reference. The old
proposal based on `8ef5d9f` was superseded when main advanced; its earlier phase
counts are historical evidence, not this batch's acceptance.

## Scope and system flow

The current main has a deterministic Vivado CLI and legacy single-file xvlog
adapter, but no model-driven solver, HTTP service, or replaceable Windows bridge.
The CLI now calls `agent.tools.vivado.flow`. The flow discovers a native toolchain,
uses the core execution boundary for stages, and retains logs/results in `EDA_TMP`
or system temporary storage. `agent.run.artifacts.RunArtifacts` owns separate
per-task snapshots and hash-checked verification archives. Developer-only commands
in `scripts/` consume these public core APIs; production code never imports
`scripts/`. No model, service or Windows implementation was copied from the local
source checkout. The local `adapter.process` cleanup and local `adapter.vivado_flow`
total-deadline and scratch behavior informed the directly related migration.

| Original file / symbol | New owner | Treatment | Updated callers | Behavior change | Verification |
| --- | --- | --- | --- | --- | --- |
| `adapter/vivado_flow.py` `discover_tools`, `read_drc`, `run_flow`, `run_stage` | `agent/tools/vivado/flow.py` | Move implementation; extract process launch and quoting | `agent.vivado_agent`, schematic exporter, contract tests | `EDA_TMP`, optional total deadline and executor injection | Vivado contract/deadline tests |
| `adapter.__init__.run_flow` and `agent.vivado_agent.main` | Same thin compatibility entries | Necessary interface adjustment | Published Python import and CLI, developer wrapper | `adapter.run_flow` forwards to core; core CLI stops creating developer incidents | Import identity and CLI checks |
| `adapter/vivado_flow.py` `_command`, process wait/cleanup; local `adapter/process.py` `execute`, `ProcessResult` | `agent/tools/execution/native.py`, `base.py` | Merge confirmed duplicate execution paths | Vivado flow, execution tests | Cancellation and timeout kill children; managed-group mode remains | Native execution and interrupt tests |
| `agent/artifacts.py` `RunArtifacts` | `agent/run/artifacts.py` | Move original implementation | Archive tests and developer visualizers via archive format | None | Archive contract tests |
| `agent/closeout.py` `audit`, `run_suite`, `default_tests` | `scripts/closeout.py` | Move and update discovery | Developer CLI, closeout tests, guides | Discovers `tests/`; developer incident/run roots default outside source and are configurable | Closeout integration tests and CLI |
| `agent/error_memory.py` `consult_error_memory`, `remember_failure` | `scripts/incident_memory.py` | Move developer incident handling | Developer Vivado CLI, real-tool tests, closeout | Candidate CLI no longer creates global developer incident; developer command still records one | Incident contract and closeout tests |
| Developer catalog `skill/verilog-error-memory/references/error-memory.json` | `.agents/skills/verilog-error-memory/references/error-memory.json` | Move original 14-entry catalog | `scripts.incident_memory`, `scripts.closeout`, coding skill | Historical evidence kept; runtime never reads developer catalog | Reader/writer scan, incident tests |
| Selected verified RTL/tool lessons from developer catalog | `skill/rtl-knowledge/lessons.json` | Curate eight read-only entries | Later context integration only | No runtime loader or writer in this batch | JSON and boundary checks |
| `adapter/visualize.py`, `adapter/schematic_export.py` | `scripts/visualize.py`, `scripts/schematic_export.py` | Move original developer implementations | Developer commands and tests | Manifest records point to new renderer/exporter paths | Visualization and schematic tests |
| Nine `skill/*/SKILL.md` plus registry/checker | `.agents/skills/` | Move, correct routing, references and checker | Coding agents, README, Git/EDA guides | Git skills independent of RTL workflow; local links checked | Coding-skill checker |
| Five main `test_*.py` modules | `tests/unit`, `contract`, `integration` | Move and retarget imports/patches | `scripts.closeout.default_tests` | Test IDs change only by module path; live test accepts an explicitly installed part and timeout; one Windows path assertion compares resolved paths | Inventory mapping and Windows rerun below |
| Local `adapter.test_agent_tools.FoundationTests.test_process_timeout_and_literal_arguments` | `tests/unit/test_execution.py` | Extract source test | Native executor | None | Exact behavior retained |
| Existing README, architecture, skill, WSL, Git and archive guides | Maintained paths under `docs/`, README and coding skills | Update commands, links, ownership and historical labels | Developers | No runtime behavior | `scripts.check_docs_links` |
| No prior checker for package boundary or maintained-guide links | `scripts/check_boundaries.py`, `scripts/check_docs_links.py` | Narrow standard-library checks | Developer validation command | No production behavior | Checkers run in worktree and clean copy |

`adapter.run_vivado` and `adapter/adapter.py` remain the distinct legacy
single-file xvlog capability; they do not duplicate the full flow.
`adapter.run_flow` remains a thin `adapter.__init__` re-export because it was
listed in the old package's public `__all__`; remove it only after downstream
imports are inventoried and migrated. The retained
`agent.vivado_agent` CLI is used by the main README's historical interface and
WSL examples. It calls the new core flow and remains until those external users
have migrated and a separate compatibility decision is made. The developer
command is `python -B -m scripts.vivado_verify`; it invokes that same CLI with
incident recording. The old `agent.closeout`, `adapter.visualize`, and
`adapter.schematic_export` module commands have no remaining active repository
callers; maintained commands and tests use `scripts.*`. Historical dated records
keep their original paths as provenance.

The required behavior changes are limited to `EDA_TMP` scratch selection, the
optional aggregate `total_timeout`, native process cleanup on cancellation and
service-managed process groups, external developer incident storage, and test
selection. The archive algorithm, DRC findings, pass gates, exception-to-result
semantics, and visual output semantics are retained. The visual manifests now
record the new script path, so an old cached derivative will be regenerated on
first use; its source evidence remains unchanged.

The real-tool test's original default part `xc7a35tcpg236-1` is not installed
on this Windows host. Its first migrated positive run failed in preflight, with
the raw result retained outside the tree. The test now accepts
`FODEX_TEST_VIVADO_PART` and `FODEX_TEST_VIVADO_TIMEOUT`, so this host can
explicitly run the bundled counter against installed
`xczu3eg-sbva484-1-e` with a 300-second stage limit. Production part matching
and its default timeout are unchanged. A separate Windows contract test
compares resolved paths because Windows can return a long path for a temporary
directory that was created under its 8.3 short name; this preserves its
same-executable assertion.

## Dependency direction and deferred interfaces

Actual first-batch imports are `agent.vivado_agent → agent.tools.vivado.flow →
agent.tools.execution.native/base`; `agent.run.artifacts` has no repository
imports. `scripts.vivado_verify → agent.vivado_agent + scripts.incident_memory`,
`scripts.closeout → scripts.incident_memory`, and `scripts.schematic_export →
agent.tools.vivado.flow + scripts.visualize`. The legacy adapter has no import
into the new core. The standard-library checker `python -B -m
scripts.check_boundaries` checks these modules for forbidden dependencies and
cycles; module imports are also exercised before handoff.

A later solver can depend on model and verification interfaces; startup will
construct concrete model and platform clients. The future HTTP layer needs a
public solve API and request supervisor; Windows transport can implement the
core `CommandExecutor` contract. Those integrations, batch evaluation, model
hosting and GPU sampling are outside this batch. The baseline remains isolated
and unchanged.

## Test inventory and one-to-one mapping

Before relocation, main collected 30 IDs from five modules: 24 passed and six
were explicit environment skips (five real Vivado, one optional Matplotlib).
The source checkout collected 47 related IDs: its first run had two local HTTP
transport failures because proxy variables redirected loopback requests to a
502 response. Re-running the same 47 IDs with proxy variables removed yielded
41 passed and six skips. Only the source executor test belongs to this batch;
its RTL candidate, model transport and workspace tests belong to later batches.
The final collection is recorded below; the four additional behavior tests cover
execution failure, interruption, missing tools, total deadline and scratch
isolation. No test was split, merged, deleted or weakened. Windows rerun
identified two test-only portability defects: a short/long path spelling
comparison and a 5 ms wall-clock deadline that expired during Windows file
staging. The former now compares resolved paths; the latter advances an
injected clock after the first fake stage. Both assertions retain their
original behavioral requirement and pass on Linux and Windows.

| Old collected test ID | New collected test ID |
| --- | --- |
| `agent.test_artifacts.RunArtifactsTests.test_changed_archive_snapshot_cannot_be_selected` | `tests.contract.test_artifacts.RunArtifactsTests.test_changed_archive_snapshot_cannot_be_selected` |
| `agent.test_artifacts.RunArtifactsTests.test_changed_verification_evidence_cannot_be_selected` | `tests.contract.test_artifacts.RunArtifactsTests.test_changed_verification_evidence_cannot_be_selected` |
| `agent.test_artifacts.RunArtifactsTests.test_failed_attempt_cannot_be_selected` | `tests.contract.test_artifacts.RunArtifactsTests.test_failed_attempt_cannot_be_selected` |
| `agent.test_artifacts.RunArtifactsTests.test_repair_attempt_preserves_failure_after_reopening_archive` | `tests.contract.test_artifacts.RunArtifactsTests.test_repair_attempt_preserves_failure_after_reopening_archive` |
| `agent.test_artifacts.RunArtifactsTests.test_source_order_is_part_of_candidate_identity` | `tests.contract.test_artifacts.RunArtifactsTests.test_source_order_is_part_of_candidate_identity` |
| `agent.test_artifacts.RunArtifactsTests.test_verified_candidate_and_testbench_origin_reach_final` | `tests.contract.test_artifacts.RunArtifactsTests.test_verified_candidate_and_testbench_origin_reach_final` |
| `agent.test_artifacts.RunArtifactsTests.test_wrong_source_hash_cannot_be_linked_to_candidate` | `tests.contract.test_artifacts.RunArtifactsTests.test_wrong_source_hash_cannot_be_linked_to_candidate` |
| `agent.test_closeout.CloseoutTests.test_archived_failed_vivado_result_requires_incident` | `tests.integration.test_closeout.CloseoutTests.test_archived_failed_vivado_result_requires_incident` |
| `agent.test_closeout.CloseoutTests.test_expected_fault_injection_needs_post_assertion_evidence` | `tests.integration.test_closeout.CloseoutTests.test_expected_fault_injection_needs_post_assertion_evidence` |
| `agent.test_closeout.CloseoutTests.test_failed_unittest_is_logged_and_blocks_closeout` | `tests.integration.test_closeout.CloseoutTests.test_failed_unittest_is_logged_and_blocks_closeout` |
| `agent.test_closeout.CloseoutTests.test_real_test_marks_expected_result_after_assertions` | `tests.integration.test_closeout.CloseoutTests.test_real_test_marks_expected_result_after_assertions` |
| `agent.test_closeout.CloseoutTests.test_resolved_incident_requires_explicit_verified_lesson` | `tests.integration.test_closeout.CloseoutTests.test_resolved_incident_requires_explicit_verified_lesson` |
| `agent.test_vivado_agent.ContractTests.test_drc_summary_preserves_board_findings` | `tests.contract.test_vivado_agent.ContractTests.test_drc_summary_preserves_board_findings` |
| `agent.test_vivado_agent.ContractTests.test_error_memory_matches_lesson_and_previous_incident` | `tests.contract.test_vivado_agent.ContractTests.test_error_memory_matches_lesson_and_previous_incident` |
| `agent.test_vivado_agent.ContractTests.test_fatal_text_blocks_zero_exit` | `tests.contract.test_vivado_agent.ContractTests.test_fatal_text_blocks_zero_exit` |
| `agent.test_vivado_agent.ContractTests.test_native_linux_precedes_windows_install` | `tests.contract.test_vivado_agent.ContractTests.test_native_linux_precedes_windows_install` |
| `agent.test_vivado_agent.ContractTests.test_timeout_cleanup_diagnostic_reaches_incident` | `tests.contract.test_vivado_agent.ContractTests.test_timeout_cleanup_diagnostic_reaches_incident` |
| `agent.test_vivado_agent.ContractTests.test_timeout_kills_process` | `tests.contract.test_vivado_agent.ContractTests.test_timeout_kills_process` |
| `agent.test_vivado_agent.ContractTests.test_unknown_error_stays_unreviewed` | `tests.contract.test_vivado_agent.ContractTests.test_unknown_error_stays_unreviewed` |
| `agent.test_vivado_agent.ContractTests.test_unrecognized_drc_cannot_be_treated_as_clean` | `tests.contract.test_vivado_agent.ContractTests.test_unrecognized_drc_cannot_be_treated_as_clean` |
| `agent.test_vivado_agent.RealVivadoTests.test_bad_part_stops_before_compilation` | `tests.contract.test_vivado_agent.RealVivadoTests.test_bad_part_stops_before_compilation` |
| `agent.test_vivado_agent.RealVivadoTests.test_counter_full_flow` | `tests.contract.test_vivado_agent.RealVivadoTests.test_counter_full_flow` |
| `agent.test_vivado_agent.RealVivadoTests.test_fatal_even_after_pass_marker_blocks_synthesis` | `tests.contract.test_vivado_agent.RealVivadoTests.test_fatal_even_after_pass_marker_blocks_synthesis` |
| `agent.test_vivado_agent.RealVivadoTests.test_finish_without_checks_cannot_pass` | `tests.contract.test_vivado_agent.RealVivadoTests.test_finish_without_checks_cannot_pass` |
| `agent.test_vivado_agent.RealVivadoTests.test_syntax_error_stops_before_simulation` | `tests.contract.test_vivado_agent.RealVivadoTests.test_syntax_error_stops_before_simulation` |
| `adapter.test_schematic_export.SchematicExportTests.test_changed_rtl_or_checkpoint_is_rejected_before_launching_vivado` | `tests.unit.test_schematic_export.SchematicExportTests.test_changed_rtl_or_checkpoint_is_rejected_before_launching_vivado` |
| `adapter.test_visualize.VisualizeTests.test_archive_render_cache_and_invalidation` | `tests.unit.test_visualize.VisualizeTests.test_archive_render_cache_and_invalidation` |
| `adapter.test_visualize.VisualizeTests.test_archive_render_rejects_cross_attempt_and_changed_evidence` | `tests.unit.test_visualize.VisualizeTests.test_archive_render_rejects_cross_attempt_and_changed_evidence` |
| `adapter.test_visualize.VisualizeTests.test_trace_accepts_other_signals_and_unknowns` | `tests.unit.test_visualize.VisualizeTests.test_trace_accepts_other_signals_and_unknowns` |
| `adapter.test_visualize.VisualizeTests.test_vcd_reads_changes_and_rejects_ambiguous_leaf` | `tests.unit.test_visualize.VisualizeTests.test_vcd_reads_changes_and_rejects_ambiguous_leaf` |
| `adapter.test_agent_tools.FoundationTests.test_process_timeout_and_literal_arguments` (local source) | `tests.unit.test_execution.NativeExecutionTests.test_process_timeout_and_literal_arguments` |

New independent cases: `tests.unit.test_execution.NativeExecutionTests.test_execution_failure_retains_log`, `test_interrupt_kills_descendant`; `tests.contract.test_vivado_deadline.VivadoDeadlineTests.test_missing_tool_keeps_result_in_eda_scratch`, `test_total_deadline_stops_before_next_stage`.

## Verification record (2026-09-29)

The validation artifact root is `/home/yl/fodex-foundation-validation`. Raw
initial proxy failures remain in `source-before/tests.log`; their controlled
no-proxy rerun is `source-before/tests-no-proxy.log`. Main's pre-migration IDs
and output are in `main-before/`. The final worktree result, explicit incident
audit and before/after Git status (including ignored entries) are in
`final-verified/`. The source checkout stayed on `f0e1ce1b7aa081119a589486a02b3ca3efc0a83a`;
no reset, clean, stash or overlay was used there.

| Check / exact entry command | Exit | Result |
| --- | ---: | --- |
| `python3 -B -m scripts.closeout run` with the isolated environment below | 0 | 35 collected, 29 passed, 6 skipped; developer audit pending=0, archived_failures=0 |
| `python3 -B -m scripts.closeout check` with the same incident/run roots | 0 | Separate incident audit: resolved=0, expected_fault_injection=0, pending=0, archived_failures=0 |
| `python3 -B -m scripts.check_boundaries` | 0 | 19 modules, zero prohibited dependencies or cycles |
| `python3 -B .agents/skills/rtl-development-workflow/scripts/check_skill_sync.py` | 0 | Nine coding skills, eight explicit routes, local skill links valid |
| `python3 -B -m scripts.check_docs_links` | 0 | Eleven maintained guides, zero broken local links |
| `git diff --check` | 0 | No whitespace errors in tracked diff |
| `for m in agent.vivado_agent scripts.vivado_verify scripts.closeout scripts.visualize scripts.schematic_export; do python3 -B -m "$m" --help; done` | 0 each | CLI parsers import and return help |
| `python3 -B -m scripts.vivado_verify --demo` with no Vivado and isolated `EDA_TMP`/incidents | 1 expected | `success=false`, missing native installation, result and developer incident retained externally |
| `python3 -B -m agent.vivado_agent --demo` with no Vivado and isolated `EDA_TMP` | 1 expected | Same core failure; developer incident count unchanged |
| `python3 -B -m scripts.closeout check` with `FODEX_INCIDENTS_DIR=/home/yl/fodex-foundation-validation/cli/incidents` | 0 | Deliberate missing-tool case classified after assertions: expected_fault_injection=1, pending=0 |
| `python3 -B -m scripts.closeout run` from reconstructed `clean-copy-verified/` with the isolated `clean-run-verified/` roots | 0 | Same 35 tests, 29 passed, 6 skipped; audit passed |
| `python3 -B -m scripts.closeout run` from final `clean-copy-windows-final/` with isolated `clean-run-windows-final/` roots | 0 | 35 collected, 29 passed, 6 environment skips; audit pending=0 |
| Windows Python 3.14.3 `-B -m scripts.closeout run --require-vivado` with the isolated Windows environment below | 0 | 35 collected, 34 passed, one Linux-only `/proc` test skipped; all five real Vivado tests ran on Vivado 2026.1; audit expected_fault_injection=4, pending=0 |
| Same Windows command from `clean-copy-windows-final/`, with `clean-copy-real` external roots | 0 | 35 collected, 34 passed, one Linux-only skip; all five real-tool tests ran again; audit expected_fault_injection=4, pending=0 |
| Windows Python `-B -m scripts.closeout check` with final Windows incident/run roots | 0 | Separate audit: expected_fault_injection=4, pending=0, archived_failures=0 |
| Windows Python `-B -m scripts.visualize --run-dir ... --attempt 1 --signal tb_counter.clk --signal tb_counter.rst --signal tb_counter.en --signal tb_counter.count` | 0 | Real VCD waveform and synthesized primitive summary generated from a hash-checked archive |
| Windows Python `-B -m scripts.schematic_export --run-dir ... --attempt 1 --vivado-root ... --timeout 300` | 0 | Real Vivado GUI exported and validated RTL and synthesis SVGs from the hash-checked archive |
| Repeated plot and schematic commands against the same archive | 0 each | Both returned `cached`; output hashes still match their manifests |

For the full suite, the exact environment prefix was:

```sh
env -u HTTP_PROXY -u HTTPS_PROXY -u ALL_PROXY \
    -u http_proxy -u https_proxy -u all_proxy \
    TMPDIR=/home/yl/fodex-foundation-validation/final-verified/tmp \
    EDA_TMP=/home/yl/fodex-foundation-validation/final-verified/eda \
    FODEX_INCIDENTS_DIR=/home/yl/fodex-foundation-validation/final-verified/incidents \
    FODEX_RUNS_DIR=/home/yl/fodex-foundation-validation/final-verified/runs \
    PYTHONDONTWRITEBYTECODE=1 \
    XDG_CACHE_HOME=/home/yl/fodex-foundation-validation/final-verified/tmp \
    MPLCONFIGDIR=/home/yl/fodex-foundation-validation/final-verified/tmp \
    python3 -B -m scripts.closeout run
```

For the independent code copy, the same command ran after `cd
/home/yl/fodex-foundation-validation/clean-copy-verified`, with every
`final-verified` path above changed to `clean-run-verified` and with
`-u PYTHONPATH` added to `env`. The copy was built from `git archive HEAD`,
the working patch and nonignored untracked source, so it contains the whole
uncommitted change without carrying runtime outputs.

The Windows final command ran from this worktree in WSL, with Windows-local
scratch and developer records. WSLENV carries these explicitly configured
values into Windows Python; its child test process inherits them:

```sh
FODEX_TEST_VIVADO_ROOT='D:\AMD_software\2026.1\Vivado' \
FODEX_TEST_VIVADO_PART='xczu3eg-sbva484-1-e' \
FODEX_TEST_VIVADO_TIMEOUT='300' \
EDA_TMP='C:\Users\Administrator\AppData\Local\Temp\FodexFoundation20260929\final-real-fixed\eda' \
FODEX_INCIDENTS_DIR='C:\Users\Administrator\AppData\Local\Temp\FodexFoundation20260929\final-real-fixed\incidents' \
FODEX_RUNS_DIR='C:\Users\Administrator\AppData\Local\Temp\FodexFoundation20260929\final-real-fixed\runs' \
WSLENV='FODEX_TEST_VIVADO_ROOT:FODEX_TEST_VIVADO_PART:FODEX_TEST_VIVADO_TIMEOUT:EDA_TMP:FODEX_INCIDENTS_DIR:FODEX_RUNS_DIR' \
/mnt/c/Users/Administrator/AppData/Local/Programs/Python/Python314/python.exe \
    -B -m scripts.closeout run --require-vivado
```

The raw first positive failure (old demonstration part absent) remains under
`C:\Users\Administrator\AppData\Local\Temp\FodexFoundation20260929\eda` and
`...\incidents`. The first full Windows run's two software-test failures and
its closeout incident remain under `...\final-real`; they were not deleted or
reclassified as passing. The passing rerun is separate in `...\final-real-fixed`.
The final clean-code copy was rebuilt outside the worktree from Git's tracked
and nonignored untracked file inventory, copying only existing files. It
contains 81 source/documentation files, no `.git`, caches or generated tool
outputs. Its Linux suite ran with `TMPDIR`, `EDA_TMP`, `FODEX_INCIDENTS_DIR`,
`FODEX_RUNS_DIR`, `XDG_CACHE_HOME` and `MPLCONFIGDIR` pointed at
`/home/yl/fodex-foundation-validation/clean-run-windows-final` and proxy
variables unset. Its independent Windows real-tool rerun used the exact
Windows command above from that copy, replacing each `final-real-fixed`
component with `clean-copy-real`. Its log and incident audit are under
`C:\Users\Administrator\AppData\Local\Temp\FodexFoundation20260929\clean-copy-real`.

For direct reproduction from `/home/yl/fodex-foundation-validation/clean-copy-windows-final`,
the exact final test commands were:

```sh
env -u PYTHONPATH -u HTTP_PROXY -u HTTPS_PROXY -u ALL_PROXY \
    -u http_proxy -u https_proxy -u all_proxy \
    TMPDIR=/home/yl/fodex-foundation-validation/clean-run-windows-final/tmp \
    EDA_TMP=/home/yl/fodex-foundation-validation/clean-run-windows-final/eda \
    FODEX_INCIDENTS_DIR=/home/yl/fodex-foundation-validation/clean-run-windows-final/incidents \
    FODEX_RUNS_DIR=/home/yl/fodex-foundation-validation/clean-run-windows-final/runs \
    PYTHONDONTWRITEBYTECODE=1 \
    XDG_CACHE_HOME=/home/yl/fodex-foundation-validation/clean-run-windows-final/tmp \
    MPLCONFIGDIR=/home/yl/fodex-foundation-validation/clean-run-windows-final/tmp \
    python3 -B -m scripts.closeout run

FODEX_TEST_VIVADO_ROOT='D:\AMD_software\2026.1\Vivado' \
FODEX_TEST_VIVADO_PART='xczu3eg-sbva484-1-e' \
FODEX_TEST_VIVADO_TIMEOUT='300' \
EDA_TMP='C:\Users\Administrator\AppData\Local\Temp\FodexFoundation20260929\clean-copy-real\eda' \
FODEX_INCIDENTS_DIR='C:\Users\Administrator\AppData\Local\Temp\FodexFoundation20260929\clean-copy-real\incidents' \
FODEX_RUNS_DIR='C:\Users\Administrator\AppData\Local\Temp\FodexFoundation20260929\clean-copy-real\runs' \
WSLENV='FODEX_TEST_VIVADO_ROOT:FODEX_TEST_VIVADO_PART:FODEX_TEST_VIVADO_TIMEOUT:EDA_TMP:FODEX_INCIDENTS_DIR:FODEX_RUNS_DIR' \
/mnt/c/Users/Administrator/AppData/Local/Programs/Python/Python314/python.exe \
    -B -m scripts.closeout run --require-vivado
```

The plot and GUI commands used a `RunArtifacts` archive made from the first
successful migrated counter result, under the same external Windows validation
root. The archive's input hashes and verification evidence were checked by the
exporters. The exact export commands were:

```sh
WIN_PY='/mnt/c/Users/Administrator/AppData/Local/Programs/Python/Python314/python.exe'
ARCHIVE='C:\Users\Administrator\AppData\Local\Temp\FodexFoundation20260929\gui-archive\counter_real'
MPLCONFIGDIR='C:\Users\Administrator\AppData\Local\Temp\FodexFoundation20260929\gui-archive\mpl' \
WSLENV='MPLCONFIGDIR' "$WIN_PY" -B -m scripts.visualize \
    --run-dir "$ARCHIVE" --attempt 1 --signal tb_counter.clk \
    --signal tb_counter.rst --signal tb_counter.en --signal tb_counter.count
TEMP='C:\Users\Administrator\AppData\Local\Temp\FodexFoundation20260929\gui-archive\scratch' \
TMP='C:\Users\Administrator\AppData\Local\Temp\FodexFoundation20260929\gui-archive\scratch' \
WSLENV='TEMP:TMP' "$WIN_PY" -B -m scripts.schematic_export \
    --run-dir "$ARCHIVE" --attempt 1 \
    --vivado-root 'D:\AMD_software\2026.1\Vivado' --timeout 300
```

The archive contains `waveform_full.png` (43,830 bytes),
`synthesis_summary.png` (32,344 bytes), `rtl_schematic.svg` (4,161 bytes)
and `synthesis_schematic.svg` (17,181 bytes), plus the two manifests and
the retained GUI Tcl/console evidence. The GUI exporter validated both SVG
documents and their labels. GUI execution and all derivative files stayed
outside the worktree.

Final `git status --short --ignored` snapshots are
`/home/yl/fodex-foundation-validation/final-after-windows/status-before-final.txt`
and `status-after-final.txt`; `cmp` returned zero and neither snapshot contains an
ignored entry. The independent clean-code copy matches all 81 files in the
worktree's Git file inventory byte for byte after the final documentation and
skill updates.

The full worktree test used `tests/` discovery; all 30 old main test IDs map
to new IDs in the table above, with zero missing. Five additional IDs comprise
one extracted local executor test and four new behavior tests. The clean copy
was reconstructed outside the worktree from `git archive HEAD`, the working diff
and nonignored untracked source; it had no `.git`, Python caches, run directories
or generated EDA files. The final-verified `git status --short --ignored` snapshots
were byte-identical before and after execution and showed zero ignored files.
Raw logs, scratch, deliberate missing-tool results and fault-injection evidence
remain under the external artifact root, not in source directories.
The original unclassified missing-tool incident is preserved as
`cli/missing-tool-original-incident.json`; the audited incident records the
assertion evidence without changing the original result or console output.

The Linux suite's six skips are five explicitly unconfigured real-Vivado tests
and one optional Matplotlib plot test (module unavailable). The Windows suite
ran all five real-tool tests; only the Linux `/proc` cancellation test was
inapplicable there and skipped. The successful counter result records all five
stages, `CHECKS=67`, `success=true`, and `bitstream_ready=false`. Model/API,
HTTP, the WSL-to-Windows bridge adapter, batch evaluation and deployment are
later batches. A passing suite does not establish official L2/L3.

The official repository at `afd135e7ba5f6ec4c6d77e7c927c894327537801`
was read for the [API contract](https://gitee.com/Vickyiii/rtlagent2026/blob/main/docs/API_CONTRACT.md)
and [scoring rules](https://gitee.com/Vickyiii/rtlagent2026/blob/main/SCORING.md).
This batch adds no grading claim. Both `baseline.py` and `run_baseline.sh` match
the official files byte for byte: SHA-256
`537783e39db22079c33c19af475dbdb760a29ff1656a48c481d434131f84fb51`
and `5c46c40d32c0cf4c4e1dc52ae12e60f8396a0deccafaa4e6f69d7316a3482e75`.
