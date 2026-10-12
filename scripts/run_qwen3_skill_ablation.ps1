[CmdletBinding()]
param(
    [string]$OutputRoot = (Join-Path ([IO.Path]::GetTempPath()) (
        'Fodex-Skill-Ablation-' + [Guid]::NewGuid().ToString('N'))),
    [ValidateSet('reset-suite', 'mod10')]
    [string]$Suite = 'reset-suite',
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

if ($Suite -eq 'mod10') {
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
    official_scoring = [ordered]@{
        status = 'unavailable_without_vivado_2026_1_and_reference_judge'
        levels = [ordered]@{ L0 = 0.0; L1 = 0.2; L2 = 0.7; L3 = 1.0 }
        single_task_capability_points = '30 * official level coefficient'
    }
    tasks = @($taskDefinitions | ForEach-Object {
        [ordered]@{
            task_id = $_.task_id
            reset_class = $_.reset_class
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
    $env:AGENT_MAX_ROUNDS = '1'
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
