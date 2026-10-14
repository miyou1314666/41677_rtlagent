[CmdletBinding()]
param(
    [switch]$ForceKeyPrompt,
    [switch]$EnableThinking,
    [ValidateNotNullOrEmpty()]
    [string]$BaseUrl = 'https://api.siliconflow.cn/v1',
    [ValidateNotNullOrEmpty()]
    [string]$ModelName = 'Qwen/Qwen3-14B'
)

$ErrorActionPreference = 'Stop'

# Do not pass a stale credential for the previous provider to child processes.
Remove-Item Env:DASHSCOPE_API_KEY -ErrorAction SilentlyContinue

if ($ForceKeyPrompt) {
    Remove-Item Env:SILICONFLOW_API_KEY -ErrorAction SilentlyContinue
}

if ([string]::IsNullOrWhiteSpace($env:SILICONFLOW_API_KEY)) {
    $secureKey = Read-Host 'Enter a newly rotated SILICONFLOW_API_KEY' -AsSecureString
    $keyPointer = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secureKey)
    try {
        $plainKey = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($keyPointer)
        if ([string]::IsNullOrWhiteSpace($plainKey)) {
            throw 'SILICONFLOW_API_KEY must not be empty'
        }
        $env:SILICONFLOW_API_KEY = $plainKey
    }
    finally {
        $plainKey = $null
        [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($keyPointer)
    }
}

# This script selects SiliconFlow explicitly. Do not let a generic credential
# from another provider silently win ChatClient's documented precedence order.
Remove-Item Env:LLM_API_KEY -ErrorAction SilentlyContinue

$env:LLM_BACKEND = 'openai'
$env:LLM_BASE_URL = $BaseUrl.TrimEnd('/')
$env:MODEL_NAME = $ModelName
$env:LLM_ENABLE_THINKING = if ($EnableThinking) { 'on' } else { 'off' }
$env:LLM_THINKING_FORMAT = 'top_level'

Write-Host "Configured Fodex for $ModelName on SiliconFlow with top-level thinking parameters set to $($env:LLM_ENABLE_THINKING)."
Write-Host "Endpoint: $($env:LLM_BASE_URL)"
Write-Host 'The API key remains only in this PowerShell process environment.'
