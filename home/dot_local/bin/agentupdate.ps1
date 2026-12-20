#requires -Version 7.0

$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false

$script = Join-Path (Split-Path $PSScriptRoot -Parent) 'lib\agentupdate.py'
if (-not (Test-Path -LiteralPath $script -PathType Leaf)) {
    [Console]::Error.WriteLine("agentupdate: missing core script: $script")
    exit 1
}

$uvExe = if ($env:AGENTUPDATE_UV) {
    $env:AGENTUPDATE_UV
} else {
    $cmd = Get-Command -Name 'uv' -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($null -ne $cmd) { $cmd.Source } else { Join-Path $PSScriptRoot 'uv.exe' }
}

if (-not (Test-Path -LiteralPath $uvExe -PathType Leaf)) {
    [Console]::Error.WriteLine("agentupdate: uv not found on PATH (expected $uvExe)")
    exit 1
}

if (-not $env:AGENTUPDATE_PWSH) {
    $env:AGENTUPDATE_PWSH = (Get-Process -Id $PID).Path
}

& $uvExe run --no-project --offline -- python $script @args
exit $LASTEXITCODE
