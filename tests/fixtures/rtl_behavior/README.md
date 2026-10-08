# Independent RTL behavior regressions

These are developer fixtures, not SET2 answers or competition runtime input.
They exercise the two reusable mistakes identified in retained SET2 failures:
using raw/stale operands after a transform, and accepting an incomplete token
sequence. Parameters, interfaces and requirements are independently specified
below. They do not establish model quality or official evaluation scores.

| ID | Fixture requirement | Independent check |
| --- | --- | --- |
| O1 | Unsigned five-bit payload, three-bit position; decode selects payload XOR 9, otherwise raw payload | All 32 payloads, both modes and all 8 positions |
| O2 | Contribution is position times the selected value, modulo 32; no storage or latency | Integer arithmetic oracle; zero and wrap cases included |
| S1 | On rising edges, detect consecutive accepted A,B,A; A=0, B=1, C=2 | Accepted-token history oracle independent of the prefix-state implementation |
| S2 | Overlap is allowed; repeated A restarts a prefix; C cannot complete a match | All length-six streams over A/B/C, stall, reset and abort events |
| S3 | valid=0 consumes no token; hit is a one-cycle pulse | Every edge is checked, including stalled edges |
| S4 | Synchronous reset or abort clears history and suppresses hit, including would-be completion | Exhaustive event streams plus coincident controls and valid-low cancellation |

`tests.integration.test_rtl_behavior` generates expected vectors from these
contracts. Testbenches compare with `!==` after combinational settling or clocked
nonblocking updates, finish all vectors, and have finite watchdogs. Compilation
must succeed for every variant. Only the intentional mutants may fail simulation,
and only with a completed mismatch report; tool errors/timeouts do not count as
successful detection. Two structurally different correct implementations per
fixture must pass the same checks.

Enable explicitly with `FODEX_TEST_IVERILOG` and `FODEX_TEST_VVP` set to executable
paths, then run `python -B -m unittest tests.integration.test_rtl_behavior -v`.
Neither variable set means the two real-tool tests are skipped. Partial/broken
configuration fails visibly. `FODEX_TEST_ARTIFACT_ROOT`, when supplied, must be
outside the repository; otherwise evidence uses system temp. Each run retains
tool versions, exact RTL/testbench/vector inputs and hashes, commands, exit codes,
logs, counts and explicit expected-mutant classifications.

This command runs Icarus behavioral simulation only. It does not call a model,
enable Agent selftests, modify Skills, synthesize RTL, or prove arbitrary designs.
