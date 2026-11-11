param([string]$Python = '')
$ErrorActionPreference = 'Stop'
$packageRoot = Split-Path -Parent $PSScriptRoot
$candidates = @()
if ($Python) { $candidates += $Python }
$py = Get-Command py.exe -ErrorAction SilentlyContinue
if ($py) {
    foreach ($version in @('-3.13', '-3.12', '-3.11')) {
        try { $found = & $py.Source $version -c 'import sys; print(sys.executable)' 2>$null }
        catch { continue }
        if ($LASTEXITCODE -eq 0 -and $found) { $candidates += $found.Trim() }
    }
}
$command = Get-Command python.exe -ErrorAction SilentlyContinue
if ($command) { $candidates += $command.Source }
$chosen = $null
foreach ($candidate in ($candidates | Select-Object -Unique)) {
    if (!(Test-Path -LiteralPath $candidate -PathType Leaf)) { continue }
    try { & $candidate -B -c 'import sys, tkinter; raise SystemExit(0 if (3,11) <= sys.version_info[:2] < (3,14) else 1)' 2>$null }
    catch { continue }
    if ($LASTEXITCODE -eq 0) { $chosen = $candidate; break }
}
if (!$chosen) {
    Add-Type -AssemblyName System.Windows.Forms
    [System.Windows.Forms.MessageBox]::Show('请先安装 Windows Python 3.11–3.13（包含 Tcl/Tk），然后重新运行此入口。', 'Fodex · Trylo') | Out-Null
    exit 1
}
$windowless = Join-Path (Split-Path -Parent $chosen) 'pythonw.exe'
if (!(Test-Path -LiteralPath $windowless)) { $windowless = $chosen }
$launch = Join-Path $packageRoot 'launch.py'
# No key is passed on the command line. The GUI owns interactive credential collection.
& $windowless -B $launch
exit $LASTEXITCODE
