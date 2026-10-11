[CmdletBinding()]
param(
    [switch]$ForceKeyPrompt,
    [switch]$EnableThinking,
    [ValidateNotNullOrEmpty()]
    [string]$BaseUrl = 'https://dashscope.aliyuncs.com/compatible-mode/v1',
    [ValidateNotNullOrEmpty()]
    [string]$ModelName = 'qwen3-14b'
)

$ErrorActionPreference = 'Stop'

if ($ForceKeyPrompt) {
    Remove-Item Env:DASHSCOPE_API_KEY -ErrorAction SilentlyContinue
}

if ([string]::IsNullOrWhiteSpace($env:DASHSCOPE_API_KEY)) {
    $secureKey = Read-Host 'Enter a newly rotated DASHSCOPE_API_KEY' -AsSecureString
    $keyPointer = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secureKey)
    try {
        $plainKey = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($keyPointer)
        if ([string]::IsNullOrWhiteSpace($plainKey)) {
            throw 'DASHSCOPE_API_KEY must not be empty'
        }
        $env:DASHSCOPE_API_KEY = $plainKey
    }
    finally {
        $plainKey = $null
        [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($keyPointer)
    }
}

# This script selects DashScope explicitly. Do not let a generic credential from
# another provider silently win ChatClient's documented precedence order.
Remove-Item Env:LLM_API_KEY -ErrorAction SilentlyContinue

$env:LLM_BACKEND = 'openai'
$env:LLM_BASE_URL = $BaseUrl.TrimEnd('/')
$env:MODEL_NAME = $ModelName
$env:LLM_ENABLE_THINKING = if ($EnableThinking) { 'on' } else { 'off' }
$env:LLM_THINKING_FORMAT = 'top_level'

Write-Host "Configured Fodex for $ModelName with top-level thinking parameters set to $($env:LLM_ENABLE_THINKING)."
Write-Host "Endpoint: $($env:LLM_BASE_URL)"
Write-Host 'The API key remains only in this PowerShell process environment.'
