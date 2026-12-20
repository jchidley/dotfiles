#requires -Version 7.0

$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false

$script = Join-Path (Split-Path $PSScriptRoot -Parent) 'lib\pimin.py'
if (-not (Test-Path -LiteralPath $script -PathType Leaf)) {
    [Console]::Error.WriteLine("pimin: missing core script: $script")
    exit 1
}

$uvExe = if ($env:PIMIN_UV) {
    $env:PIMIN_UV
} else {
    $cmd = Get-Command -Name 'uv' -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($null -ne $cmd) { $cmd.Source } else { Join-Path $PSScriptRoot 'uv.exe' }
}

if (-not (Test-Path -LiteralPath $uvExe -PathType Leaf)) {
    [Console]::Error.WriteLine("pimin: uv not found on PATH (expected $uvExe)")
    exit 1
}

$env:PIMIN_INVOKED_AS = 'pimin'
if (-not $env:PIMIN_PWSH) {
    $env:PIMIN_PWSH = (Get-Process -Id $PID).Path
}

& $uvExe run --no-project --offline -- python $script @args
exit $LASTEXITCODE
