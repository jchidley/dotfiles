#requires -Version 7.0

$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false

$script = Join-Path (Split-Path $PSScriptRoot -Parent) 'lib\clip1.py'
if (-not (Test-Path -LiteralPath $script -PathType Leaf)) {
    [Console]::Error.WriteLine("clip1: missing core script: $script")
    exit 1
}

$uvExe = if ($env:CLIP1_UV) {
    $env:CLIP1_UV
} else {
    $cmd = Get-Command -Name 'uv' -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($null -ne $cmd) { $cmd.Source } else { Join-Path $PSScriptRoot 'uv.exe' }
}

if (-not (Test-Path -LiteralPath $uvExe -PathType Leaf)) {
    [Console]::Error.WriteLine("clip1: uv not found on PATH (expected $uvExe)")
    exit 1
}

if ($MyInvocation.ExpectingInput) {
    $input | & $uvExe run --no-project --offline -- python $script @args
} else {
    & $uvExe run --no-project --offline -- python $script @args
}
exit $LASTEXITCODE
