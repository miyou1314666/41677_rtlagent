# T05 test-only DUTs

These modules were authored from the sibling `testbench_config/positive/prompts/`
specifications, independently of generated SV and evaluator outputs. They are
software integration fixtures, not official reference RTL or runtime knowledge.

The six exN cases cover all frozen T02 traces. Additional state cases exercise
the corresponding closeout configurations. `memory.sv` matches read_latency=1/committed synchronous read_first samples,
read-disable holding, and retained storage across reset. The earlier synthetic
configuration incorrectly called that combinational reading; its timing and
prose were corrected without changing the independent numeric oracle.
It does **not** prove combinational read behavior between clock edges.

Mutants are created in an external run directory from explicit single edits;
expected outcomes are authored in the test/harness before execution. Successful
simulation says these configured checks passed, not that an official level was
achieved. Simulator runs require explicit configuration and never run in normal
unit checks.
