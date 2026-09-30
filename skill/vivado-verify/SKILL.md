---
name: vivado-verify
description: Run and troubleshoot Fodex Verilog/SystemVerilog compilation, self-checking behavioral simulation and synthesis with installed Vivado, retaining logs and machine-checked results. Use for Vivado validation tasks in this repository.
---

# Vivado Verification

Audience: coding agents developing Fodex. This legacy location is not a
competition skill package; see [skill ownership](../../docs/skills.md).

Use this skill from the Fodex repository root. The executable workflow agent is
`python -B -m agent.vivado_agent`. On failure, the Agent already attaches compact
shared-experience matches and a current incident path. Do not load error-memory
or repair sibling skills during this verification phase. Read
[the validation record](references/validation.md) for the tested environment,
known limitations, and reproduction commands.

## Inputs and Scope

- Obtain the RTL files, design top, separate testbench files/top, actual target
  part and applicable XDC constraints. A real design requires an explicit part.
  Only `--demo` defaults to `xc7a35tcpg236-1`; this is not the competition target.
- Locate one complete native installation via `--vivado-root`,
  `FODEX_VIVADO_ROOT`, or `PATH`. The current runner uses
  `adapter/vivado_flow.py`; this is an implementation location, not a rule for
  new tools. Follow [the architecture](../../docs/architecture.md) for ownership.
  All four tools must belong to the same install.
- On Linux use native Linux Vivado when available. On WSL with Windows-only
  tools, explicitly launch Windows Python through WSL interop and run the same
  Agent module from the repository root. Pass the Vivado root as a Windows path;
  the Agent creates its tool work directory in Windows temporary storage.
  Read [the WSL guide](../../docs/WSL调用Windows-Vivado.md) for configuration,
  regression commands and the tested boundary. Linux Python automatic fallback
  and Docker-to-Windows execution are not implemented/verified by this route.
  Never execute a `.bat` as a Linux binary or use a UNC tool working directory.
- This version accepts standalone `.v`/`.sv` sources and `.xdc` constraints.
  Includes, external memory initialization, IP and custom libraries require an
  explicit dependency-handling extension before running. XDC is executable Tcl;
  inspect user-provided constraints as part of the task.

## Execution

Example RTL, testbenches and constraints belong in `examples/`, outside
the skill directory. This skill contains instructions and reference material only.
For the counter in `examples/counter/`, after configuring the install:

```sh
python -B -m agent.vivado_agent --demo
```

For a real design, substitute actual source paths and the actual part:

```sh
python -B -m agent.vivado_agent --rtl design.v --tb tb_design.sv --top design --tb-top tb_design --part ACTUAL_PART --xdc timing.xdc
```

Repeat `--rtl`, `--tb` or `--xdc` for multiple ordered inputs. Supply `--timeout`
for a measured workload (default 180 seconds per stage, maximum 3600). Standard
output defaults to a compact JSON summary. The complete result is always kept at
its `result_file`; use `--full-output` only when the complete JSON is explicitly
needed on standard output.

1. Review the testbench against the specification. Check reset, normal behavior,
   boundaries and relevant control inputs. Compare actual values with a reference
   using case inequality or assertions that catch X/Z. Sample sequential outputs
   after nonblocking assignments settle; keep a finite simulation watchdog.
2. Emit the exact line `FODEX_TB_PASS` only after all checks pass, then `$finish`.
   Use `$fatal(1, ...)` for failures. Never remove checks or alter expectations
   solely to get a passing result. The supplied counter testbench is an example,
   not a universal coverage guarantee.
3. Run the agent. It executes part/version preflight, `xvlog`, `xelab`, `xsim`,
   then `synth_design` in that order. Testbenches are excluded from synthesis.
   Inputs are copied to a unique system temporary directory and hashed; original
   sources are not modified. Keep the directory as evidence after completion.
   Start from the stdout summary and follow `result_file` only for evidence the
   current judgment or diagnosis requires.
4. Judge the run from the complete `result.json`, every failed-stage log,
   warnings, DRC findings and generated reports; the summary is navigation, not
   a replacement for stage evidence. A stage succeeds only with exit code 0, no timeout or
   fatal/error/critical-warning console lines, and its required marker/artifacts.
   Simulation requires a WDB, a VCD of testbench top-level signals, and the final pass marker. Synthesis requires a nonempty
   design without black boxes or inferred latches, a DCP, netlist and reports.
5. On failure, preserve the result and current log. If correction and rerun enter
   scope, end this leaf and hand off requirements, inputs, part/version, failed
   result and log, `error_memory.lesson_summaries`, incident path, and retry count
   to the self-contained `vivado-error-repair-loop` route. Do not load that leaf
   alongside this one. If only reporting the failure, report the retained
   evidence without beginning a repair.
6. When the task requires a native RTL or synthesis schematic, archive a
   successful attempt and invoke
   [vivado-schematic-export](../vivado-schematic-export/SKILL.md). For archived
   waveform or primitive-count PNGs, invoke
   [verification-plots](../verification-plots/SKILL.md). Judge each visual stage
   from its own manifest and actual output files.
7. At regression closeout, run `python -B -m agent.closeout run`. It prints a
   concise summary and retains complete output in the reported log; add
   `--verbose` only when streaming every test is needed. Contract coverage lives
   in `tests/contract`; opt-in real-tool coverage lives in `tests/integration`.
   Set `FODEX_TEST_VIVADO_ROOT` and use `--require-vivado` when required.

## Reporting Contract

- Keep default stdout compact. Report its decisive status/count fields and the
  `result_file`; open the complete result or stage logs only when their evidence
  is needed. Do not paste full result JSON into context by default.
- Use the actual `success`, stage results, version, part, source hashes and
  evidence paths. Do not claim a stage was run because its script was generated.
- `success=true` covers behavioral simulation and synthesis only. Report the
  `status` and `drc_findings` too. The board-only NSTD-1, UCIO-1 and CFGBVS-1
  findings are retained as deferred board checks; other severe DRC findings fail.
  Never change their severity or invent board constraints to hide them.
- A synthesized timing report is an estimate, not post-route timing closure.
  The agent always marks `timing_closure=not_verified`, `bitstream_ready=false`.
  No implementation, bitstream generation or hardware programming is included.
- When a stage times out, inspect `cleanup_error` in its stage record. A failed
  Windows process-tree kill followed by direct-process fallback does not prove
  that every descendant stopped; preserve the diagnostic and report this limit.
- Schematic SVGs are separate GUI exports. Report their source attempt and
  whether both native views were actually produced; simulation/synthesis success
  alone does not imply schematic export.
- Instructions guide the AI; deterministic checks enforce only the measurable
  workflow contract. They cannot prove arbitrary testbench coverage or prevent
  an AI with unrestricted file access from changing the checks. Keep tests and
  acceptance criteria under review.
