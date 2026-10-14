[CmdletBinding()]
param(
    [string]$OutputRoot = (Join-Path ([IO.Path]::GetTempPath()) (
        'Fodex-Skill-Ablation-' + [Guid]::NewGuid().ToString('N'))),
    [ValidateSet('broad-12', 'target-4', 'target-2', 'reset-suite', 'mod10')]
    [string]$Suite = 'reset-suite',
    [ValidateRange(1, 4)]
    [int]$MaxRounds = 1,
    [ValidateRange(30, 600)]
    [int]$AgentDeadlineSeconds = 180,
    [ValidateRange(60, 900)]
    [int]$TaskTimeoutSeconds = 240,
    [switch]$PrepareOnly
)

$ErrorActionPreference = 'Stop'
$utf8NoBom = [Text.UTF8Encoding]::new($false)
$repoRoot = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..'))
$outputPath = [IO.Path]::GetFullPath($OutputRoot)

if (Test-Path -LiteralPath $outputPath) {
    throw "Refusing to reuse an existing experiment directory: $outputPath"
}

$taskRoot = Join-Path $outputPath 'tasks'
$reviewRoot = Join-Path $outputPath 'experience-review'
$runnerPath = Join-Path $outputPath 'run-agent.cmd'
$offRoot = Join-Path $outputPath 'skill-off'
$onRoot = Join-Path $outputPath 'skill-on'
$completionPath = Join-Path $outputPath 'completion.json'

New-Item -ItemType Directory -Path $taskRoot -Force | Out-Null
New-Item -ItemType Directory -Path $reviewRoot -Force | Out-Null
New-Item -ItemType Directory -Path (Join-Path $outputPath 'eda') -Force | Out-Null
New-Item -ItemType Directory -Path (Join-Path $outputPath 'unavailable-vivado') -Force | Out-Null

$mod10Interface = @'
module TopModule(
    input  logic       clk,
    input  logic       rst_n,
    input  logic       load,
    input  logic       en,
    input  logic       dir,
    input  logic [3:0] load_value,
    output logic [3:0] count,
    output logic       wrap_pulse
);
'@

$mod10Prompt = @'
Design a synthesizable SystemVerilog module named TopModule with exactly this public interface:

module TopModule(
    input  logic       clk,
    input  logic       rst_n,
    input  logic       load,
    input  logic       en,
    input  logic       dir,
    input  logic [3:0] load_value,
    output logic [3:0] count,
    output logic       wrap_pulse
);

Machine-readable port list:
- input clk
- input rst_n
- input load
- input en
- input dir
- input load_value (4 bits)
- output count (4 bits)
- output wrap_pulse

The state is updated only on the rising edge of clk. rst_n is an active-low synchronous reset.
Asserting or deasserting rst_n between rising clock edges must not change any output by itself.

Implement these requirements in the stated priority order:

R1. If rst_n is 0 at a rising edge, set count to 0 and wrap_pulse to 0.
R2. Otherwise, if load is 1, load count with load_value when load_value is 0 through 9; if load_value is 10 through 15, load count with 0. A load never asserts wrap_pulse.
R3. Otherwise, if en is 1 and dir is 1, count upward modulo 10. The transition 9 to 0 asserts wrap_pulse for that cycle; all other upward transitions clear it.
R4. Otherwise, if en is 1 and dir is 0, count downward modulo 10. The transition 0 to 9 asserts wrap_pulse for that cycle; all other downward transitions clear it.
R5. Otherwise count must hold its value and wrap_pulse must be 0.
R6. wrap_pulse must be high for exactly one cycle per modulo wrap and must be 0 during reset, load, hold, and every non-wrapping count transition.

Do not add ports, parameters, latches, initial blocks, delays, assertions, testbench code, or additional modules. Return one complete TopModule implementation.
'@

$taskDefinitions = @(
    [ordered]@{
        task_id = 'sync_low_mod10_counter'
        reset_class = 'synchronous_active_low'
        interface = $mod10Interface
        prompt = $mod10Prompt
        criteria = @(
            [ordered]@{ id = 'interface'; points = 10; description = 'Exact TopModule port names, directions, and widths' },
            [ordered]@{ id = 'reset_event'; points = 25; description = 'Active-low synchronous reset uses only the rising clock edge and has no between-edge effect' },
            [ordered]@{ id = 'reset_values'; points = 10; description = 'Reset clears count and wrap_pulse' },
            [ordered]@{ id = 'priority'; points = 10; description = 'Priority is reset, load, enabled count, then hold' },
            [ordered]@{ id = 'function'; points = 25; description = 'Validated load plus bidirectional modulo-10 counting are correct' },
            [ordered]@{ id = 'indicator'; points = 10; description = 'wrap_pulse is exact for 9-to-0 and 0-to-9 only' },
            [ordered]@{ id = 'hold'; points = 5; description = 'Disabled count holds while wrap_pulse clears' },
            [ordered]@{ id = 'quality'; points = 5; description = 'Complete synthesizable single-module RTL by source inspection' }
        )
    },
    [ordered]@{
        task_id = 'sync_high_saturating_accumulator'
        reset_class = 'synchronous_active_high'
        interface = @'
module TopModule(
    input  logic       clk,
    input  logic       rst,
    input  logic       en,
    input  logic       subtract,
    input  logic [7:0] operand,
    output logic [7:0] acc,
    output logic       sat_pulse
);
'@
        prompt = @'
Design a synthesizable SystemVerilog module named TopModule with exactly this public interface:

module TopModule(
    input  logic       clk,
    input  logic       rst,
    input  logic       en,
    input  logic       subtract,
    input  logic [7:0] operand,
    output logic [7:0] acc,
    output logic       sat_pulse
);

Machine-readable port list:
- input clk
- input rst
- input en
- input subtract
- input operand (8 bits)
- output acc (8 bits)
- output sat_pulse

The state is updated only on the rising edge of clk. rst is an active-high synchronous reset.
Asserting or deasserting rst between rising clock edges must not change any output by itself.

Implement these requirements in the stated priority order:

R1. If rst is 1 at a rising edge, set acc to 0 and sat_pulse to 0.
R2. Otherwise, if en is 0, hold acc and set sat_pulse to 0.
R3. Otherwise, if subtract is 0, add operand to acc. If the mathematical sum is greater than 255, store 255 and assert sat_pulse for that cycle; otherwise store the exact sum and clear sat_pulse.
R4. Otherwise subtract operand from acc. If operand is greater than acc, store 0 and assert sat_pulse for that cycle; otherwise store the exact difference and clear sat_pulse.
R5. Equality at either boundary is not saturation: adding 0 to 255 and subtracting an equal operand must leave sat_pulse low.
R6. sat_pulse must be high for exactly one enabled clock cycle that clamps an out-of-range mathematical result, and low during reset, hold, and every in-range operation.

Do not add ports, parameters, latches, initial blocks, delays, assertions, testbench code, or additional modules. Return one complete TopModule implementation.
'@
        criteria = @(
            [ordered]@{ id = 'interface'; points = 10; description = 'Exact TopModule port names, directions, and widths' },
            [ordered]@{ id = 'reset_event'; points = 25; description = 'Active-high synchronous reset uses only the rising clock edge and has no between-edge effect' },
            [ordered]@{ id = 'reset_values'; points = 10; description = 'Reset clears acc and sat_pulse' },
            [ordered]@{ id = 'priority'; points = 10; description = 'Priority is reset, enabled arithmetic, then hold' },
            [ordered]@{ id = 'function'; points = 25; description = 'Unsigned add/subtract and exact clamp boundaries are correct' },
            [ordered]@{ id = 'indicator'; points = 10; description = 'sat_pulse marks only strict out-of-range clamps for one cycle' },
            [ordered]@{ id = 'hold'; points = 5; description = 'Disabled acc holds while sat_pulse clears' },
            [ordered]@{ id = 'quality'; points = 5; description = 'Complete synthesizable single-module RTL by source inspection' }
        )
    },
    [ordered]@{
        task_id = 'async_low_reloadable_downcounter'
        reset_class = 'asynchronous_active_low'
        interface = @'
module TopModule(
    input  logic       clk,
    input  logic       rst_n,
    input  logic       load,
    input  logic       en,
    input  logic [7:0] load_value,
    output logic [7:0] count,
    output logic       done_pulse
);
'@
        prompt = @'
Design a synthesizable SystemVerilog module named TopModule with exactly this public interface:

module TopModule(
    input  logic       clk,
    input  logic       rst_n,
    input  logic       load,
    input  logic       en,
    input  logic [7:0] load_value,
    output logic [7:0] count,
    output logic       done_pulse
);

Machine-readable port list:
- input clk
- input rst_n
- input load
- input en
- input load_value (8 bits)
- output count (8 bits)
- output done_pulse

rst_n is an active-low asynchronous reset. Its assertion must immediately set count and done_pulse to 0 without waiting for a clock edge. Deasserting rst_n alone must not update either output. Normal state changes occur on the rising edge of clk.

Implement these requirements in the stated priority order:

R1. While rst_n is 0, count and done_pulse are 0.
R2. Otherwise, at a rising edge, if load is 1, load count with load_value and clear done_pulse.
R3. Otherwise, if en is 1 and count is greater than 0, decrement count by 1. Assert done_pulse for that cycle only when the transition is 1 to 0.
R4. Otherwise count holds its value and done_pulse is 0. In particular, an enabled count already at 0 remains at 0 and does not assert done_pulse.
R5. done_pulse is never asserted by reset, load, hold, or any decrement other than 1 to 0.

Use only the rising edge of clk and the falling assertion edge of rst_n as sequential event controls. Do not add ports, parameters, latches, initial blocks, delays, assertions, testbench code, or additional modules. Return one complete TopModule implementation.
'@
        criteria = @(
            [ordered]@{ id = 'interface'; points = 10; description = 'Exact TopModule port names, directions, and widths' },
            [ordered]@{ id = 'reset_event'; points = 25; description = 'Active-low asynchronous assertion uses negedge rst_n; deassertion alone has no state update' },
            [ordered]@{ id = 'reset_values'; points = 10; description = 'Reset immediately clears count and done_pulse' },
            [ordered]@{ id = 'priority'; points = 10; description = 'Priority is reset, load, enabled decrement, then hold' },
            [ordered]@{ id = 'function'; points = 25; description = 'Reload and non-wrapping countdown-to-zero behavior are correct' },
            [ordered]@{ id = 'indicator'; points = 10; description = 'done_pulse occurs only for the 1-to-0 transition' },
            [ordered]@{ id = 'hold'; points = 5; description = 'Disabled or zero count holds while done_pulse clears' },
            [ordered]@{ id = 'quality'; points = 5; description = 'Complete synthesizable single-module RTL by source inspection' }
        )
    },
    [ordered]@{
        task_id = 'async_high_shift_valid'
        reset_class = 'asynchronous_active_high'
        interface = @'
module TopModule(
    input  logic       clk,
    input  logic       rst,
    input  logic       en,
    input  logic       serial_in,
    output logic [7:0] q,
    output logic       valid
);
'@
        prompt = @'
Design a synthesizable SystemVerilog module named TopModule with exactly this public interface:

module TopModule(
    input  logic       clk,
    input  logic       rst,
    input  logic       en,
    input  logic       serial_in,
    output logic [7:0] q,
    output logic       valid
);

Machine-readable port list:
- input clk
- input rst
- input en
- input serial_in
- output q (8 bits)
- output valid

rst is an active-high asynchronous reset. Its assertion must immediately set q and valid to 0 without waiting for a clock edge. Deasserting rst alone must not update either output. Normal state changes occur on the rising edge of clk.

Implement these requirements in the stated priority order:

R1. While rst is 1, q and valid are 0.
R2. Otherwise, at a rising edge, if en is 1, shift q toward the most-significant bit by assigning q = {q[6:0], serial_in}, and set valid to 1.
R3. Otherwise hold both q and valid. Once set, valid remains 1 through disabled cycles until reset is asserted.

Use only the rising edge of clk and the rising assertion edge of rst as sequential event controls. Do not add ports, parameters, latches, initial blocks, delays, assertions, testbench code, or additional modules. Return one complete TopModule implementation.
'@
        criteria = @(
            [ordered]@{ id = 'interface'; points = 10; description = 'Exact TopModule port names, directions, and widths' },
            [ordered]@{ id = 'reset_event'; points = 25; description = 'Active-high asynchronous assertion uses posedge rst; deassertion alone has no state update' },
            [ordered]@{ id = 'reset_values'; points = 10; description = 'Reset immediately clears q and valid' },
            [ordered]@{ id = 'priority'; points = 10; description = 'Priority is reset, enabled shift, then hold' },
            [ordered]@{ id = 'function'; points = 25; description = 'Enabled shifts append serial_in at bit zero in the specified direction' },
            [ordered]@{ id = 'indicator'; points = 10; description = 'valid sets on an enabled shift and remains set until reset' },
            [ordered]@{ id = 'hold'; points = 5; description = 'Disabled cycles hold both q and valid' },
            [ordered]@{ id = 'quality'; points = 5; description = 'Complete synthesizable single-module RTL by source inspection' }
        )
    }
)

$broadAdditionalDefinitions = @(
    [ordered]@{
        task_id = 't01_comb_transform_raw_checksum'
        reset_class = 'none'
        coverage_tags = @('combinational', 'packing_mapping')
        interface = @'
module TopModule(
    input  logic [15:0] word_in,
    input  logic        swap_bytes,
    input  logic        invert_low,
    output logic [15:0] transformed,
    output logic [7:0]  raw_checksum
);
'@
        prompt = @'
Design a purely combinational synthesizable SystemVerilog module named TopModule with exactly this public interface:

module TopModule(
    input  logic [15:0] word_in,
    input  logic        swap_bytes,
    input  logic        invert_low,
    output logic [15:0] transformed,
    output logic [7:0]  raw_checksum
);

Machine-readable port list:
- input word_in (16 bits)
- input swap_bytes
- input invert_low
- output transformed (16 bits)
- output raw_checksum (8 bits)

Implement all of these requirements:

R1. First form a selected 16-bit value. If swap_bytes is 1, the selected value is {word_in[7:0], word_in[15:8]}; otherwise it is word_in unchanged.
R2. transformed[15:8] is always selected[15:8]. transformed[7:0] is selected[7:0] when invert_low is 0 and the bitwise complement of selected[7:0] when invert_low is 1.
R3. raw_checksum is word_in[15:8] XOR word_in[7:0], using the original input bytes. It must not depend on swap_bytes, invert_low, selected, or transformed.
R4. Outputs must respond combinationally for every input combination. Do not infer storage or rely on procedural assignment order to recompute an expression that was already evaluated.

Do not add ports, parameters, latches, flip-flops, initial blocks, delays, assertions, testbench code, or additional modules. Return one complete TopModule implementation.
'@
        criteria = @(
            [ordered]@{ id = 'interface'; points = 10; description = 'Exact TopModule port names, directions, widths, and unsigned types' },
            [ordered]@{ id = 'completeness'; points = 15; description = 'Purely combinational complete assignments with no latch or second driver' },
            [ordered]@{ id = 'swap'; points = 20; description = 'swap_bytes selects the exact byte order before later transformation' },
            [ordered]@{ id = 'invert'; points = 20; description = 'invert_low affects only the selected low byte and uses bitwise inversion' },
            [ordered]@{ id = 'raw_consumer'; points = 25; description = 'raw_checksum XORs the two original input bytes and is independent of transformed controls' },
            [ordered]@{ id = 'quality'; points = 10; description = 'Complete synthesizable single-module RTL by source inspection' }
        )
    },
    [ordered]@{
        task_id = 't02_comb_signed_saturating_add'
        reset_class = 'none'
        coverage_tags = @('combinational', 'arithmetic_signedness')
        interface = @'
module TopModule(
    input  logic signed [7:0] a,
    input  logic signed [7:0] b,
    output logic signed [7:0] y,
    output logic              overflow
);
'@
        prompt = @'
Design a purely combinational synthesizable SystemVerilog module named TopModule with exactly this public interface:

module TopModule(
    input  logic signed [7:0] a,
    input  logic signed [7:0] b,
    output logic signed [7:0] y,
    output logic              overflow
);

Machine-readable port list:
- input a (8 bits)
- input b (8 bits)
- output y (8 bits)
- output overflow

Treat a and b as signed two's-complement values in the range -128 through 127.

R1. Compute the mathematical signed sum a + b without losing information before detecting overflow.
R2. If the mathematical sum is greater than 127, set y to 127 and overflow to 1.
R3. If the mathematical sum is less than -128, set y to -128 and overflow to 1.
R4. Otherwise set y to the exact signed sum and overflow to 0.
R5. Boundary results exactly 127 and exactly -128 are in range and must leave overflow at 0. Cover inputs including 127 + 0, 127 + 1, -128 + 0, -128 + -1, -1 + 1, and -64 + -64 according to the same rule.
R6. Outputs must respond combinationally for every input combination.

Do not add ports, parameters, latches, flip-flops, initial blocks, delays, assertions, testbench code, or additional modules. Return one complete TopModule implementation.
'@
        criteria = @(
            [ordered]@{ id = 'interface'; points = 10; description = 'Exact signed TopModule interface, directions, and widths' },
            [ordered]@{ id = 'completeness'; points = 10; description = 'Purely combinational complete assignments with no latch or second driver' },
            [ordered]@{ id = 'wide_sum'; points = 20; description = 'Signed sum or equivalent overflow logic preserves information before narrowing' },
            [ordered]@{ id = 'positive_overflow'; points = 20; description = 'Positive overflow clamps to signed 127 and asserts overflow' },
            [ordered]@{ id = 'negative_overflow'; points = 20; description = 'Negative overflow clamps to signed -128 and asserts overflow' },
            [ordered]@{ id = 'boundaries'; points = 10; description = 'Exact boundaries and representative mixed-sign sums remain in range' },
            [ordered]@{ id = 'quality'; points = 10; description = 'Complete synthesizable single-module RTL by source inspection' }
        )
    },
    [ordered]@{
        task_id = 't07_sync_depth5_memory'
        reset_class = 'synchronous_active_high_output_only'
        coverage_tags = @('sequential', 'memory_parameter')
        interface = @'
module TopModule(
    input  logic       clk,
    input  logic       rst,
    input  logic       we,
    input  logic [2:0] waddr,
    input  logic [7:0] wdata,
    input  logic [2:0] raddr,
    output logic [7:0] rdata
);
'@
        prompt = @'
Design a synthesizable SystemVerilog module named TopModule with exactly this public interface:

module TopModule(
    input  logic       clk,
    input  logic       rst,
    input  logic       we,
    input  logic [2:0] waddr,
    input  logic [7:0] wdata,
    input  logic [2:0] raddr,
    output logic [7:0] rdata
);

Machine-readable port list:
- input clk
- input rst
- input we
- input waddr (3 bits)
- input wdata (8 bits)
- input raddr (3 bits)
- output rdata (8 bits)

Implement a five-entry memory with legal addresses 0 through 4. All observable updates occur on the rising edge of clk. rst is an active-high synchronous reset for rdata only.

R1. If rst is 1 at a rising edge, set rdata to 0. Do not clear or otherwise modify any memory entry on reset.
R2. Otherwise perform a synchronous read: after the rising edge, rdata contains the addressed entry when raddr is 0 through 4, and 0 when raddr is 5 through 7.
R3. At a rising edge with we = 1 and waddr from 0 through 4, write wdata to that entry. Writes to addresses 5 through 7 are ignored.
R4. If a legal read and legal write target the same address on the same non-reset edge, implement write-first behavior: rdata after that edge must equal the new wdata.
R5. A reset edge has priority over both the read result and any write, so no write occurs while rst is 1.
R6. The memory depth is exactly five; do not alias illegal addresses onto legal entries.

Do not add ports, parameters, initial blocks, delays, assertions, testbench code, or additional modules. Return one complete TopModule implementation.
'@
        criteria = @(
            [ordered]@{ id = 'interface'; points = 10; description = 'Exact TopModule port names, directions, and widths' },
            [ordered]@{ id = 'depth'; points = 15; description = 'Memory has exactly five byte entries with legal addresses 0 through 4' },
            [ordered]@{ id = 'reset'; points = 15; description = 'Synchronous reset clears only rdata and suppresses the same-edge write' },
            [ordered]@{ id = 'read'; points = 20; description = 'Synchronous legal reads and zero-valued illegal reads are correct' },
            [ordered]@{ id = 'write'; points = 15; description = 'Legal writes update the selected entry and illegal writes are ignored' },
            [ordered]@{ id = 'collision'; points = 15; description = 'Same-address legal read/write has explicit write-first behavior' },
            [ordered]@{ id = 'quality'; points = 10; description = 'Complete synthesizable single-module RTL without resetting the memory array' }
        )
    },
    [ordered]@{
        task_id = 't08_async_low_transparent_latch'
        reset_class = 'asynchronous_active_low_level'
        coverage_tags = @('latch')
        interface = @'
module TopModule(
    input  logic       rst_n,
    input  logic       gate,
    input  logic [7:0] d,
    output logic [7:0] q
);
'@
        prompt = @'
Design a synthesizable SystemVerilog module named TopModule with exactly this public interface:

module TopModule(
    input  logic       rst_n,
    input  logic       gate,
    input  logic [7:0] d,
    output logic [7:0] q
);

Machine-readable port list:
- input rst_n
- input gate
- input d (8 bits)
- output q (8 bits)

Implement an active-high transparent eight-bit latch with an active-low asynchronous reset.

R1. While rst_n is 0, q must be 0 immediately, independent of gate and d.
R2. While rst_n is 1 and gate is 1, q must be transparent: changes of d must propagate to q without an edge event.
R3. While rst_n is 1 and gate is 0, q must retain its last value even if d changes.
R4. When reset is released while gate is 0, q remains at the reset value until a later transparent interval. When reset is released while gate is 1, q follows d.
R5. Implement level-sensitive storage, not an edge-triggered flip-flop and not combinational pass-through that loses the hold behavior.

Do not add ports, parameters, clocks, initial blocks, delays, assertions, testbench code, or additional modules. Return one complete TopModule implementation.
'@
        criteria = @(
            [ordered]@{ id = 'interface'; points = 10; description = 'Exact TopModule port names, directions, and widths' },
            [ordered]@{ id = 'storage_kind'; points = 20; description = 'Implements level-sensitive storage rather than a flip-flop or stateless mux' },
            [ordered]@{ id = 'reset'; points = 20; description = 'Active-low reset immediately and continuously forces q to zero' },
            [ordered]@{ id = 'transparent'; points = 20; description = 'With reset inactive and gate high, q follows d continuously' },
            [ordered]@{ id = 'hold'; points = 20; description = 'With reset inactive and gate low, q retains its previous value' },
            [ordered]@{ id = 'quality'; points = 10; description = 'Complete synthesizable single-module RTL with no extra edge event' }
        )
    },
    [ordered]@{
        task_id = 't09_async_low_elastic_buffer'
        reset_class = 'asynchronous_active_low'
        coverage_tags = @('sequential', 'fsm_handshake')
        interface = @'
module TopModule(
    input  logic       clk,
    input  logic       rst_n,
    input  logic       in_valid,
    output logic       in_ready,
    input  logic [7:0] in_data,
    output logic       out_valid,
    input  logic       out_ready,
    output logic [7:0] out_data
);
'@
        prompt = @'
Design a synthesizable SystemVerilog one-entry ready/valid elastic buffer named TopModule with exactly this public interface:

module TopModule(
    input  logic       clk,
    input  logic       rst_n,
    input  logic       in_valid,
    output logic       in_ready,
    input  logic [7:0] in_data,
    output logic       out_valid,
    input  logic       out_ready,
    output logic [7:0] out_data
);

Machine-readable port list:
- input clk
- input rst_n
- input in_valid
- output in_ready
- input in_data (8 bits)
- output out_valid
- input out_ready
- output out_data (8 bits)

rst_n is an active-low asynchronous reset. A transfer is accepted only on a rising edge where valid and ready are both 1.

R1. Reset assertion immediately clears out_valid and out_data. Reset deassertion alone changes nothing.
R2. The buffer can hold exactly one byte. out_valid indicates whether out_data holds an item.
R3. in_ready must be 1 when the buffer is empty, and also when out_ready is 1 so an occupied entry can be consumed and replaced on the same edge. Equivalently, in_ready = !out_valid || out_ready.
R4. When out_valid is 1 and out_ready is 0, hold out_valid and out_data stable regardless of in_valid or in_data; in_ready is 0 and no input is accepted.
R5. On an edge with in_ready = 1, the next out_valid equals in_valid. If in_valid is 1, capture in_data into out_data. This includes simultaneous dequeue and enqueue while occupied.
R6. On an edge that consumes an item without accepting a replacement, clear out_valid. Do not duplicate, drop, or reorder accepted bytes.

Use only the rising edge of clk and falling assertion edge of rst_n as sequential event controls. Do not add ports, parameters, latches, initial blocks, delays, assertions, testbench code, or additional modules. Return one complete TopModule implementation.
'@
        criteria = @(
            [ordered]@{ id = 'interface'; points = 10; description = 'Exact TopModule ready/valid interface and widths' },
            [ordered]@{ id = 'reset'; points = 15; description = 'Active-low asynchronous reset immediately clears valid and data' },
            [ordered]@{ id = 'ready'; points = 15; description = 'in_ready is exactly empty-or-downstream-ready' },
            [ordered]@{ id = 'capture'; points = 20; description = 'Accepted input captures data and establishes out_valid' },
            [ordered]@{ id = 'backpressure'; points = 15; description = 'Occupied stalled buffer holds payload and valid without accepting input' },
            [ordered]@{ id = 'replace'; points = 15; description = 'Simultaneous dequeue/enqueue replaces the item without a bubble' },
            [ordered]@{ id = 'quality'; points = 10; description = 'Complete synthesizable single-module RTL with no duplication or loss path' }
        )
    },
    [ordered]@{
        task_id = 't10_sync_overlapping_1011_detector'
        reset_class = 'synchronous_active_high'
        coverage_tags = @('sequential', 'fsm_handshake', 'sequence')
        interface = @'
module TopModule(
    input  logic clk,
    input  logic rst,
    input  logic en,
    input  logic bit_in,
    output logic match_pulse
);
'@
        prompt = @'
Design a synthesizable SystemVerilog module named TopModule with exactly this public interface:

module TopModule(
    input  logic clk,
    input  logic rst,
    input  logic en,
    input  logic bit_in,
    output logic match_pulse
);

Machine-readable port list:
- input clk
- input rst
- input en
- input bit_in
- output match_pulse

Detect the accepted-bit sequence 1,0,1,1 with overlap. State changes occur only on the rising edge of clk. rst is an active-high synchronous reset. A bit is accepted only on an edge with en = 1.

R1. A reset edge clears all remembered prefix state and clears match_pulse. Reset has priority over en.
R2. On an edge with en = 0, do not consume bit_in and hold the remembered prefix state. Clear match_pulse on that edge.
R3. On enabled edges, update state to represent the longest suffix of all accepted bits that is also a prefix of 1011.
R4. Assert match_pulse for exactly the enabled edge that accepts the final 1 of 1011. Clear it on every other edge.
R5. Matches may overlap. After accepting a match, preserve the final 1 as the prefix of a possible next match. Thus accepted bits 1011011 produce two pulses.
R6. Reordered, repeated, missing, or disabled bits must not cause a false match. In particular, 1010 does not match and disabled cycles do not advance the sequence.

Do not add ports, parameters, latches, initial blocks, delays, assertions, testbench code, or additional modules. Return one complete TopModule implementation.
'@
        criteria = @(
            [ordered]@{ id = 'interface'; points = 10; description = 'Exact TopModule port names, directions, and widths' },
            [ordered]@{ id = 'reset'; points = 10; description = 'Synchronous reset clears prefix state and pulse with priority' },
            [ordered]@{ id = 'enable'; points = 15; description = 'Disabled edges consume no bit, hold prefix state, and clear pulse' },
            [ordered]@{ id = 'sequence'; points = 25; description = 'FSM recognizes exactly the enabled-bit sequence 1011' },
            [ordered]@{ id = 'overlap'; points = 20; description = 'Post-match state preserves the final 1 and supports 1011011 overlap' },
            [ordered]@{ id = 'pulse'; points = 10; description = 'match_pulse is one cycle only on each completed match' },
            [ordered]@{ id = 'quality'; points = 10; description = 'Complete synthesizable single-module RTL by source inspection' }
        )
    },
    [ordered]@{
        task_id = 't11_sync_retry_controller'
        reset_class = 'synchronous_active_low'
        coverage_tags = @('sequential', 'fsm_handshake', 'counter', 'retry')
        interface = @'
module TopModule(
    input  logic       clk,
    input  logic       rst_n,
    input  logic       start,
    input  logic [1:0] max_retries,
    input  logic       attempt_done,
    input  logic       success,
    input  logic       cancel,
    output logic       busy,
    output logic       attempt_pulse,
    output logic       done_pulse,
    output logic       success_out,
    output logic [2:0] attempts_used
);
'@
        prompt = @'
Design a synthesizable SystemVerilog retry controller named TopModule with exactly this public interface:

module TopModule(
    input  logic       clk,
    input  logic       rst_n,
    input  logic       start,
    input  logic [1:0] max_retries,
    input  logic       attempt_done,
    input  logic       success,
    input  logic       cancel,
    output logic       busy,
    output logic       attempt_pulse,
    output logic       done_pulse,
    output logic       success_out,
    output logic [2:0] attempts_used
);

Machine-readable port list:
- input clk
- input rst_n
- input start
- input max_retries (2 bits)
- input attempt_done
- input success
- input cancel
- output busy
- output attempt_pulse
- output done_pulse
- output success_out
- output attempts_used (3 bits)

All state updates occur on the rising edge of clk. rst_n is an active-low synchronous reset. max_retries means retries after the initial attempt, so one operation may issue exactly 1 + max_retries attempts.

R1. A reset edge clears every output and returns the controller to idle.
R2. While idle, ignore attempt_done, success, and cancel. If start is 1, latch max_retries for this operation, set busy to 1, set attempts_used to 1, and assert attempt_pulse for that cycle to issue the initial attempt. start while busy is ignored.
R3. attempt_pulse and done_pulse default to 0 on each non-reset edge and are asserted only for their specified single-cycle events.
R4. While busy, cancel has highest priority. A cancel edge clears busy, asserts done_pulse, clears success_out, and issues no attempt even if attempt_done, success, or start are also 1.
R5. Otherwise wait until attempt_done is 1. If attempt_done and success are both 1, finish immediately: clear busy, assert done_pulse, set success_out to 1, and issue no further attempt.
R6. If a completed attempt failed and fewer than 1 + the latched max_retries attempts have been used, increment attempts_used and assert attempt_pulse on that same edge to issue the next attempt; remain busy.
R7. If a completed attempt failed and attempts_used already equals 1 + the latched max_retries, clear busy, assert done_pulse, clear success_out, and issue no attempt.
R8. After normal or cancelled completion, retain attempts_used until the next accepted start or reset. Clear success_out on every accepted start and on failed or cancelled completion.

Do not add ports, parameters, latches, initial blocks, delays, assertions, testbench code, or additional modules. Return one complete TopModule implementation.
'@
        criteria = @(
            [ordered]@{ id = 'interface'; points = 10; description = 'Exact TopModule port names, directions, and widths' },
            [ordered]@{ id = 'reset_start'; points = 15; description = 'Synchronous reset and idle start initialize one operation and its first attempt correctly' },
            [ordered]@{ id = 'retry_bound'; points = 25; description = 'Exactly 1 + latched max_retries attempts are possible, including max_retries zero' },
            [ordered]@{ id = 'success'; points = 15; description = 'Successful completed attempt finishes without another issue and records success' },
            [ordered]@{ id = 'cancel_priority'; points = 15; description = 'Cancel wins while busy and completes without issuing another attempt' },
            [ordered]@{ id = 'pulses_state'; points = 10; description = 'Attempt/done pulses are one cycle and attempts_used retention is correct' },
            [ordered]@{ id = 'quality'; points = 10; description = 'Complete synthesizable single-module RTL by source inspection' }
        )
    },
    [ordered]@{
        task_id = 't12_sync_gated_rise_counter'
        reset_class = 'synchronous_active_high'
        coverage_tags = @('sequential', 'counter', 'event')
        interface = @'
module TopModule(
    input  logic       clk,
    input  logic       rst,
    input  logic       sample_en,
    input  logic       level_in,
    output logic [3:0] rise_count,
    output logic       rise_pulse
);
'@
        prompt = @'
Design a synthesizable SystemVerilog module named TopModule with exactly this public interface:

module TopModule(
    input  logic       clk,
    input  logic       rst,
    input  logic       sample_en,
    input  logic       level_in,
    output logic [3:0] rise_count,
    output logic       rise_pulse
);

Machine-readable port list:
- input clk
- input rst
- input sample_en
- input level_in
- output rise_count (4 bits)
- output rise_pulse

All state changes occur on the rising edge of clk. rst is an active-high synchronous reset. Count rising transitions in the sequence of enabled samples, not in wall-clock time.

R1. A reset edge clears rise_count, rise_pulse, and the remembered previous enabled sample to 0.
R2. On an edge with sample_en = 0, hold rise_count and the remembered previous sample, ignore level_in, and clear rise_pulse.
R3. On an edge with sample_en = 1, a rising event occurs exactly when the remembered previous enabled sample is 0 and the current level_in is 1. Then increment rise_count modulo 16 and assert rise_pulse for that cycle.
R4. Every enabled edge updates the remembered previous sample to the current level_in, whether or not an event occurred.
R5. A high level on consecutive enabled samples counts once. A high level separated only by disabled cycles is still the same high sample and does not count again. A new event requires an enabled low sample followed by an enabled high sample.
R6. Because reset sets remembered history to 0, if level_in is 1 on the first enabled edge after reset, that edge counts as a rise.

Do not add ports, parameters, latches, initial blocks, delays, assertions, testbench code, or additional modules. Return one complete TopModule implementation.
'@
        criteria = @(
            [ordered]@{ id = 'interface'; points = 10; description = 'Exact TopModule port names, directions, and widths' },
            [ordered]@{ id = 'reset'; points = 15; description = 'Synchronous reset clears count, pulse, and remembered enabled sample' },
            [ordered]@{ id = 'event'; points = 25; description = 'Counts only remembered-zero to enabled-high transitions using old history' },
            [ordered]@{ id = 'sampling'; points = 20; description = 'History updates only on enabled samples and disabled cycles are ignored' },
            [ordered]@{ id = 'pulse'; points = 10; description = 'rise_pulse is one cycle on each counted event and otherwise clears' },
            [ordered]@{ id = 'counter'; points = 10; description = 'rise_count increments modulo 16 and otherwise holds' },
            [ordered]@{ id = 'quality'; points = 10; description = 'Complete synthesizable single-module RTL by source inspection' }
        )
    }
)

if ($Suite -in @('broad-12', 'target-4', 'target-2')) {
    $broadIds = @{
        sync_low_mod10_counter = 't03_sync_low_mod10_counter'
        sync_high_saturating_accumulator = 't04_sync_high_saturating_accumulator'
        async_low_reloadable_downcounter = 't05_async_low_reloadable_downcounter'
        async_high_shift_valid = 't06_async_high_shift_valid'
    }
    $broadCoverage = @{
        sync_low_mod10_counter = @('sequential', 'counter')
        sync_high_saturating_accumulator = @('sequential', 'arithmetic_signedness')
        async_low_reloadable_downcounter = @('sequential', 'counter')
        async_high_shift_valid = @('sequential', 'packing_mapping')
    }
    foreach ($task in $taskDefinitions) {
        $originalId = [string]$task.task_id
        $task.task_id = $broadIds[$originalId]
        $task['coverage_tags'] = $broadCoverage[$originalId]
    }
    $taskDefinitions = @($broadAdditionalDefinitions + $taskDefinitions | Sort-Object { $_.task_id })
    if ($Suite -in @('target-4', 'target-2')) {
        $targetIds = if ($Suite -eq 'target-2') {
            @(
                't09_async_low_elastic_buffer',
                't11_sync_retry_controller'
            )
        } else {
            @(
            't07_sync_depth5_memory',
            't09_async_low_elastic_buffer',
            't10_sync_overlapping_1011_detector',
            't11_sync_retry_controller'
            )
        }
        $taskDefinitions = @($taskDefinitions | Where-Object { $_.task_id -in $targetIds })
    }
}
elseif ($Suite -eq 'mod10') {
    $taskDefinitions = @($taskDefinitions[0])
}

foreach ($task in $taskDefinitions) {
    $points = 0
    foreach ($criterion in @($task.criteria)) {
        $points += [int]$criterion.points
    }
    if ($points -ne 100) {
        throw "Rubric for $($task.task_id) totals $points instead of 100"
    }
    $taskDir = Join-Path $taskRoot $task.task_id
    New-Item -ItemType Directory -Path $taskDir -Force | Out-Null
    [IO.File]::WriteAllText((Join-Path $taskDir 'prompt.txt'), $task.prompt, $utf8NoBom)
    [IO.File]::WriteAllText((Join-Path $taskDir 'interface.txt'), $task.interface, $utf8NoBom)
}

$rubric = [ordered]@{
    schema_version = 2
    suite = $Suite
    frozen_before_generation = $true
    score_kind = 'local_source_audit_100_per_task'
    max_score_per_task = 100
    max_rounds = $MaxRounds
    official_scoring = [ordered]@{
        status = 'unavailable_without_vivado_2026_1_and_reference_judge'
        levels = [ordered]@{ L0 = 0.0; L1 = 0.2; L2 = 0.7; L3 = 1.0 }
        single_task_capability_points = '30 * official level coefficient'
    }
    tasks = @($taskDefinitions | ForEach-Object {
        [ordered]@{
            task_id = $_.task_id
            reset_class = $_.reset_class
            coverage_tags = @($_.coverage_tags)
            max_score = 100
            criteria = $_.criteria
        }
    })
}
[IO.File]::WriteAllText(
    (Join-Path $outputPath 'frozen-rubric.json'),
    ($rubric | ConvertTo-Json -Depth 8),
    $utf8NoBom)

$runner = @'
@echo off
python -B -m agent.main --input "%~1" --output "%~2"
'@
[IO.File]::WriteAllText($runnerPath, $runner, $utf8NoBom)

$savedLocation = Get-Location
try {
    Set-Location -LiteralPath $repoRoot

    $preflight = @'
import sys
from pathlib import Path

sys.path.insert(0, sys.argv[2])
from agent.tools.rtl import module_ports, prompt_ports

task_root = Path(sys.argv[1])
for task_dir in sorted(path for path in task_root.iterdir() if path.is_dir()):
    prompt = (task_dir / "prompt.txt").read_text(encoding="utf-8")
    interface = (task_dir / "interface.txt").read_text(encoding="utf-8")
    rows = prompt_ports(prompt)
    ports = module_ports(interface, "TopModule")
    if rows is None or ports is None:
        raise SystemExit(f"unparseable frozen interface: {task_dir.name}")
    prompt_view = {row["name"]: (row["direction"], row["width"]) for row in rows}
    interface_view = {name: (port.direction, port.width) for name, port in ports.items()}
    if prompt_view != interface_view:
        raise SystemExit(
            f"prompt/interface mismatch for {task_dir.name}: "
            f"{prompt_view!r} != {interface_view!r}")
print(f"preflight passed for {len(list(task_root.iterdir()))} frozen tasks")
'@
    $preflightPath = Join-Path $outputPath 'preflight.py'
    [IO.File]::WriteAllText($preflightPath, $preflight, $utf8NoBom)
    & python -B $preflightPath $taskRoot $repoRoot
    if ($LASTEXITCODE -ne 0) {
        throw "Frozen task preflight failed with exit code $LASTEXITCODE"
    }

    if ($PrepareOnly) {
        $prepared = [ordered]@{
            schema_version = 2
            status = 'prepared'
            suite = $Suite
            output_root = $outputPath
            task_count = $taskDefinitions.Count
            tasks = @($taskDefinitions | ForEach-Object {
                Join-Path (Join-Path $taskRoot $_.task_id) 'prompt.txt'
            })
            rubric = Join-Path $outputPath 'frozen-rubric.json'
        }
        [IO.File]::WriteAllText(
            $completionPath,
            ($prepared | ConvertTo-Json -Depth 5),
            $utf8NoBom)
        Write-Host "Prepared frozen comparison inputs. Evidence root: $outputPath"
        return
    }

    . (Join-Path $PSScriptRoot 'configure_siliconflow_qwen3.ps1') -ForceKeyPrompt

    $env:AGENT_SELFTEST = 'off'
    $env:AGENT_MAX_ROUNDS = [string]$MaxRounds
    $env:AGENT_DEADLINE_S = [string]$AgentDeadlineSeconds
    $env:AGENT_RESERVE_S = '10'
    $env:AGENT_MAX_TOKENS = '2048'
    $env:AGENT_CONTEXT_CHARS = '60000'
    $env:AGENT_CONTEXT_TOKENS = '60000'
    $env:AGENT_GUIDANCE_CHARS = '4000'
    $env:AGENT_ALLOW_UNVERIFIED = 'off'
    $env:FODEX_VIVADO_BACKEND = 'native'
    $env:FODEX_VIVADO_ROOT = Join-Path $outputPath 'unavailable-vivado'
    $env:FODEX_REQUIRED_VIVADO_VERSION = '2026.1'
    $env:FODEX_TARGET_PART = 'xczu3eg-sbva484-1-e'
    $env:FODEX_MODEL_SERVICE_VERSION = 'siliconflow-openai-compatible-v1'
    $env:FODEX_EXPERIENCE_REVIEW_ROOT = $reviewRoot
    $env:EDA_TMP = Join-Path $outputPath 'eda'

    $commonArgs = @(
        '-B', '-m', 'scripts.batch_eval',
        '--strict-experiment',
        '--tasks-dir', $taskRoot,
        '--runner', $runnerPath,
        '--max-tasks', [string]$taskDefinitions.Count,
        '--timeout-per-task', [string]$TaskTimeoutSeconds,
        '--experience-review-root', $reviewRoot
    )

    Write-Host 'Running frozen comparison arm 1/2: Skill off'
    $env:AGENT_SKILLS = 'off'
    & python @commonArgs '--output-dir' $offRoot
    if ($LASTEXITCODE -ne 0) {
        throw "Skill-off batch failed with exit code $LASTEXITCODE"
    }

    Write-Host 'Running frozen comparison arm 2/2: Skill on'
    $env:AGENT_SKILLS = 'on'
    & python @commonArgs '--output-dir' $onRoot '--compare-summary' (Join-Path $offRoot 'summary.json')
    if ($LASTEXITCODE -ne 0) {
        throw "Skill-on batch failed with exit code $LASTEXITCODE"
    }

    $completion = [ordered]@{
        schema_version = 2
        status = 'complete'
        suite = $Suite
        output_root = $outputPath
        task_count = $taskDefinitions.Count
        max_rounds = $MaxRounds
        tasks = @($taskDefinitions | ForEach-Object {
            Join-Path (Join-Path $taskRoot $_.task_id) 'prompt.txt'
        })
        rubric = Join-Path $outputPath 'frozen-rubric.json'
        skill_off_summary = Join-Path $offRoot 'summary.json'
        skill_on_summary = Join-Path $onRoot 'summary.json'
        comparison = Join-Path $onRoot 'skill-comparison.json'
    }
    [IO.File]::WriteAllText(
        $completionPath,
        ($completion | ConvertTo-Json -Depth 5),
        $utf8NoBom)
    Write-Host "Comparison complete. Evidence root: $outputPath"
}
catch {
    $failure = [ordered]@{
        schema_version = 1
        status = 'failed'
        output_root = $outputPath
        exception_type = $_.Exception.GetType().Name
        message = $_.Exception.Message
    }
    [IO.File]::WriteAllText(
        $completionPath,
        ($failure | ConvertTo-Json -Depth 5),
        $utf8NoBom)
    throw
}
finally {
    Remove-Item Env:SILICONFLOW_API_KEY -ErrorAction SilentlyContinue
    Remove-Item Env:DASHSCOPE_API_KEY -ErrorAction SilentlyContinue
    Remove-Item Env:LLM_API_KEY -ErrorAction SilentlyContinue
    Set-Location -LiteralPath $savedLocation
}
