param(
    [ValidateSet('Install','Run','Status','Remove')][string]$Action = 'Status',
    [Parameter(Mandatory=$true)][string]$TaskName,
    [Parameter(Mandatory=$true)][string]$Workspace,
    [Parameter(Mandatory=$true)][string]$Python
)
$ErrorActionPreference = 'Stop'
if ($TaskName -notmatch '^FodexTrylo-Setup-[a-f0-9]{16}$') { throw 'Invalid task name' }
$workspacePath = (Resolve-Path -LiteralPath $Workspace).Path
$pythonPath = (Resolve-Path -LiteralPath $Python).Path
$windowless = Join-Path (Split-Path -Parent $pythonPath) 'pythonw.exe'
if (!(Test-Path -LiteralPath $windowless)) { throw 'pythonw.exe is required' }
$launcher = Join-Path $workspacePath 'integration\trylo\launch.py'
if (!(Test-Path -LiteralPath $launcher)) { throw 'Workspace setup launcher is missing' }
$arguments = '-B "' + $launcher + '" --on-demand'
$task = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
if ($task -and ($task.Actions.Count -ne 1 -or $task.Actions[0].Execute -ne $windowless -or $task.Actions[0].Arguments -ne $arguments)) {
    throw 'Task name belongs to a different command; not replaced'
}
if ($task -and ([string]$task.Principal.RunLevel -ne 'Limited' -or $task.Triggers.Count -gt 0)) {
    throw 'Existing task is not a limited, on-demand-only setup task'
}
if ($Action -eq 'Install' -and !$task) {
    $account = [Security.Principal.WindowsIdentity]::GetCurrent().Name
    $taskAction = New-ScheduledTaskAction -Execute $windowless -Argument $arguments -WorkingDirectory $workspacePath
    $principal = New-ScheduledTaskPrincipal -UserId $account -LogonType Interactive -RunLevel Limited
    $settings = New-ScheduledTaskSettingsSet -ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances IgnoreNew -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
    Register-ScheduledTask -TaskName $TaskName -Action $taskAction -Principal $principal -Settings $settings -Description 'Open the Fodex setup window on explicit MCP demand. No logon trigger, credentials or model execution.' | Out-Null
} elseif ($Action -eq 'Run') {
    if (!$task) { throw 'Run the one-time Fodex setup to install this task first' }
    Start-ScheduledTask -TaskName $TaskName
} elseif ($Action -eq 'Remove' -and $task) {
    Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
}
$task = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
[pscustomobject]@{Installed=[bool]$task; State=if($task){[string]$task.State}else{'NotInstalled'}} | ConvertTo-Json -Compress
