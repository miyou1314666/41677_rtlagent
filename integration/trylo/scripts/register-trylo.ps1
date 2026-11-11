param(
    [Parameter(Mandatory = $true)][string]$TryloInstall,
    [Parameter(Mandatory = $true)][string]$Python,
    [Parameter(Mandatory = $true)][string]$Config,
    [string]$Name = 'fodex'
)
$ErrorActionPreference = 'Stop'
$packageRoot = Split-Path -Parent $PSScriptRoot
$repositoryRoot = Split-Path -Parent (Split-Path -Parent $packageRoot)
$pythonPath = (Resolve-Path -LiteralPath $Python).Path
$configPath = (Resolve-Path -LiteralPath $Config).Path
$nodePath = Join-Path $TryloInstall 'runtime\node\win-x64\node.exe'
$cliPath = Join-Path $TryloInstall 'cli\dist\cmd\trylo\main.js'
foreach ($requiredPath in @($nodePath, $cliPath)) {
    if (!(Test-Path -LiteralPath $requiredPath -PathType Leaf)) { throw "Missing: $requiredPath" }
}
# Explicit invocation registers tools only; it never starts the dispatcher or an engine task.
Push-Location $repositoryRoot
try {
    & $pythonPath -B -m fodex_trylo.commands.app health --config $configPath
    if ($LASTEXITCODE -ne 0) { throw 'Connector configuration or package installation is invalid' }
    & $nodePath $cliPath mcp add $Name --scope project -- $pythonPath -B -m fodex_trylo.commands.app serve --config $configPath
    if ($LASTEXITCODE -ne 0) { throw 'MCP registration failed; an existing entry is not replaced' }
    & $nodePath $cliPath mcp status --json
    if ($LASTEXITCODE -ne 0) { throw 'MCP connection check failed' }
} finally {
    Pop-Location
}
