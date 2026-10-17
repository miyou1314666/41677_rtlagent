<#
.SYNOPSIS
Runs a frozen competition-agent Skill off/on comparison without editing the script.

.DESCRIPTION
Uses the built-in 30-task suite or copies a previously prepared/external input pack whose
root contains exactly 30 tasks plus frozen-scoring.json. Both arms run through scripts.batch_eval
under one strict contract. A complete Vivado installation is required for an actual
comparison: the script runs a production-verifier probe before model calls and rejects
either arm unless every selected task archives real Vivado stage evidence. Credentials
stay in the process environment and every environment variable changed by this command
is restored before it exits.

.EXAMPLE
./scripts/run_qwen3_skill_ablation.ps1 `
  -VivadoRoot D:/AMD/Vivado/2026.1

.EXAMPLE
./scripts/run_qwen3_skill_ablation.ps1 -PrepareOnly `
  -OutputRoot C:/temp/fodex-ablation-inputs
./scripts/run_qwen3_skill_ablation.ps1 `
  -InputRoot C:/temp/fodex-ablation-inputs `
  -OutputRoot C:/temp/fodex-ablation-run

.EXAMPLE
./scripts/run_qwen3_skill_ablation.ps1 -CollectOnly `
  -OutputRoot C:/temp/fodex-ablation-run `
  -SkillOffJudgeResults C:/temp/off-judge.json `
  -SkillOnJudgeResults C:/temp/on-judge.json

.EXAMPLE
./scripts/run_qwen3_skill_ablation.ps1 -RecoverVivadoOnly `
  -OutputRoot C:/temp/fodex-ablation-run `
  -VivadoRoot D:/AMD/Vivado/2026.1
#>
[CmdletBinding()]
param(
    [string]$OutputRoot = (Join-Path ([IO.Path]::GetTempPath()) (
        'Fodex-Skill-Ablation-' + [Guid]::NewGuid().ToString('N'))),
    [ValidateSet('official-30', 'broad-12', 'target-4', 'target-2', 't10', 'reset-suite', 'mod10')]
    [string]$Suite = 'official-30',
    [string[]]$TaskId,
    [string]$InputRoot,
    [switch]$ListTasks,
    [ValidateRange(1, 4)]
    [int]$MaxRounds = 3,
    [ValidateRange(30, 3600)]
    [int]$AgentDeadlineSeconds = 180,
    [ValidateRange(0, 3599)]
    [int]$AgentReserveSeconds = 10,
    [ValidateRange(0, 3599)]
    [int]$VerificationReserveSeconds = 0,
    [ValidateRange(60, 7200)]
    [int]$TaskTimeoutSeconds = 240,
    [ValidateRange(1, 32768)]
    [int]$MaxOutputTokens = 2048,
    [ValidateRange(1000, 200000)]
    [int]$ContextChars = 60000,
    [ValidateRange(1000, 1000000)]
    [int]$ContextTokens = 60000,
    [ValidateRange(1, 200000)]
    [int]$GuidanceChars = 4000,
    [ValidateSet('off', 'generate', 'auto', 'config')]
    [string]$SelfTest = 'off',
    [ValidateSet('off', 'on')]
    [string]$AllowUnverified = 'off',
    [ValidateNotNullOrEmpty()]
    [string]$BaseUrl = 'https://api.siliconflow.cn/v1',
    [ValidateNotNullOrEmpty()]
    [string]$ModelName = 'Qwen/Qwen3-14B',
    [ValidateNotNullOrEmpty()]
    [string]$ModelServiceVersion = 'siliconflow-openai-compatible-v1',
    [switch]$EnableThinking,
    [switch]$ForceKeyPrompt,
    [switch]$UseCurrentModelEnvironment,
    [ValidateSet('native', 'windows')]
    [string]$VivadoBackend = 'native',
    [string]$VivadoRoot,
    [ValidateNotNullOrEmpty()]
    [string]$RequiredVivadoVersion = '2026.1',
    [ValidateNotNullOrEmpty()]
    [string]$TargetPart = 'xczu3eg-sbva484-1-e',
    [switch]$PrepareOnly,
    [switch]$CollectOnly,
    [switch]$RecoverVivadoOnly,
    [string]$SkillOffJudgeResults,
    [string]$SkillOnJudgeResults
)

$ErrorActionPreference = 'Stop'
$utf8NoBom = [Text.UTF8Encoding]::new($false)
$repoRoot = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..'))
$outputPath = [IO.Path]::GetFullPath($OutputRoot)

function Get-RelativePathInside {
    param(
        [Parameter(Mandatory = $true)][string]$BasePath,
        [Parameter(Mandatory = $true)][string]$ChildPath
    )

    $base = [IO.Path]::GetFullPath($BasePath).TrimEnd('\', '/') + [IO.Path]::DirectorySeparatorChar
    $child = [IO.Path]::GetFullPath($ChildPath)
    if (-not $child.StartsWith($base, [StringComparison]::OrdinalIgnoreCase)) {
        throw "Path is outside the frozen input root: $child"
    }
    return $child.Substring($base.Length).Replace('\', '/')
}

function Get-TextSha256 {
    param([Parameter(Mandatory = $true)][string]$Text)

    $sha = [Security.Cryptography.SHA256]::Create()
    try {
        $bytes = [Text.Encoding]::UTF8.GetBytes($Text)
        return ([BitConverter]::ToString($sha.ComputeHash($bytes))).Replace('-', '').ToLowerInvariant()
    }
    finally {
        $sha.Dispose()
    }
}

function Get-FrozenInputRecord {
    param(
        [Parameter(Mandatory = $true)][string]$ExperimentRoot,
        [Parameter(Mandatory = $true)][string]$SuiteName,
        [Parameter(Mandatory = $true)][string[]]$SelectedTaskIds
    )

    $files = @(
        Get-ChildItem -LiteralPath (Join-Path $ExperimentRoot 'tasks') -File -Recurse |
            Sort-Object FullName
        Get-Item -LiteralPath (Join-Path $ExperimentRoot 'frozen-scoring.json')
    )
    $inventory = @($files | ForEach-Object {
        [ordered]@{
            path = Get-RelativePathInside -BasePath $ExperimentRoot -ChildPath $_.FullName
            sha256 = (Get-FileHash -LiteralPath $_.FullName -Algorithm SHA256).Hash.ToLowerInvariant()
            bytes = $_.Length
        }
    } | Sort-Object path)
    $identityLines = @($inventory | ForEach-Object { "$($_.path)`t$($_.sha256)`t$($_.bytes)" })
    return [ordered]@{
        schema_version = 1
        suite = $SuiteName
        task_ids = @($SelectedTaskIds)
        file_count = $inventory.Count
        files = $inventory
        content_sha256 = Get-TextSha256 -Text ($identityLines -join "`n")
    }
}

function Assert-FrozenInputsUnchanged {
    param(
        [Parameter(Mandatory = $true)][string]$ExperimentRoot,
        [Parameter(Mandatory = $true)][string]$ManifestPath
    )

    $expected = Get-Content -LiteralPath $ManifestPath -Raw | ConvertFrom-Json
    $current = Get-FrozenInputRecord -ExperimentRoot $ExperimentRoot `
        -SuiteName ([string]$expected.suite) -SelectedTaskIds @($expected.task_ids)
    if ($current.content_sha256 -ne [string]$expected.content_sha256) {
        throw 'Frozen tasks, scoring contract, or auxiliary oracle files changed after preparation'
    }
}

function Assert-OfficialScoringContract {
    param(
        [Parameter(Mandatory = $true)]$Scoring,
        [Parameter(Mandatory = $true)][string]$Context
    )

    if ([int]$Scoring.schema_version -ne 1 -or
            [string]$Scoring.score_kind -ne 'official_level_coefficient') {
        throw "$Context must use frozen-scoring schema_version=1 and official_level_coefficient"
    }
    $expected = [ordered]@{ L0 = 0.0; L1 = 0.2; L2 = 0.7; L3 = 1.0 }
    foreach ($level in $expected.Keys) {
        $actual = $Scoring.level_coefficients.$level
        if ($null -eq $actual -or
                [Math]::Abs([double]$actual - [double]$expected[$level]) -gt 0.000001) {
            throw "$Context has an invalid coefficient for $level"
        }
    }
    if ([double]$Scoring.capability_weight -ne 30.0 -or
            [string]$Scoring.counted_sample -ne 'pass@1') {
        throw "$Context must use capability weight 30 and pass@1"
    }
    $excluded = @($Scoring.environment_exclusions | ForEach-Object { [string]$_ } | Sort-Object)
    $requiredExcluded = @('FIXTURE_ERROR', 'LICENSE_ERROR', 'PART_NOT_LICENSED')
    if (($excluded -join ',') -ne ($requiredExcluded -join ',')) {
        throw "$Context has invalid environment exclusions"
    }
}

function Resolve-VivadoRoot {
    param(
        [Parameter(Mandatory = $true)][ValidateSet('native', 'windows')][string]$Backend,
        [string]$RequestedRoot
    )

    $configured = $RequestedRoot
    if ([string]::IsNullOrWhiteSpace($configured)) {
        $configured = if ($Backend -eq 'windows') {
            [Environment]::GetEnvironmentVariable('FODEX_WINDOWS_VIVADO_ROOT', 'Process')
        }
        else {
            $nativeRoot = [Environment]::GetEnvironmentVariable('FODEX_VIVADO_ROOT', 'Process')
            if ([string]::IsNullOrWhiteSpace($nativeRoot)) {
                [Environment]::GetEnvironmentVariable('XILINX_VIVADO', 'Process')
            }
            else {
                $nativeRoot
            }
        }
    }
    if ([string]::IsNullOrWhiteSpace($configured)) {
        $name = if ($Backend -eq 'windows') {
            'FODEX_WINDOWS_VIVADO_ROOT'
        }
        else {
            'FODEX_VIVADO_ROOT'
        }
        throw "A real Vivado installation is required. Pass -VivadoRoot or set $name."
    }
    $resolved = [IO.Path]::GetFullPath($configured)
    if (-not (Test-Path -LiteralPath $resolved -PathType Container)) {
        throw "VivadoRoot directory not found: $resolved"
    }
    return $resolved
}

function Invoke-VivadoToolchainProbe {
    param(
        [Parameter(Mandatory = $true)][string]$ExperimentRoot,
        [Parameter(Mandatory = $true)][string]$RepositoryRoot,
        [Parameter(Mandatory = $true)][string]$ExpectedVersion,
        [Parameter(Mandatory = $true)][int]$TimeoutSeconds
    )

    $probeSourcePath = Join-Path $ExperimentRoot 'vivado-toolchain-probe.sv'
    $probeScriptPath = Join-Path $ExperimentRoot 'vivado-toolchain-probe.py'
    $probeResultPath = Join-Path $ExperimentRoot 'vivado-toolchain-probe.json'
    $probeSource = @'
module FodexAblationVivadoProbe(
    input  logic probe_in,
    output logic probe_out
);
    assign probe_out = probe_in;
endmodule
'@
    $probeScript = @'
from dataclasses import asdict
import json
import os
from pathlib import Path
import sys

repository, source, destination, timeout = sys.argv[1:]
sys.path.insert(0, repository)

from agent import bootstrap

verifier = bootstrap.verification_backend(freeze=True)[1]
outcome = verifier(
    Path(source),
    top="FodexAblationVivadoProbe",
    timeout=float(timeout),
    part=os.environ["FODEX_TARGET_PART"],
    required_version=os.environ["FODEX_REQUIRED_VIVADO_VERSION"],
)
Path(destination).write_text(
    json.dumps(asdict(outcome), ensure_ascii=False, indent=2),
    encoding="utf-8",
)
raise SystemExit(0 if outcome.status == "passed" else 2)
'@
    [IO.File]::WriteAllText($probeSourcePath, $probeSource, $utf8NoBom)
    [IO.File]::WriteAllText($probeScriptPath, $probeScript, $utf8NoBom)
    & python -B $probeScriptPath $RepositoryRoot $probeSourcePath $probeResultPath `
        ([string]$TimeoutSeconds)
    $probeExitCode = $LASTEXITCODE
    if (-not (Test-Path -LiteralPath $probeResultPath -PathType Leaf)) {
        throw "Vivado toolchain probe produced no result (exit code $probeExitCode)"
    }
    $probe = Get-Content -LiteralPath $probeResultPath -Raw | ConvertFrom-Json
    $report = $probe.evidence.report
    $stageNames = @($report.stages | ForEach-Object { [string]$_.name })
    if ($probeExitCode -ne 0 -or [string]$probe.status -ne 'passed' -or
            [string]$report.vivado_version -ne $ExpectedVersion -or
            'preflight' -notin $stageNames -or 'compile' -notin $stageNames -or
            'elaborate' -notin $stageNames -or 'synthesize' -notin $stageNames) {
        $summary = if ([string]::IsNullOrWhiteSpace([string]$probe.summary)) {
            'required stage or version evidence is missing'
        }
        else {
            [string]$probe.summary
        }
        throw "Vivado toolchain probe failed: $summary. Evidence: $probeResultPath"
    }
    return $probeResultPath
}

function Assert-ArmVivadoEvidence {
    param(
        [Parameter(Mandatory = $true)][string]$ArmName,
        [Parameter(Mandatory = $true)][string]$ArmRoot,
        [Parameter(Mandatory = $true)][string[]]$ExpectedTaskIds,
        [Parameter(Mandatory = $true)][string]$ExpectedVersion,
        [Parameter(Mandatory = $true)][string]$ExperimentRoot
    )

    $taskEvidence = @()
    foreach ($taskId in $ExpectedTaskIds) {
        $taskOut = Join-Path (Join-Path $ArmRoot $taskId) 'out'
        $resultFiles = if (Test-Path -LiteralPath $taskOut -PathType Container) {
            @(Get-ChildItem -LiteralPath $taskOut -Recurse -File -Filter 'vivado-result.json')
        }
        else {
            @()
        }
        $validReports = @()
        foreach ($resultFile in $resultFiles) {
            try {
                $report = Get-Content -LiteralPath $resultFile.FullName -Raw | ConvertFrom-Json
            }
            catch {
                continue
            }
            if ([string]$report.vivado_version -ne $ExpectedVersion) {
                continue
            }
            $stages = @($report.stages | Where-Object { $null -ne $_ })
            $preflight = $stages | Where-Object { [string]$_.name -eq 'preflight' } |
                Select-Object -First 1
            $compile = $stages | Where-Object { [string]$_.name -eq 'compile' } |
                Select-Object -First 1
            if ($null -eq $preflight -or $null -eq $compile -or
                    -not [bool]$preflight.success -or [int]$preflight.returncode -ne 0) {
                continue
            }
            $preflightCommand = @($preflight.command) -join ' '
            $compileCommand = @($compile.command) -join ' '
            if ($preflightCommand -notmatch '(?i)vivado(?:\.bat)?' -or
                    $compileCommand -notmatch '(?i)xvlog(?:\.bat)?') {
                continue
            }

            $verificationDir = $resultFile.Directory
            $attemptDir = $verificationDir.Parent
            $runRoot = $attemptDir.Parent.Parent
            $filesPath = Join-Path $verificationDir.FullName 'files.json'
            if (-not (Test-Path -LiteralPath $filesPath -PathType Leaf)) {
                continue
            }
            try {
                $parsedFiles = Get-Content -LiteralPath $filesPath -Raw | ConvertFrom-Json
                $files = @()
                foreach ($file in $parsedFiles) {
                    $files += $file
                }
            }
            catch {
                continue
            }
            $logsValid = $true
            foreach ($stage in $stages) {
                $stageName = [string]$stage.name
                if ([string]::IsNullOrWhiteSpace($stageName) -or
                        -not ($stage.PSObject.Properties.Name -contains 'returncode') -or
                        [string]::IsNullOrWhiteSpace((@($stage.command) -join ' '))) {
                    $logsValid = $false
                    break
                }
                $archiveLog = Join-Path $verificationDir.FullName "logs\$stageName.console.log"
                $relativeLog = Get-RelativePathInside -BasePath $runRoot.FullName `
                    -ChildPath $archiveLog
                $fileRecord = $files | Where-Object { [string]$_.path -eq $relativeLog } |
                    Select-Object -First 1
                if ($null -eq $fileRecord -or
                        -not (Test-Path -LiteralPath $archiveLog -PathType Leaf) -or
                        (Get-FileHash -LiteralPath $archiveLog -Algorithm SHA256).Hash.ToLowerInvariant() `
                            -ne [string]$fileRecord.sha256) {
                    $logsValid = $false
                    break
                }
            }
            if (-not $logsValid) {
                continue
            }
            $validReports += [ordered]@{
                result = Get-RelativePathInside -BasePath $ExperimentRoot `
                    -ChildPath $resultFile.FullName
                sha256 = (Get-FileHash -LiteralPath $resultFile.FullName -Algorithm SHA256).Hash.ToLowerInvariant()
                vivado_version = [string]$report.vivado_version
                stages = @($stages | ForEach-Object {
                    [ordered]@{
                        name = [string]$_.name
                        returncode = [int]$_.returncode
                        success = [bool]$_.success
                        command = @($_.command) -join ' '
                    }
                })
            }
        }
        if ($validReports.Count -eq 0) {
            throw "Arm '$ArmName' task '$taskId' has no archived real Vivado execution. " +
                "A valid result must include a successful $ExpectedVersion preflight, an xvlog stage, " +
                'return codes, commands, and hash-bound archived logs.'
        }
        $taskEvidence += [ordered]@{
            task_id = $taskId
            executions = $validReports
        }
    }

    $manifestPath = Join-Path $ArmRoot 'vivado-toolchain-evidence.json'
    $manifest = [ordered]@{
        schema_version = 1
        arm = $ArmName
        required_vivado_version = $ExpectedVersion
        all_tasks_executed_vivado = $true
        tasks = $taskEvidence
    }
    [IO.File]::WriteAllText(
        $manifestPath,
        ($manifest | ConvertTo-Json -Depth 10),
        $utf8NoBom)
    return $manifestPath
}

$taskRoot = Join-Path $outputPath 'tasks'
$reviewRoot = Join-Path $outputPath 'experience-review'
$runnerPath = Join-Path $outputPath 'run-agent.cmd'
$offRoot = Join-Path $outputPath 'skill-off'
$onRoot = Join-Path $outputPath 'skill-on'
$completionPath = Join-Path $outputPath 'completion.json'
$frozenInputsPath = Join-Path $outputPath 'frozen-inputs.json'

$selectedModes = @($PrepareOnly, $CollectOnly, $RecoverVivadoOnly) |
    Where-Object { [bool]$_ }
if ($selectedModes.Count -gt 1) {
    throw 'PrepareOnly, CollectOnly, and RecoverVivadoOnly are mutually exclusive'
}
if ($AgentReserveSeconds -ge $AgentDeadlineSeconds) {
    throw 'AgentReserveSeconds must be smaller than AgentDeadlineSeconds'
}
if ($VerificationReserveSeconds -ge ($AgentDeadlineSeconds - $AgentReserveSeconds)) {
    throw 'VerificationReserveSeconds must fit inside the working deadline'
}
if ($GuidanceChars -gt $ContextChars) {
    throw 'GuidanceChars must not exceed ContextChars'
}

if ($RecoverVivadoOnly) {
    if (-not (Test-Path -LiteralPath $outputPath -PathType Container)) {
        throw "Experiment directory not found: $outputPath"
    }
    foreach ($requiredPath in @(
            $offRoot, $onRoot, $reviewRoot, $frozenInputsPath,
            (Join-Path $outputPath 'frozen-scoring.json'))) {
        if (-not (Test-Path -LiteralPath $requiredPath)) {
            throw "RecoverVivadoOnly requires existing comparison evidence: $requiredPath"
        }
    }
    Assert-FrozenInputsUnchanged -ExperimentRoot $outputPath -ManifestPath $frozenInputsPath
    $frozenScoring = Get-Content -LiteralPath (Join-Path $outputPath 'frozen-scoring.json') `
        -Raw | ConvertFrom-Json
    Assert-OfficialScoringContract -Scoring $frozenScoring -Context 'Frozen scoring contract'
    $recoveryTaskIds = @($frozenScoring.tasks | ForEach-Object { [string]$_.task_id })
    if ($recoveryTaskIds.Count -ne 30) {
        throw "RecoverVivadoOnly requires exactly 30 frozen tasks; found $($recoveryTaskIds.Count)"
    }
    $effectiveVivadoRoot = Resolve-VivadoRoot -Backend $VivadoBackend `
        -RequestedRoot $VivadoRoot
    $recoveryScratch = Join-Path $outputPath 'eda\vivado-recovery'
    New-Item -ItemType Directory -Path $recoveryScratch -Force | Out-Null
    $savedRecoveryLocation = Get-Location
    try {
        Set-Location -LiteralPath $repoRoot
        $recoveryResults = @{}
        foreach ($arm in @(
                [ordered]@{ name = 'skill-off'; root = $offRoot },
                [ordered]@{ name = 'skill-on'; root = $onRoot })) {
            $recoveryResult = Join-Path $outputPath ("vivado-recovery-{0}.json" -f $arm.name)
            $recoveryArgs = @(
                '-B', '-m', 'scripts.ablation_vivado_recovery',
                '--arm-root', $arm.root,
                '--expected-version', $RequiredVivadoVersion,
                '--part', $TargetPart,
                '--timeout', [string]($AgentDeadlineSeconds - $AgentReserveSeconds),
                '--backend', $VivadoBackend,
                '--vivado-root', $effectiveVivadoRoot,
                '--scratch', $recoveryScratch,
                '--result', $recoveryResult
            )
            foreach ($taskId in $recoveryTaskIds) {
                $recoveryArgs += @('--task-id', $taskId)
            }
            & python @recoveryArgs
            if ($LASTEXITCODE -ne 0) {
                throw "Vivado recovery failed for $($arm.name) with exit code $LASTEXITCODE"
            }
            $recoveryResults[$arm.name] = $recoveryResult
        }
        Assert-FrozenInputsUnchanged -ExperimentRoot $outputPath `
            -ManifestPath $frozenInputsPath
        $offVivadoEvidence = Assert-ArmVivadoEvidence -ArmName 'skill-off' `
            -ArmRoot $offRoot -ExpectedTaskIds $recoveryTaskIds `
            -ExpectedVersion $RequiredVivadoVersion -ExperimentRoot $outputPath
        $onVivadoEvidence = Assert-ArmVivadoEvidence -ArmName 'skill-on' `
            -ArmRoot $onRoot -ExpectedTaskIds $recoveryTaskIds `
            -ExpectedVersion $RequiredVivadoVersion -ExperimentRoot $outputPath
        $completion = [ordered]@{
            schema_version = 5
            status = 'judging_pending'
            suite = [string]$frozenScoring.suite
            output_root = $outputPath
            task_count = $recoveryTaskIds.Count
            task_ids = $recoveryTaskIds
            scoring = Join-Path $outputPath 'frozen-scoring.json'
            frozen_inputs = $frozenInputsPath
            skill_off_vivado_evidence = $offVivadoEvidence
            skill_on_vivado_evidence = $onVivadoEvidence
            skill_off_summary = Join-Path $offRoot 'summary.json'
            skill_on_summary = Join-Path $onRoot 'summary.json'
            comparison = Join-Path $onRoot 'skill-comparison.json'
            comparison_report = Join-Path $onRoot 'skill-comparison.md'
            scoring_complete = $false
            recovery = [ordered]@{
                mode = 'vivado_only_no_model_resampling'
                skill_off = $recoveryResults['skill-off']
                skill_on = $recoveryResults['skill-on']
            }
            next_step = 'Run the frozen independent judge, then -CollectOnly with both hash-bound result files'
        }
        [IO.File]::WriteAllText(
            $completionPath,
            ($completion | ConvertTo-Json -Depth 7),
            $utf8NoBom)
        Write-Host "Targeted Vivado recovery complete; model outputs were not resampled. Evidence root: $outputPath"
        return
    }
    finally {
        Set-Location -LiteralPath $savedRecoveryLocation
    }
}

if ($CollectOnly) {
    if (-not (Test-Path -LiteralPath $outputPath -PathType Container)) {
        throw "Experiment directory not found: $outputPath"
    }
    if (Test-Path -LiteralPath (Join-Path $outputPath 'judge-invalidated.json') -PathType Leaf) {
        throw "Judge evidence has been invalidated.`nPreserve this experiment and use a fresh validated judge/run root."
    }
    foreach ($requiredPath in @($offRoot, $onRoot, $reviewRoot)) {
        if (-not (Test-Path -LiteralPath $requiredPath)) {
            throw "CollectOnly requires existing comparison evidence: $requiredPath"
        }
    }
    foreach ($judgePath in @($SkillOffJudgeResults, $SkillOnJudgeResults)) {
        if (-not [string]::IsNullOrWhiteSpace($judgePath) -and
                -not (Test-Path -LiteralPath $judgePath -PathType Leaf)) {
            throw "Judge results file not found: $judgePath"
        }
    }

    $savedCollectLocation = Get-Location
    try {
        Set-Location -LiteralPath $repoRoot
        if (Test-Path -LiteralPath $frozenInputsPath -PathType Leaf) {
            Assert-FrozenInputsUnchanged -ExperimentRoot $outputPath -ManifestPath $frozenInputsPath
        }
        else {
            Write-Warning 'Legacy experiment has no frozen-inputs.json; collect-only relies on its stored strict contracts'
        }
        $frozenScoring = Get-Content -LiteralPath (Join-Path $outputPath 'frozen-scoring.json') `
            -Raw | ConvertFrom-Json
        Assert-OfficialScoringContract -Scoring $frozenScoring -Context 'Frozen scoring contract'
        $collectTaskIds = @($frozenScoring.tasks | ForEach-Object { [string]$_.task_id })
        if ($collectTaskIds.Count -ne 30) {
            throw "CollectOnly requires exactly 30 task identifiers in frozen-scoring.json; found $($collectTaskIds.Count)"
        }
        $offVivadoEvidence = Assert-ArmVivadoEvidence -ArmName 'skill-off' `
            -ArmRoot $offRoot -ExpectedTaskIds $collectTaskIds `
            -ExpectedVersion $RequiredVivadoVersion -ExperimentRoot $outputPath
        $onVivadoEvidence = Assert-ArmVivadoEvidence -ArmName 'skill-on' `
            -ArmRoot $onRoot -ExpectedTaskIds $collectTaskIds `
            -ExpectedVersion $RequiredVivadoVersion -ExperimentRoot $outputPath
        $offCollectArgs = @(
            '-B', '-m', 'scripts.batch_eval', '--collect-only',
            '--output-dir', $offRoot,
            '--experience-review-root', $reviewRoot
        )
        if (-not [string]::IsNullOrWhiteSpace($SkillOffJudgeResults)) {
            $offCollectArgs += @('--judge-results', [IO.Path]::GetFullPath($SkillOffJudgeResults))
        }
        & python @offCollectArgs
        if ($LASTEXITCODE -ne 0) {
            throw "Skill-off collection failed with exit code $LASTEXITCODE"
        }

        $onCollectArgs = @(
            '-B', '-m', 'scripts.batch_eval', '--collect-only',
            '--output-dir', $onRoot,
            '--experience-review-root', $reviewRoot,
            '--compare-summary', (Join-Path $offRoot 'summary.json')
        )
        if (-not [string]::IsNullOrWhiteSpace($SkillOnJudgeResults)) {
            $onCollectArgs += @('--judge-results', [IO.Path]::GetFullPath($SkillOnJudgeResults))
        }
        & python @onCollectArgs
        if ($LASTEXITCODE -ne 0) {
            throw "Skill-on collection failed with exit code $LASTEXITCODE"
        }
        if (Test-Path -LiteralPath $frozenInputsPath -PathType Leaf) {
            Assert-FrozenInputsUnchanged -ExperimentRoot $outputPath -ManifestPath $frozenInputsPath
        }
        $offSummary = Get-Content -LiteralPath (Join-Path $offRoot 'summary.json') `
            -Raw | ConvertFrom-Json
        $onSummary = Get-Content -LiteralPath (Join-Path $onRoot 'summary.json') `
            -Raw | ConvertFrom-Json
        $scoringComplete = (
            [bool]$offSummary.official_scoring.initial.complete -and
            [bool]$offSummary.official_scoring.final.complete -and
            [bool]$onSummary.official_scoring.initial.complete -and
            [bool]$onSummary.official_scoring.final.complete -and
            $null -ne $offSummary.official_scoring.initial.task_set_score -and
            $null -ne $offSummary.official_scoring.final.task_set_score -and
            $null -ne $onSummary.official_scoring.initial.task_set_score -and
            $null -ne $onSummary.official_scoring.final.task_set_score
        )
        $completion = [ordered]@{
            schema_version = 4
            status = if ($scoringComplete) { 'complete' } else { 'judging_pending' }
            suite = [string]$frozenScoring.suite
            output_root = $outputPath
            task_count = $collectTaskIds.Count
            task_ids = $collectTaskIds
            scoring = Join-Path $outputPath 'frozen-scoring.json'
            frozen_inputs = $frozenInputsPath
            skill_off_vivado_evidence = $offVivadoEvidence
            skill_on_vivado_evidence = $onVivadoEvidence
            skill_off_summary = Join-Path $offRoot 'summary.json'
            skill_on_summary = Join-Path $onRoot 'summary.json'
            comparison = Join-Path $onRoot 'skill-comparison.json'
            comparison_report = Join-Path $onRoot 'skill-comparison.md'
            skill_off_capability_points = $offSummary.totals.final_capability_points
            skill_on_capability_points = $onSummary.totals.final_capability_points
            scoring_complete = $scoringComplete
        }
        [IO.File]::WriteAllText(
            $completionPath,
            ($completion | ConvertTo-Json -Depth 5),
            $utf8NoBom)
        $message = if ($scoringComplete) {
            'Comparison and official-formula scoring complete.'
        }
        else {
            'Comparison evidence refreshed; hash-bound judge results are still pending.'
        }
        Write-Host "$message Evidence root: $outputPath"
        if ($scoringComplete) {
            Write-Host ("Total score (30): Skill off={0}, Skill on={1}, delta={2}" -f `
                $offSummary.totals.final_capability_points,
                $onSummary.totals.final_capability_points,
                ($onSummary.totals.final_capability_points -
                    $offSummary.totals.final_capability_points))
            Write-Host "Per-task scores: $(Join-Path $onRoot 'skill-comparison.md')"
        }
        return
    }
    finally {
        Set-Location -LiteralPath $savedCollectLocation
    }
}

if (Test-Path -LiteralPath $outputPath) {
    throw "Refusing to reuse an existing experiment directory: $outputPath"
}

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
    }
)

function New-GeneratedTaskDefinition {
    param([Parameter(Mandatory = $true)][Collections.IDictionary]$Definition)

    $interface = ([string]$Definition.interface).Trim()
    $portList = ([string]$Definition.port_list).Trim()
    $requirements = ([string]$Definition.requirements).Trim()
    return [ordered]@{
        task_id = [string]$Definition.task_id
        reset_class = [string]$Definition.reset_class
        coverage_tags = @($Definition.coverage_tags)
        interface = $interface + [Environment]::NewLine
        prompt = @"
Design a synthesizable SystemVerilog module named TopModule with exactly this public interface:

$interface

Machine-readable port list:
$portList

$requirements

Do not add ports, parameters, initial blocks, delays, assertions, testbench code, or additional modules. Return one complete TopModule implementation.
"@
    }
}

$officialGeneratedSpecifications = @(
    [ordered]@{
        task_id = 't13_comb_priority_encoder'
        reset_class = 'none'
        coverage_tags = @('combinational', 'priority')
        interface = @'
module TopModule(
    input  logic [7:0] req,
    output logic       valid,
    output logic [2:0] index
);
'@
        port_list = @'
- input req (8 bits)
- output valid
- output index (3 bits)
'@
        requirements = @'
Implement a purely combinational priority encoder. valid is 1 exactly when req is nonzero. When valid is 1, index is the highest numbered asserted bit, so req[7] has highest priority and req[0] lowest. When req is zero, valid and index are both zero. Cover every input combination without inferring storage.
'@
    },
    [ordered]@{
        task_id = 't14_comb_masked_merge_popcount'
        reset_class = 'none'
        coverage_tags = @('combinational', 'packing_mapping', 'reduction')
        interface = @'
module TopModule(
    input  logic [15:0] a,
    input  logic [15:0] b,
    input  logic [15:0] mask,
    output logic [15:0] y,
    output logic [4:0]  replaced_count
);
'@
        port_list = @'
- input a (16 bits)
- input b (16 bits)
- input mask (16 bits)
- output y (16 bits)
- output replaced_count (5 bits)
'@
        requirements = @'
Implement purely combinational masked replacement. For each bit i, y[i] equals b[i] when mask[i] is 1 and otherwise equals a[i]. replaced_count is the population count of mask, from 0 through 16, independent of the data values. Outputs must respond to all input changes without storage.
'@
    },
    [ordered]@{
        task_id = 't15_comb_bcd_increment'
        reset_class = 'none'
        coverage_tags = @('combinational', 'counter', 'boundary')
        interface = @'
module TopModule(
    input  logic [7:0] bcd,
    input  logic       enable,
    output logic [7:0] next_bcd,
    output logic       carry
);
'@
        port_list = @'
- input bcd (8 bits)
- input enable
- output next_bcd (8 bits)
- output carry
'@
        requirements = @'
Treat bcd[7:4] and bcd[3:0] as decimal tens and ones. If either digit is greater than 9, output 00 and clear carry. For a valid input with enable 0, pass the value through and clear carry. With enable 1, increment decimal 00 through 99; 09 becomes 10, 98 becomes 99, and 99 becomes 00 with carry asserted. carry is zero for every other case. Use purely combinational logic.
'@
    },
    [ordered]@{
        task_id = 't16_sync_loadable_updown_counter'
        reset_class = 'synchronous_active_high'
        coverage_tags = @('sequential', 'counter', 'priority')
        interface = @'
module TopModule(
    input  logic       clk,
    input  logic       rst,
    input  logic       load,
    input  logic       en,
    input  logic       dir,
    input  logic [7:0] load_value,
    output logic [7:0] count,
    output logic       wrap_pulse
);
'@
        port_list = @'
- input clk
- input rst
- input load
- input en
- input dir
- input load_value (8 bits)
- output count (8 bits)
- output wrap_pulse
'@
        requirements = @'
All state changes occur on rising clk. rst is active-high synchronous and has highest priority, setting both outputs to zero. Next priority is load, which copies load_value into count and clears wrap_pulse. Otherwise, when en is 1, dir=1 increments modulo 256 and dir=0 decrements modulo 256. Assert wrap_pulse only for 255-to-0 or 0-to-255 respectively. When en is 0, hold count and clear wrap_pulse.
'@
    },
    [ordered]@{
        task_id = 't17_async_low_sampled_edge_detector'
        reset_class = 'asynchronous_active_low'
        coverage_tags = @('sequential', 'event', 'clock_enable')
        interface = @'
module TopModule(
    input  logic clk,
    input  logic rst_n,
    input  logic sample_en,
    input  logic signal_in,
    output logic rise_pulse,
    output logic fall_pulse
);
'@
        port_list = @'
- input clk
- input rst_n
- input sample_en
- input signal_in
- output rise_pulse
- output fall_pulse
'@
        requirements = @'
rst_n is an active-low asynchronous reset that immediately clears remembered history and both pulses. On each enabled rising clock edge, compare signal_in with the previous enabled sample: assert rise_pulse for 0-to-1 and fall_pulse for 1-to-0, then remember the current sample. On disabled edges, preserve history and clear both pulses. The first enabled high sample after reset is a rise because reset history is zero. Never assert both pulses together.
'@
    },
    [ordered]@{
        task_id = 't18_sync_retriggerable_pulse_stretcher'
        reset_class = 'synchronous_active_high'
        coverage_tags = @('sequential', 'timer', 'event')
        interface = @'
module TopModule(
    input  logic       clk,
    input  logic       rst,
    input  logic       trigger,
    input  logic [2:0] length,
    output logic       active,
    output logic [2:0] remaining
);
'@
        port_list = @'
- input clk
- input rst
- input trigger
- input length (3 bits)
- output active
- output remaining (3 bits)
'@
        requirements = @'
Use rising-edge state updates and active-high synchronous reset. Reset clears active and remaining. A trigger has priority over countdown: if length is zero, clear both outputs; otherwise set active and remaining to length. Without a trigger, an active interval decrements remaining once per edge. When remaining was 1, that edge clears active and remaining; when it was greater than 1, keep active high. While inactive, hold remaining at zero. A new trigger restarts the interval using the current length.
'@
    },
    [ordered]@{
        task_id = 't19_async_high_toggle_register'
        reset_class = 'asynchronous_active_high'
        coverage_tags = @('sequential', 'event', 'priority')
        interface = @'
module TopModule(
    input  logic clk,
    input  logic rst,
    input  logic en,
    input  logic toggle,
    output logic q,
    output logic changed_pulse
);
'@
        port_list = @'
- input clk
- input rst
- input en
- input toggle
- output q
- output changed_pulse
'@
        requirements = @'
rst is an active-high asynchronous reset that immediately clears q and changed_pulse. Otherwise on a rising edge, toggle q and assert changed_pulse exactly when en and toggle are both 1. For all other non-reset edges, hold q and clear changed_pulse. Reset deassertion alone must not change either output.
'@
    },
    [ordered]@{
        task_id = 't20_sync_four_state_controller'
        reset_class = 'synchronous_active_high'
        coverage_tags = @('sequential', 'fsm', 'onehot')
        interface = @'
module TopModule(
    input  logic       clk,
    input  logic       rst,
    input  logic       start,
    input  logic       step,
    input  logic       abort,
    output logic [3:0] state,
    output logic       done_pulse
);
'@
        port_list = @'
- input clk
- input rst
- input start
- input step
- input abort
- output state (4 bits)
- output done_pulse
'@
        requirements = @'
All updates are on rising clk with active-high synchronous reset. Encode IDLE=0001, A=0010, B=0100, and C=1000. Reset enters IDLE and clears done_pulse. In IDLE, start enters A; step and abort are ignored. In A or B, abort returns to IDLE, otherwise step advances A-to-B or B-to-C. In C, abort returns to IDLE without completion; otherwise step returns to IDLE and asserts done_pulse for that cycle. Clear done_pulse on all other cycles and ignore start outside IDLE.
'@
    },
    [ordered]@{
        task_id = 't21_sync_binary_gray_counter'
        reset_class = 'synchronous_active_low'
        coverage_tags = @('sequential', 'counter', 'encoding')
        interface = @'
module TopModule(
    input  logic       clk,
    input  logic       rst_n,
    input  logic       en,
    output logic [3:0] binary,
    output logic [3:0] gray
);
'@
        port_list = @'
- input clk
- input rst_n
- input en
- output binary (4 bits)
- output gray (4 bits)
'@
        requirements = @'
Use an active-low synchronous reset. A reset edge sets binary and gray to zero. On each enabled non-reset edge, increment binary modulo 16 and update gray to the reflected Gray encoding of the new binary value: new_binary XOR (new_binary shifted right by one). On disabled edges hold both outputs. At all observable times after an edge, gray must correspond to binary.
'@
    },
    [ordered]@{
        task_id = 't22_sync_running_parity'
        reset_class = 'synchronous_active_high'
        coverage_tags = @('sequential', 'reduction', 'accumulator')
        interface = @'
module TopModule(
    input  logic       clk,
    input  logic       rst,
    input  logic       clear,
    input  logic       valid,
    input  logic [7:0] data,
    output logic       parity,
    output logic [7:0] byte_count
);
'@
        port_list = @'
- input clk
- input rst
- input clear
- input valid
- input data (8 bits)
- output parity
- output byte_count (8 bits)
'@
        requirements = @'
All state updates occur on rising clk. Active-high synchronous reset has highest priority and clears both outputs. clear has next priority and also clears both outputs. On a valid edge, XOR parity with the reduction XOR of data and increment byte_count modulo 256. On an invalid edge, hold both outputs. parity therefore represents the XOR of every bit in all accepted bytes since the last reset or clear.
'@
    },
    [ordered]@{
        task_id = 't23_async_low_watchdog'
        reset_class = 'asynchronous_active_low'
        coverage_tags = @('sequential', 'timer', 'event')
        interface = @'
module TopModule(
    input  logic       clk,
    input  logic       rst_n,
    input  logic       en,
    input  logic       kick,
    input  logic [7:0] limit,
    output logic [7:0] count,
    output logic       expired_pulse
);
'@
        port_list = @'
- input clk
- input rst_n
- input en
- input kick
- input limit (8 bits)
- output count (8 bits)
- output expired_pulse
'@
        requirements = @'
rst_n is an active-low asynchronous reset that immediately clears count and expired_pulse. On rising edges, kick has priority and clears both outputs. Otherwise clear expired_pulse by default. If en is zero, hold count. If en is one and limit is zero, keep count zero and do not expire. For nonzero limit, increment count until the next increment would reach limit; on that edge assert expired_pulse and reset count to zero. Thus limit=1 expires on the first enabled edge after a kick.
'@
    },
    [ordered]@{
        task_id = 't24_sync_minmax_tracker'
        reset_class = 'synchronous_active_high'
        coverage_tags = @('sequential', 'comparison', 'state')
        interface = @'
module TopModule(
    input  logic       clk,
    input  logic       rst,
    input  logic       clear,
    input  logic       valid,
    input  logic [7:0] data,
    output logic       have_value,
    output logic [7:0] minimum,
    output logic [7:0] maximum
);
'@
        port_list = @'
- input clk
- input rst
- input clear
- input valid
- input data (8 bits)
- output have_value
- output minimum (8 bits)
- output maximum (8 bits)
'@
        requirements = @'
Use rising-edge updates. Active-high synchronous reset has highest priority, followed by clear; either clears have_value, minimum, and maximum. The first valid sample when have_value is zero initializes both minimum and maximum and sets have_value. Later valid samples update minimum only when data is smaller and maximum only when data is larger. Invalid edges hold all outputs. Comparisons are unsigned.
'@
    },
    [ordered]@{
        task_id = 't25_sync_round_robin_arbiter'
        reset_class = 'synchronous_active_high'
        coverage_tags = @('sequential', 'arbitration', 'priority')
        interface = @'
module TopModule(
    input  logic       clk,
    input  logic       rst,
    input  logic [3:0] request,
    input  logic       advance,
    output logic [3:0] grant,
    output logic       grant_valid
);
'@
        port_list = @'
- input clk
- input rst
- input request (4 bits)
- input advance
- output grant (4 bits)
- output grant_valid
'@
        requirements = @'
Maintain a two-bit starting-priority pointer, synchronously reset to requester 0. grant and grant_valid are combinational from request and the pointer. Search the four requesters in cyclic order starting at the pointer and grant only the first asserted request; if none is asserted, grant is zero and grant_valid is zero. On a rising edge with advance and grant_valid both high, move the pointer to the requester immediately after the granted one. Otherwise hold the pointer. advance with no request does nothing.
'@
    },
    [ordered]@{
        task_id = 't26_sync_serial_transmitter'
        reset_class = 'synchronous_active_low'
        coverage_tags = @('sequential', 'shift', 'handshake')
        interface = @'
module TopModule(
    input  logic       clk,
    input  logic       rst_n,
    input  logic       start,
    input  logic [7:0] data,
    output logic       tx,
    output logic       busy,
    output logic       done_pulse
);
'@
        port_list = @'
- input clk
- input rst_n
- input start
- input data (8 bits)
- output tx
- output busy
- output done_pulse
'@
        requirements = @'
Use rising-edge updates and active-low synchronous reset. Reset sets tx high, clears busy, and clears done_pulse. When idle, hold tx high; accepting start captures data, sets busy, and immediately presents data[0] on tx after that edge. While busy, ignore start and present one captured bit per cycle in LSB-first order. After bits 0 through 7 have each occupied a full cycle, return tx high, clear busy, and assert done_pulse for one cycle. Clear done_pulse on every other non-reset edge.
'@
    },
    [ordered]@{
        task_id = 't27_comb_barrel_shifter'
        reset_class = 'none'
        coverage_tags = @('combinational', 'shift', 'signedness')
        interface = @'
module TopModule(
    input  logic [15:0] data,
    input  logic [3:0]  amount,
    input  logic        right,
    input  logic        arithmetic_mode,
    output logic [15:0] y
);
'@
        port_list = @'
- input data (16 bits)
- input amount (4 bits)
- input right
- input arithmetic_mode
- output y (16 bits)
'@
        requirements = @'
Implement a purely combinational barrel shift. When right is zero, shift data left logically by amount and ignore arithmetic_mode. When right is one and arithmetic_mode is zero, shift right logically with zero fill. When both are one, shift right arithmetically by treating data as signed two's complement and replicating data[15]. amount zero must pass data unchanged. Do not infer storage.
'@
    },
    [ordered]@{
        task_id = 't28_sync_moving_sum_four'
        reset_class = 'synchronous_active_high'
        coverage_tags = @('sequential', 'memory', 'arithmetic')
        interface = @'
module TopModule(
    input  logic       clk,
    input  logic       rst,
    input  logic       sample_valid,
    input  logic [7:0] sample,
    output logic [9:0] sum,
    output logic [2:0] sample_count
);
'@
        port_list = @'
- input clk
- input rst
- input sample_valid
- input sample (8 bits)
- output sum (10 bits)
- output sample_count (3 bits)
'@
        requirements = @'
Track the sum of the most recent four accepted samples. Active-high synchronous reset clears all stored samples, sum, and sample_count. Only sample_valid edges accept data. Before four samples have been accepted, add each sample and increment sample_count. Thereafter sample_count stays at four and each accepted sample replaces the oldest one, so update sum by subtracting that oldest value and adding the new sample. Invalid edges hold all state. The maximum sum is 1020 and must not overflow 10 bits.
'@
    },
    [ordered]@{
        task_id = 't29_async_low_saturating_event_counter'
        reset_class = 'asynchronous_active_low'
        coverage_tags = @('sequential', 'counter', 'saturation')
        interface = @'
module TopModule(
    input  logic       clk,
    input  logic       rst_n,
    input  logic       clear,
    input  logic       event_valid,
    output logic [7:0] count,
    output logic       overflow_pulse
);
'@
        port_list = @'
- input clk
- input rst_n
- input clear
- input event_valid
- output count (8 bits)
- output overflow_pulse
'@
        requirements = @'
rst_n is an active-low asynchronous reset that immediately clears count and overflow_pulse. On rising edges, clear has priority and clears both outputs. Otherwise clear overflow_pulse by default. If event_valid is high and count is below 255, increment count. If event_valid is high while count is already 255, keep count saturated and assert overflow_pulse for that cycle. Invalid edges hold count and leave overflow_pulse low.
'@
    },
    [ordered]@{
        task_id = 't30_sync_handshake_timeout'
        reset_class = 'synchronous_active_high'
        coverage_tags = @('sequential', 'handshake', 'timer', 'priority')
        interface = @'
module TopModule(
    input  logic       clk,
    input  logic       rst,
    input  logic       start,
    input  logic       ack,
    input  logic [7:0] timeout_limit,
    output logic       busy,
    output logic       done_pulse,
    output logic       success,
    output logic [7:0] elapsed
);
'@
        port_list = @'
- input clk
- input rst
- input start
- input ack
- input timeout_limit (8 bits)
- output busy
- output done_pulse
- output success
- output elapsed (8 bits)
'@
        requirements = @'
All updates occur on rising clk with active-high synchronous reset. Reset clears every output. While idle, ignore ack; start begins an operation, sets busy, clears success and elapsed, and clears done_pulse. While busy, ignore start and clear done_pulse by default. ack has priority over timeout: an ack edge completes with busy zero, done_pulse one, and success one. Without ack, timeout_limit zero completes immediately as failure on the first busy edge. For a nonzero limit, increment elapsed on each busy edge; when the next elapsed value would equal timeout_limit, complete on that edge with success zero and done_pulse one. Retain elapsed and success after completion until the next start or reset.
'@
    }
)

$officialAdditionalDefinitions = @(
    $officialGeneratedSpecifications | ForEach-Object {
        New-GeneratedTaskDefinition -Definition $_
    }
)

if (-not [string]::IsNullOrWhiteSpace($InputRoot)) {
    if ($PSBoundParameters.ContainsKey('Suite')) {
        throw 'Suite cannot be combined with InputRoot; the input scoring contract owns the suite name'
    }
    $sourceInputPath = [IO.Path]::GetFullPath($InputRoot)
    $sourceTaskRoot = Join-Path $sourceInputPath 'tasks'
    $sourceScoringPath = Join-Path $sourceInputPath 'frozen-scoring.json'
    $sourcePrefix = $sourceTaskRoot.TrimEnd('\', '/') + [IO.Path]::DirectorySeparatorChar
    if ($outputPath.StartsWith($sourcePrefix, [StringComparison]::OrdinalIgnoreCase)) {
        throw 'OutputRoot must not be inside InputRoot/tasks'
    }
    if (-not (Test-Path -LiteralPath $sourceTaskRoot -PathType Container)) {
        throw "InputRoot is missing tasks/: $sourceInputPath"
    }
    if (-not (Test-Path -LiteralPath $sourceScoringPath -PathType Leaf)) {
        throw "legacy local-rubric packs are not supported.`nInputRoot is missing frozen-scoring.json: $sourceInputPath"
    }
    $sourceFrozenInputsPath = Join-Path $sourceInputPath 'frozen-inputs.json'
    if (Test-Path -LiteralPath $sourceFrozenInputsPath -PathType Leaf) {
        Assert-FrozenInputsUnchanged -ExperimentRoot $sourceInputPath `
            -ManifestPath $sourceFrozenInputsPath
    }
    $sourceScoring = Get-Content -LiteralPath $sourceScoringPath -Raw | ConvertFrom-Json
    Assert-OfficialScoringContract -Scoring $sourceScoring -Context 'InputRoot scoring contract'
    if (-not ($sourceScoring.tasks -is [Array]) -or $sourceScoring.tasks.Count -eq 0) {
        throw 'InputRoot scoring contract must contain a non-empty tasks array'
    }
    $suiteName = if ([string]::IsNullOrWhiteSpace([string]$sourceScoring.suite)) {
        'external'
    } else {
        [string]$sourceScoring.suite
    }
    $taskDefinitions = @($sourceScoring.tasks | ForEach-Object {
        $sourceTaskId = [string]$_.task_id
        if ($sourceTaskId -notmatch '^[A-Za-z0-9][A-Za-z0-9._-]*$') {
            throw "Unsafe or empty task_id in input scoring contract: $sourceTaskId"
        }
        $sourceDir = Join-Path $sourceTaskRoot $sourceTaskId
        if (-not (Test-Path -LiteralPath (Join-Path $sourceDir 'prompt.txt') -PathType Leaf)) {
            throw "Input task is missing prompt.txt: $sourceDir"
        }
        [ordered]@{
            task_id = $sourceTaskId
            reset_class = [string]$_.reset_class
            coverage_tags = @($_.coverage_tags | Where-Object {
                -not [string]::IsNullOrWhiteSpace([string]$_)
            })
            source_dir = $sourceDir
        }
    })
    $inputProvenance = [ordered]@{
        root = $sourceInputPath
        scoring_sha256 = (Get-FileHash -LiteralPath $sourceScoringPath -Algorithm SHA256).Hash.ToLowerInvariant()
    }
}
else {
    $suiteName = $Suite
    if ($Suite -in @('official-30', 'broad-12', 'target-4', 'target-2', 't10')) {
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
        if ($Suite -eq 'official-30') {
            $taskDefinitions = @($taskDefinitions + $officialAdditionalDefinitions |
                Sort-Object { $_.task_id })
        }
        if ($Suite -in @('target-4', 'target-2', 't10')) {
            $targetIds = if ($Suite -eq 't10') {
                @('t10_sync_overlapping_1011_detector')
            } elseif ($Suite -eq 'target-2') {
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
    $inputProvenance = [ordered]@{ kind = 'built_in'; suite = $Suite }
}

$requestedTaskIds = @($TaskId | ForEach-Object {
    @([string]$_ -split ',')
} | ForEach-Object { $_.Trim() } | Where-Object { $_ })
$allTaskIds = @($taskDefinitions | ForEach-Object { [string]$_.task_id })
foreach ($id in $allTaskIds) {
    if ($id -notmatch '^[A-Za-z0-9][A-Za-z0-9._-]*$') {
        throw "Unsafe or empty task_id in suite: $id"
    }
}
if ($allTaskIds.Count -ne (@($allTaskIds | Select-Object -Unique)).Count) {
    throw "Suite '$suiteName' contains duplicate task identifiers"
}
if ($requestedTaskIds.Count -ne (@($requestedTaskIds | Select-Object -Unique)).Count) {
    throw 'TaskId contains duplicate task identifiers'
}
if ($requestedTaskIds.Count -gt 0) {
    $taskById = @{}
    foreach ($task in $taskDefinitions) {
        $id = [string]$task.task_id
        if ($taskById.ContainsKey($id)) {
            throw "Duplicate task_id in suite: $id"
        }
        $taskById[$id] = $task
    }
    $unknownTaskIds = @($requestedTaskIds | Where-Object { -not $taskById.ContainsKey($_) })
    if ($unknownTaskIds.Count -gt 0) {
        throw "Unknown TaskId for suite '$suiteName': $($unknownTaskIds -join ', ')"
    }
    $taskDefinitions = @($requestedTaskIds | ForEach-Object { $taskById[$_] })
}

if ($ListTasks) {
    $taskDefinitions | ForEach-Object { Write-Output ([string]$_.task_id) }
    return
}
if ($taskDefinitions.Count -eq 0) {
    throw "Suite '$suiteName' contains no selected tasks"
}
if (-not $PrepareOnly -and $taskDefinitions.Count -ne 30) {
    throw "A scored Skill off/on comparison requires exactly 30 frozen tasks; suite '$suiteName' selected $($taskDefinitions.Count). Use the default official-30 suite or a 30-task InputRoot."
}

New-Item -ItemType Directory -Path $taskRoot -Force | Out-Null
New-Item -ItemType Directory -Path $reviewRoot -Force | Out-Null
New-Item -ItemType Directory -Path (Join-Path $outputPath 'eda') -Force | Out-Null

foreach ($task in $taskDefinitions) {
    $taskDir = Join-Path $taskRoot $task.task_id
    New-Item -ItemType Directory -Path $taskDir -Force | Out-Null
    if ($task.Contains('source_dir')) {
        Get-ChildItem -LiteralPath $task.source_dir -Force | Copy-Item -Destination $taskDir -Recurse -Force
    }
    else {
        [IO.File]::WriteAllText((Join-Path $taskDir 'prompt.txt'), $task.prompt, $utf8NoBom)
        if (-not [string]::IsNullOrWhiteSpace([string]$task.interface)) {
            [IO.File]::WriteAllText((Join-Path $taskDir 'interface.txt'), $task.interface, $utf8NoBom)
        }
    }
}

$scoring = [ordered]@{
    schema_version = 1
    suite = $suiteName
    frozen_before_generation = $true
    score_kind = 'official_level_coefficient'
    source = [ordered]@{
        repository = 'https://gitee.com/Vickyiii/rtlagent2026'
        document = 'SCORING.md'
        branch = 'master'
        verified_commit = 'afd135e7ba5f6ec4c6d77e7c927c894327537801'
    }
    level_coefficients = [ordered]@{ L0 = 0.0; L1 = 0.2; L2 = 0.7; L3 = 1.0 }
    task_set_score_formula = 'sum(scored task coefficients) / scored task count'
    capability_weight = 30.0
    capability_formula = '30 * task_set_score'
    counted_sample = 'pass@1'
    diagnostic_sample = 'pass@5_not_counted'
    environment_exclusions = @('LICENSE_ERROR', 'PART_NOT_LICENSED', 'FIXTURE_ERROR')
    gain_baseline = 'unchanged competition baseline.py; skill-off is not the official baseline'
    max_rounds = $MaxRounds
    input_provenance = $inputProvenance
    tasks = @($taskDefinitions | ForEach-Object {
        [ordered]@{
            task_id = $_.task_id
            reset_class = $_.reset_class
            coverage_tags = @($_.coverage_tags | Where-Object {
                -not [string]::IsNullOrWhiteSpace([string]$_)
            })
        }
    })
}
[IO.File]::WriteAllText(
    (Join-Path $outputPath 'frozen-scoring.json'),
    ($scoring | ConvertTo-Json -Depth 10),
    $utf8NoBom)

$selectedTaskIds = @($taskDefinitions | ForEach-Object { [string]$_.task_id })
$frozenInputs = Get-FrozenInputRecord -ExperimentRoot $outputPath `
    -SuiteName $suiteName -SelectedTaskIds $selectedTaskIds
[IO.File]::WriteAllText(
    $frozenInputsPath,
    ($frozenInputs | ConvertTo-Json -Depth 8),
    $utf8NoBom)

$runner = @'
@echo off
python -B -m agent.main --input "%~1" --output "%~2"
'@
[IO.File]::WriteAllText($runnerPath, $runner, $utf8NoBom)

$managedEnvironmentNames = @(
    'SILICONFLOW_API_KEY', 'DASHSCOPE_API_KEY', 'LLM_API_KEY',
    'LLM_BACKEND', 'LLM_BASE_URL', 'MODEL_NAME', 'LLM_MODEL',
    'LLM_ENABLE_THINKING', 'LLM_THINKING_FORMAT',
    'AGENT_SKILLS', 'AGENT_SELFTEST', 'AGENT_MAX_ROUNDS',
    'AGENT_DEADLINE_S', 'AGENT_RESERVE_S', 'AGENT_VERIFICATION_RESERVE_S',
    'AGENT_MAX_TOKENS',
    'AGENT_CONTEXT_CHARS', 'AGENT_CONTEXT_TOKENS', 'AGENT_GUIDANCE_CHARS',
    'AGENT_ALLOW_UNVERIFIED', 'FODEX_VIVADO_BACKEND', 'FODEX_VIVADO_ROOT',
    'FODEX_WINDOWS_VIVADO_ROOT', 'FODEX_REQUIRED_VIVADO_VERSION',
    'FODEX_TARGET_PART', 'FODEX_MODEL_SERVICE_VERSION',
    'FODEX_EXPERIENCE_REVIEW_ROOT', 'EDA_TMP'
)
$savedEnvironment = @{}
foreach ($name in $managedEnvironmentNames) {
    $item = Get-Item -LiteralPath "Env:$name" -ErrorAction SilentlyContinue
    $savedEnvironment[$name] = [ordered]@{
        present = $null -ne $item
        value = if ($null -eq $item) { $null } else { [string]$item.Value }
    }
}

$savedLocation = Get-Location
try {
    Set-Location -LiteralPath $repoRoot

    $preflight = @'
import sys
from pathlib import Path

sys.path.insert(0, sys.argv[2])
from agent.tools.rtl import module_ports, prompt_ports

task_root = Path(sys.argv[1])
task_dirs = sorted(path for path in task_root.iterdir()
                   if path.is_dir() and (path / "prompt.txt").is_file())
for task_dir in task_dirs:
    prompt = (task_dir / "prompt.txt").read_text(encoding="utf-8")
    if not prompt.strip():
        raise SystemExit(f"empty frozen prompt: {task_dir.name}")
    interface_path = task_dir / "interface.txt"
    if not interface_path.is_file():
        continue
    interface = interface_path.read_text(encoding="utf-8")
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
print(f"preflight passed for {len(task_dirs)} frozen tasks")
'@
    $preflightPath = Join-Path $outputPath 'preflight.py'
    [IO.File]::WriteAllText($preflightPath, $preflight, $utf8NoBom)
    & python -B $preflightPath $taskRoot $repoRoot
    if ($LASTEXITCODE -ne 0) {
        throw "Frozen task preflight failed with exit code $LASTEXITCODE"
    }
    Assert-FrozenInputsUnchanged -ExperimentRoot $outputPath -ManifestPath $frozenInputsPath

    if ($PrepareOnly) {
        $prepared = [ordered]@{
            schema_version = 4
            status = 'prepared'
            suite = $suiteName
            output_root = $outputPath
            task_count = $taskDefinitions.Count
            task_ids = $selectedTaskIds
            tasks = @($selectedTaskIds | ForEach-Object {
                Join-Path (Join-Path $taskRoot $_) 'prompt.txt'
            })
            scoring = Join-Path $outputPath 'frozen-scoring.json'
            frozen_inputs = $frozenInputsPath
            reuse = "Pass -InputRoot '$outputPath' with a new -OutputRoot"
        }
        [IO.File]::WriteAllText(
            $completionPath,
            ($prepared | ConvertTo-Json -Depth 5),
            $utf8NoBom)
        Write-Host "Prepared frozen comparison inputs. Evidence root: $outputPath"
        return
    }

    if ($UseCurrentModelEnvironment) {
        $modelOptions = @('BaseUrl', 'ModelName', 'ModelServiceVersion', 'EnableThinking', 'ForceKeyPrompt')
        $conflicts = @($modelOptions | Where-Object { $PSBoundParameters.ContainsKey($_) })
        if ($conflicts.Count -gt 0) {
            throw "UseCurrentModelEnvironment cannot be combined with: $($conflicts -join ', ')"
        }
    }

    $env:AGENT_SELFTEST = $SelfTest
    $env:AGENT_MAX_ROUNDS = [string]$MaxRounds
    $env:AGENT_DEADLINE_S = [string]$AgentDeadlineSeconds
    $env:AGENT_RESERVE_S = [string]$AgentReserveSeconds
    $env:AGENT_VERIFICATION_RESERVE_S = [string]$VerificationReserveSeconds
    $env:AGENT_MAX_TOKENS = [string]$MaxOutputTokens
    $env:AGENT_CONTEXT_CHARS = [string]$ContextChars
    $env:AGENT_CONTEXT_TOKENS = [string]$ContextTokens
    $env:AGENT_GUIDANCE_CHARS = [string]$GuidanceChars
    $env:AGENT_ALLOW_UNVERIFIED = $AllowUnverified
    $env:FODEX_VIVADO_BACKEND = $VivadoBackend
    $effectiveVivadoRoot = Resolve-VivadoRoot -Backend $VivadoBackend `
        -RequestedRoot $VivadoRoot
    if ($VivadoBackend -eq 'windows') {
        Remove-Item Env:FODEX_VIVADO_ROOT -ErrorAction SilentlyContinue
        $env:FODEX_WINDOWS_VIVADO_ROOT = $effectiveVivadoRoot
    }
    else {
        Remove-Item Env:FODEX_WINDOWS_VIVADO_ROOT -ErrorAction SilentlyContinue
        $env:FODEX_VIVADO_ROOT = $effectiveVivadoRoot
    }
    $env:FODEX_REQUIRED_VIVADO_VERSION = $RequiredVivadoVersion
    $env:FODEX_TARGET_PART = $TargetPart
    $env:FODEX_EXPERIENCE_REVIEW_ROOT = $reviewRoot
    $env:EDA_TMP = Join-Path $outputPath 'eda'

    $probeTimeout = $AgentDeadlineSeconds - $AgentReserveSeconds
    $vivadoProbe = Invoke-VivadoToolchainProbe -ExperimentRoot $outputPath `
        -RepositoryRoot $repoRoot -ExpectedVersion $RequiredVivadoVersion `
        -TimeoutSeconds $probeTimeout

    if (-not $UseCurrentModelEnvironment) {
        $configureArguments = @{
            BaseUrl = $BaseUrl
            ModelName = $ModelName
        }
        if ($EnableThinking) {
            $configureArguments.EnableThinking = $true
        }
        if ($ForceKeyPrompt) {
            $configureArguments.ForceKeyPrompt = $true
        }
        . (Join-Path $PSScriptRoot 'configure_siliconflow_qwen3.ps1') @configureArguments
        $env:FODEX_MODEL_SERVICE_VERSION = $ModelServiceVersion
    }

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
    Assert-FrozenInputsUnchanged -ExperimentRoot $outputPath -ManifestPath $frozenInputsPath
    $env:AGENT_SKILLS = 'off'
    & python @commonArgs '--output-dir' $offRoot
    if ($LASTEXITCODE -ne 0) {
        throw "Skill-off batch failed with exit code $LASTEXITCODE"
    }

    Write-Host 'Running frozen comparison arm 2/2: Skill on'
    Assert-FrozenInputsUnchanged -ExperimentRoot $outputPath -ManifestPath $frozenInputsPath
    $env:AGENT_SKILLS = 'on'
    & python @commonArgs '--output-dir' $onRoot '--compare-summary' (Join-Path $offRoot 'summary.json')
    if ($LASTEXITCODE -ne 0) {
        throw "Skill-on batch failed with exit code $LASTEXITCODE"
    }
    Assert-FrozenInputsUnchanged -ExperimentRoot $outputPath -ManifestPath $frozenInputsPath
    $offVivadoEvidence = Assert-ArmVivadoEvidence -ArmName 'skill-off' `
        -ArmRoot $offRoot -ExpectedTaskIds $selectedTaskIds `
        -ExpectedVersion $RequiredVivadoVersion -ExperimentRoot $outputPath
    $onVivadoEvidence = Assert-ArmVivadoEvidence -ArmName 'skill-on' `
        -ArmRoot $onRoot -ExpectedTaskIds $selectedTaskIds `
        -ExpectedVersion $RequiredVivadoVersion -ExperimentRoot $outputPath

    $completion = [ordered]@{
        schema_version = 4
        status = 'judging_pending'
        suite = $suiteName
        output_root = $outputPath
        task_count = $taskDefinitions.Count
        task_ids = $selectedTaskIds
        max_rounds = $MaxRounds
        tasks = @($selectedTaskIds | ForEach-Object {
            Join-Path (Join-Path $taskRoot $_) 'prompt.txt'
        })
        scoring = Join-Path $outputPath 'frozen-scoring.json'
        frozen_inputs = $frozenInputsPath
        vivado_probe = $vivadoProbe
        skill_off_vivado_evidence = $offVivadoEvidence
        skill_on_vivado_evidence = $onVivadoEvidence
        skill_off_summary = Join-Path $offRoot 'summary.json'
        skill_on_summary = Join-Path $onRoot 'summary.json'
        comparison = Join-Path $onRoot 'skill-comparison.json'
        comparison_report = Join-Path $onRoot 'skill-comparison.md'
        scoring_complete = $false
        next_step = 'Run -CollectOnly with both hash-bound judge result files'
    }
    [IO.File]::WriteAllText(
        $completionPath,
        ($completion | ConvertTo-Json -Depth 5),
        $utf8NoBom)
    Write-Host "Generation comparison complete; official-formula scoring is pending judge results. Evidence root: $outputPath"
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
    foreach ($name in $managedEnvironmentNames) {
        $state = $savedEnvironment[$name]
        if ($state.present) {
            [Environment]::SetEnvironmentVariable($name, [string]$state.value, 'Process')
        }
        else {
            [Environment]::SetEnvironmentVariable($name, $null, 'Process')
        }
    }
    Set-Location -LiteralPath $savedLocation
}
