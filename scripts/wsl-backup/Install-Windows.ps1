#requires -Version 7.0
[CmdletBinding()]
param(
    [string] $DistroName = 'Debian4'
)

$ErrorActionPreference = 'Stop'
if ([string]::IsNullOrWhiteSpace($DistroName) -or $DistroName -match '[\r\n"]') {
    throw 'Invalid WSL distro name'
}

$installRoot = Join-Path $env:LOCALAPPDATA 'WSLBackup'
$systemRoot = Join-Path $installRoot 'system'
New-Item -ItemType Directory -Path $systemRoot -Force | Out-Null

# Install only the current read-only interface. Never redeploy the obsolete
# combined capture controller or recreate routine Windows tasks.
Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'system\Get-WslBackupStatus.ps1') `
    -Destination (Join-Path $systemRoot 'Get-WslBackupStatus.ps1') -Force

[pscustomobject]@{
    Distro = $DistroName
    SystemController = (Join-Path $systemRoot 'Get-WslBackupStatus.ps1')
} | Format-List
