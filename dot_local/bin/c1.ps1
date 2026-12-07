#requires -Version 7.0

$clip1 = Join-Path $PSScriptRoot 'clip1.ps1'
if (-not (Test-Path -LiteralPath $clip1 -PathType Leaf)) {
    [Console]::Error.WriteLine("c1: clip1.ps1 not found: $clip1")
    exit 1
}

if ($MyInvocation.ExpectingInput) {
    $input | & $clip1 @args
} else {
    & $clip1 @args
}
exit $LASTEXITCODE
