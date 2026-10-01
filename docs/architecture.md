# System Architecture

Status: approved ownership model; the foundation and current fusion are implemented on
`refactor/agent-foundation`. Deployment and model selection remain later work.
Implementation status and migration gates belong in
[the migration plan](migration-plan.md).

## Purpose and external contracts

Fodex generates RTL with a model, checks candidates, and uses bounded feedback to
improve them. The service and command-line entry points share one solving core.
Model selection and deployment configuration are replaceable without changing
the solving policy. Developer diagnostics and contributor workflows are separate
from the submitted agent.

External requirements come from the official
[API contract](https://gitee.com/Vickyiii/rtlagent2026/blob/main/docs/API_CONTRACT.md)
and [scoring rules](https://gitee.com/Vickyiii/rtlagent2026/blob/main/SCORING.md).
Internal module names and the layout in this document are team design decisions.

| Contract | Consequence for the design |
| --- | --- |
| Authenticated health and synchronous solve endpoints; agent and baseline share one service/configuration | Transport validates requests and dispatches modes before constructing the agent. Health must reflect actual readiness. |
| Single-task directory entry; RTL interface may be absent | Read the supplied problem without requiring `interface.txt`; unsupported interface inference is unknown, not a successful check. |
| Every model/tool call is traced | Record calls and results at their invocation boundaries, including failures and unavailable tools. |
| Per-request deadline, isolated runs, empty solution when unsolved | Own a monotonic deadline and output directory per run; reserve time for cancellation and publication. |
| Official baseline is unchanged and bypasses agent/tools/skills | Invoke the existing baseline entry separately; share inference configuration, never solver context or repair policy. |
| Vivado is the official evaluator; reference testbenches are not given to the agent | Keep self-test evidence distinct from official functional correctness. |
| Final execution is offline on the specified platform; development APIs are allowed | Keep model endpoints configurable. Deployment validation is a separate acceptance task. |
| EDA work uses local disk and the provided environment paths | Resolve installation/work roots in startup configuration; do not hard-code a developer's paths or run Vivado in the source tree. |

## Main flow

```mermaid
flowchart TD
    HTTP[HTTP request] --> Dispatch[Validate, isolate, dispatch mode]
    Dispatch -->|baseline| Baseline[Unchanged official baseline]
    Dispatch -->|agent| Solve[Single solving core]
    CLI[Single-task CLI] --> Solve
    Solve --> Context[Problem, selected knowledge, bounded feedback]
    Context --> Model[Model client]
    Model --> Candidate[Candidate snapshot]
    Candidate --> Tools[Interface checks and Vivado verification]
    Tools --> Decision{Result and remaining budget}
    Decision -->|repair justified| Context
    Decision -->|stop| Publish[Selected candidate or empty solution]
    Solve --> Evidence[Trace and per-attempt evidence]
    Tools --> Evidence
```

The host controls the initial tool sequence: inexpensive source/interface checks,
then the configured Vivado stages. The runtime decides whether another model call
is useful; a tool never starts a repair loop. Native model tool calling can be
evaluated later without moving tool definitions into a platform adapter.

If self-tests are enabled, derive their expectations from the problem and record
their origin. Freeze the testbench for a candidate-repair sequence. A suspected
testbench defect stops that sequence or starts a separately recorded verification
plan; it must not silently change expectations to make a candidate pass.

## Modules and dependency direction

The table defines owners and allowed imports. File names are target locations;
they are introduced with the corresponding implementation, not as empty scaffolds.

| Owner | Responsibility | Allowed dependencies |
| --- | --- | --- |
| `agent/solver/` | Generation/repair decisions, budget, candidate selection | Context, run, model interface and verification interface; no concrete clients or adapters |
| `agent/context/` | Bounded prompts and curated read-only runtime knowledge | Standard library and explicit knowledge input; no developer incident store |
| `agent/models/` | Model interface and one sanitized OpenAI-compatible client | Model-local types; no solver, Vivado or service imports |
| `agent/verification/` | Frozen self-tests and candidate/full-flow organization | Model interface, core tools and run; no solver decisions |
| `agent/tools/types.py` | Shared tool observation values (`ToolResult`, `Status`) | Standard library only; no implementations |
| `agent/tools/rtl.py`, `vivado/` | RTL text checks, tool discovery, stages, DRC and result judgment | Core execution boundary; no model, service or developer audit |
| `agent/tools/execution/` | Result/interface types and native subprocess cleanup | OS/process primitives; no model, service or repair policy |
| `agent/run/` | Workspace, append-only events, evidence integrity and selection | Filesystem and value types; no tool launch or developer audit |
| `adapter/windows/` | WSL transport, portable evidence bundle, Windows worker and Job Object | Core tool execution and transport types; no solver policy |
| `adapter.run_vivado` | Thin compatibility entry for single-file `agent.tools.vivado.single_file` | No second compiler implementation |
| `agent/main.py`, `bootstrap.py`, `config.py` | CLI/startup composition and concrete model/backend selection | Required runtime components and selected adapters |
| `serve/` | HTTP validation, readiness and worker supervision | Public solve API and isolated baseline invocation |
| `scripts/` | Developer verification, regression, incident audit, plots, schematic export and batch evaluation | Public production APIs; production modules never import scripts |

Solver and core tools must not import `adapter` implementations. Startup may
inject a Windows bridge; the bridge implements the interface owned by the core.
Native competition execution remains available under `agent/tools/` when the
optional bridge is omitted. A platform adapter translates paths, transports files
and controls execution; it does not decide whether RTL satisfies a requirement.

The active composition is `agent.main` → `agent.bootstrap` →
`agent.solver.runtime`. The solver imports `agent.models.base`,
`agent.context`, `agent.verification` and `agent.run`; bootstrap injects the
concrete model client and either native or Windows verification functions.
Verification calls `agent.tools.rtl` and `agent.tools.vivado`; core tools call
`agent.tools.execution.native`. `adapter.windows.worker` is a separate
Windows process that invokes those same core Vivado functions after validating
the transport manifest. It is the platform-loading exception, not a second
Vivado verdict implementation. `serve` starts an isolated `agent.main` or
baseline worker and never copies the solve loop.

`agent.tools.types` owns the immutable `ToolResult` observation and `Status`.
`agent.verification.base` exposes that same value type at the solver's allowed
verification interface; it does not define a second contract or expose concrete
tool implementations. Native tools, verification and Windows transport results
therefore share one type and its serialization fields.

Package initializers follow their package's dependency rules. Re-exporting a
small public interface is allowed; importing a package root does not permit a
solver or tool to reach adapters, concrete clients or developer code.

Model HTTP integration belongs to the agent's model layer: switching an API URL
to a local inference service does not make model interaction disposable tooling.
Keep provider-specific parsing there rather than adding provider branches to the
solver. Share abstractions only where two callers need the same semantics; avoid
a generic plugin framework or a catch-all `utils` package.

## Boundary contracts

Use explicit values and small call interfaces; do not introduce a framework just
to implement these boundaries. These are internal semantics, not extra fields in
the official HTTP response.

| Boundary | Input | Output / ownership |
| --- | --- | --- |
| Solve | Problem, optional interface, limits, injected model/verifier, run storage | Candidate or empty solution, stop reason, verification scope and trace |
| Model | Messages, remaining timeout, generation configuration | Text, completion reason and reported usage; explicit request/response failure |
| Verification | Candidate snapshot, target, optional frozen testbench and stage budget | Stage outcome, failure kind, bounded diagnostics and evidence references |
| Execution | Argument vector, controlled environment, working directory and deadline | Exit status, timeout/cancellation state, stdout/stderr references and cleanup result |
| Archive | Candidate/testbench snapshots, source hashes and verification result | Immutable attempt evidence and an explicit publication/selection record |

Keep verification outcome (`passed`, `failed`, `unavailable`, `unknown`) separate
from failure cause (candidate, testbench, environment, cancellation, internal
defect). Preserve this distinction through feedback and reporting. The runtime
owns retries; a retry suggestion is not permission to exceed the remaining
budget. Unknown usage, missing logs, or absent checks must not become zero usage
or a passing stage.

Library defects remain visible as typed failures/exceptions until an entry-point
boundary records and translates them. Candidate rejection is ordinary solve data.
The transport can return a valid empty solution for an unsolved task while the
trace retains why it stopped; it must not hide a broken service as readiness.
A `failed` verdict rejects that candidate even when `retryable` is false.
Retry permission controls the next attempt, not eligibility for publication.

## State and resource lifecycle

- Configuration is resolved at startup and passed to a run. The solver does not
  read changing global environment variables during a repair loop.
- A request gets an internal run identifier; external task IDs and nonces remain
  metadata, not unchecked path components. Separate repeated samples/requests.
- The run owns its deadline, snapshots, trace and final output. Candidate attempts
  get separate EDA directories on local disk. Retain enough evidence before any
  temporary-directory cleanup; never delete the only copy of a failure log.
- The outer worker supervisor owns hard cancellation. Execution backends must
  participate in that lifecycle and report whether descendants actually stopped.
  Normal completion, timeout and service shutdown all need cleanup evidence.
- Runtime knowledge is read-only during a solve. Candidate failures stay with
  their run. The designed `skill/rtl-solving-workflow/` may later support
  extracting untrusted experience candidates into that run after publication is
  safe, but promotion remains a separate curation operation. Active solves never
  mutate their knowledge snapshot, shared skills or a global developer bug queue.
- A selected answer and a verified answer are different states. Preserve the
  current strict archive-selection checks; introduce an explicit unverified
  publication path rather than weakening them to accept any nonempty candidate.

## Target layout and tests

Only present implementations are shown; future deployment and packaging work is
not represented as completed code.

```text
agent/
  main.py, bootstrap.py, config.py       # composition and single-task CLI
  solver/, context/, models/             # bounded solve, knowledge and model client
  verification/                          # self-tests and verification organization
  tools/
    rtl.py                               # RTL source checks
    execution/base.py, native.py         # native process and cleanup
    vivado/flow.py, candidate.py,
      single_file.py                     # full, DUT-only and legacy compile
  run/artifacts.py, events.py,
    workspace.py                         # archive, trace and rooted files
adapter/windows/                         # removable Windows bridge and worker
serve/                                   # HTTP and request supervision
skill/rtl-solving-workflow/              # runtime workflow specification; not yet loaded
skill/rtl-run-initialization/            # run-state initialization leaf; not yet loaded
skill/rtl-problem-decomposition/         # problem-definition leaf; not yet loaded
skill/rtl-design-memory-retrieval/       # promoted design-pattern retrieval leaf; not yet loaded
skill/rtl-candidate-generation/          # complete candidate generation leaf; not yet loaded
skill/rtl-static-check/                  # pre-Vivado structural gate leaf; not yet loaded
skill/rtl-vivado-verification/           # evidence-preserving Vivado verification leaf; not yet loaded
skill/rtl-error-memory-retrieval/        # promoted error-lesson retrieval leaf; not yet loaded
skill/rtl-candidate-repair/              # bounded complete-candidate repair leaf; not yet loaded
skill/rtl-candidate-selection/           # evidence-based selection/publication leaf; not yet loaded
skill/rtl-experience-extraction/         # post-publication run-local extraction leaf; not yet loaded
skill/rtl-experience-promotion/          # authorized out-of-band promotion leaf; not yet loaded
skill/rtl-knowledge/                     # curated read-only lessons
.agents/skills/                          # repository coding procedures
tests/
  unit/, contract/, integration/
  fixtures/                              # Windows Job Object probe
examples/                                # runnable RTL/testbench/constraint examples
scripts/                                 # implemented developer commands and checks
docs/                                    # architecture, guides and historical evidence
```

Keep `Dockerfile`, `run.sh`, `run_baseline.sh` and the official baseline at the
root. Retain existing model/report locations until a delivery-specific change
maps them to official packaging. No `src/` conversion or test framework change is
needed to establish these boundaries.

Software tests belong under `tests/`; RTL testbenches are inputs to verification,
not Python test modules. Public examples belong in `examples/`, private evaluation
datasets outside production packages. Identify live API, real Vivado, GUI and
platform requirements separately from unit/contract/integration scope.
Test-discovery changes must inventory every existing test, including unmerged
local additions. Report each removed or split test and its replacement coverage.

## Extending the implemented system

| Change | Implementation and wiring | Verification |
| --- | --- | --- |
| Model implementation | Implement `agent.models.base.Model` under `agent/models/`; select it in `bootstrap.build_runtime`. Keep provider parsing out of solver policy. | Model transport/response tests; an injected model in runtime tests |
| RTL or FPGA tool capability | Implement under `agent/tools/` using the shared observation/execution contracts. Organize candidate or frozen-self-test use under `agent/verification/`; solver consumes that verification interface. | Tool contract tests and the affected verification/runtime behavior |
| Environment backend | Implement transport/execution in `adapter/`; select and inject it in `bootstrap.verification_backend`. Invoke the existing core checks and verdict logic. | Backend contract, cancellation/evidence tests and native startup with the adapter omitted |
| Solve policy | Change `agent/solver/` using injected model/verifier interfaces and run-owned state. | Prompt, retry, deadline, selection and publication behavior |
| HTTP behavior | Change `serve/`; use the same public CLI worker and isolated baseline route. | Request parsing, authentication, isolation and worker supervision |
| Developer command | Add under `scripts/` using production APIs; keep fixtures under `tests/fixtures/`. | Command behavior and generated-output isolation |

Validate imports with `python3 -B -m scripts.check_boundaries` and guide links
with `python3 -B -m scripts.check_docs_links`. Use the maintained test runner
and the coding skills for the affected checks. Supply live dependencies
explicitly and keep their evidence outside the source tree. Skill routing is
maintained separately as described in [skill ownership](skills.md).

## Decisions and alternatives

- Keep the existing root packages: this preserves official entry paths and limits
  migration to meaningful ownership changes rather than adding packaging work.
- Keep core tools with the agent and inject platform execution. Keeping everything
  under `adapter/` makes removal of a development backend remove contest logic;
  putting all platform branches in the runtime makes backend replacement invasive.
- Keep host-controlled verification initially. It fits the existing bounded loop
  and permits model comparisons without assuming reliable native tool selection.
- Keep coding skills separate from runtime knowledge. Loading the development
  library into the model exposes Git/maintenance instructions and wastes context.
- Move tests into behavior-owned `tests/` packages and compare collected IDs.
  Model, service and Windows tests now cover their corresponding implementations.

The review should trace both one successful request and one timed-out request
across these owners, and check that replacing the model endpoint or Windows bridge
does not change solving policy. Migration acceptance is specified separately so
that a design document cannot stand in for working code or measured tool results.
