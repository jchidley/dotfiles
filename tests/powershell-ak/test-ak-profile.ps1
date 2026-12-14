#requires -Version 7.0
$ErrorActionPreference = 'Stop'

$testDir = if ($env:DOTFILES_TEST_DIR) { $env:DOTFILES_TEST_DIR } else { $PSScriptRoot }
$repoRoot = if ($env:DOTFILES_REPO_ROOT) {
    $env:DOTFILES_REPO_ROOT
} else {
    (Resolve-Path (Join-Path $testDir '..\..')).Path
}
$modulePath = Join-Path $repoRoot 'Documents\PowerShell\ak-profile.ps1'
$work = Join-Path $env:TEMP ('powershell-ak-profile-test-' + [guid]::NewGuid().ToString('N'))

function Assert-Equal($Actual, $Expected, [string]$Message) {
    if ($Actual -ne $Expected) {
        throw "$Message (expected '$Expected', got '$Actual')"
    }
}

function Assert-True($Value, [string]$Message) {
    if (-not $Value) { throw $Message }
}

function Assert-Throws([scriptblock]$Action, [string]$Pattern, [string]$Message) {
    try {
        & $Action
    } catch {
        if ($_.Exception.Message -notmatch $Pattern) {
            throw "$Message (unexpected error: $($_.Exception.Message))"
        }
        return
    }
    throw "$Message (no error was raised)"
}

try {
    $null = New-Item -ItemType Directory -Path $work
    . $modulePath

    # The nominated distro is mandatory, unique, and validated.
    $script:AkVaultConfig = Join-Path $work 'vault.conf'
    $script:AkWslDistro = $null
    Set-Content -LiteralPath $script:AkVaultConfig -Value "wsl_distro=Debian-Recovered`n"
    Initialize-AkVault
    Assert-Equal $script:AkWslDistro 'Debian-Recovered' 'named WSL distro was not loaded'

    $script:AkWslDistro = $null
    Set-Content -LiteralPath $script:AkVaultConfig -Value "wsl_distro=Debian`nwsl_distro=Ubuntu`n"
    Assert-Throws { Initialize-AkVault } 'exactly one' 'duplicate distro nomination did not fail closed'

    $script:AkWslDistro = $null
    Set-Content -LiteralPath $script:AkVaultConfig -Value "wsl_distro=Debian;bad`n"
    Assert-Throws { Initialize-AkVault } 'Invalid wsl_distro' 'unsafe distro nomination was accepted'

    # Fake only the captured WSL response; the real profile parser, lifetime,
    # location hook and process environment are exercised below.
    $values = @{ alpha = 'fake-alpha-value'; beta = 'fake-beta-value' }
    $envVars = @{ alpha = 'TEST_AK_ALPHA'; beta = 'TEST_AK_BETA'; missing = 'TEST_AK_MISSING' }
    $calls = [System.Collections.Generic.List[string]]::new()
    $script:SecondsLeft = 600
    $script:Fail = $false
    function Get-AkProfileBatch([string[]]$Services, [string]$Previous) {
        if ($script:Reuse -and $Previous -ceq ('a' * 64)) { return 'unchanged' }
        if ($script:Fail) { throw 'transport unavailable' }
        $fields = foreach ($service in $Services) {
            if ($service -eq 'private') { throw 'service is not exportable' }
            $calls.Add("get:$service")
            $envVars[$service]
            [string]$values[$service]
        }
        $global:LASTEXITCODE = 9
        (@('a' * 64) + @($fields) + $script:SecondsLeft) -join "`0"
    }

    $env:AK_PROFILE_VARS = 'TEST_AK_INHERITED'
    $env:TEST_AK_INHERITED = 'stale'
    $env:TEST_AK_MISSING = 'old'
    $env:TEST_AK_RETIRED = 'old'
    $env:TEST_AK_OTHER = 'unchanged'
    $global:LASTEXITCODE = 17

    $script:AkExportProfile = Join-Path $work '.envrc'
    Set-Content -LiteralPath $script:AkExportProfile -Value @(
        '# reviewed services'
        'unset TEST_AK_RETIRED'
        'use_ak alpha missing alpha'
        'use_ak beta'
    )
    $warningOutput = @(Import-AkExportProfile 3>&1)
    Assert-True (-not (Test-Path Env:TEST_AK_INHERITED)) 'inherited export survived refresh'
    Assert-True (-not (Test-Path Env:TEST_AK_RETIRED)) 'unset line was not applied'
    Assert-Equal $global:LASTEXITCODE 17 'import clobbered the last native result'
    Assert-True (($warningOutput -join "`n") -notmatch 'fake-') 'import printed credentials'
    Assert-Equal $env:TEST_AK_ALPHA 'fake-alpha-value' 'available alpha secret was not imported'
    Assert-Equal $env:TEST_AK_BETA 'fake-beta-value' 'available beta secret was not imported'
    Assert-True (-not (Test-Path Env:TEST_AK_MISSING)) 'missing secret created an environment variable'
    Assert-True (($warningOutput -join "`n") -match 'missing') 'missing service was not summarized'
    Assert-Equal @($calls | Where-Object { $_ -eq 'get:alpha' }).Count 1 'duplicate service was resolved more than once'

    # Invalid syntax clears managed keys without applying any new values.
    Remove-Item Env:TEST_AK_ALPHA -ErrorAction SilentlyContinue
    Set-Content -LiteralPath $script:AkExportProfile -Value @('use_ak alpha', 'export BAD=value')
    Assert-Throws { Import-AkExportProfile } 'Invalid ak export profile line' 'shell syntax in profile was accepted'
    Assert-True (-not (Test-Path Env:TEST_AK_ALPHA)) 'invalid profile partially mutated the environment'

    Assert-True (-not (Test-Path Env:TEST_AK_BETA)) 'invalid profile retained stale exports'
    # A non-exportable/invalid service fails the whole profile before import.
    Set-Content -LiteralPath $script:AkExportProfile -Value 'use_ak alpha private'
    Assert-Throws { Import-AkExportProfile } 'not exportable' 'non-exportable service did not fail closed'
    Assert-True (-not (Test-Path Env:TEST_AK_ALPHA)) 'non-exportable profile partially mutated the environment'

    # A visible login, location changes, edits to the allowlist, and expiry.
    Set-Content -LiteralPath $script:AkExportProfile -Value 'use_ak alpha beta'
    $script:LocationCalls = 0
    $ExecutionContext.InvokeCommand.LocationChangedAction = { $script:LocationCalls++ }
    Initialize-AkProfile
    Initialize-AkProfile
    $script:Reuse = $true
    $before = $calls.Count
    Import-AkExportProfile -LocationChange
    Assert-Equal $calls.Count $before 'unchanged location refresh decrypted the keys again'
    $script:Reuse = $false
    Assert-Equal $env:TEST_AK_ALPHA 'fake-alpha-value' 'startup did not import the allowlist'
    Set-Content -LiteralPath $script:AkExportProfile -Value 'use_ak beta'
    $values.beta = 'new-beta'
    $calls.Clear()
    Push-Location $work
    Assert-Equal $script:LocationCalls 1 'existing location hook was not preserved'
    Assert-Equal $calls.Count 1 'location refresh was missing or duplicated'
    Assert-True (-not (Test-Path Env:TEST_AK_ALPHA)) 'removed service remained exported'
    Assert-Equal $env:TEST_AK_BETA 'new-beta' 'directory change did not refresh the value'
    $script:SecondsLeft = 0
    Pop-Location
    Assert-True (-not (Test-Path Env:TEST_AK_BETA)) 'locked Debian session retained a key'
    $script:SecondsLeft = 600
    Import-AkExportProfile
    $script:Fail = $true
    Assert-Throws { Import-AkExportProfile } 'transport unavailable' 'transport failure ignored'
    Assert-True (-not (Test-Path Env:TEST_AK_BETA)) 'transport failure retained a key'
    $script:Fail = $false

    $envVars.beta = 'INVALID-NAME'
    Assert-Throws { Import-AkExportProfile } 'invalid or duplicate' 'invalid AK export name accepted'
    $envVars.beta = 'TEST_AK_BETA'
    $script:SecondsLeft = 1
    Import-AkExportProfile
    Assert-Equal $env:TEST_AK_BETA 'new-beta' 'short-lived key not imported'
    $script:SecondsLeft = 600
    Import-AkExportProfile
    [Threading.Thread]::Sleep(1300)
    Assert-Equal $env:TEST_AK_BETA 'new-beta' 'previous deadline cleared a refreshed key'

    $script:SecondsLeft = 1
    Import-AkExportProfile
    [Threading.Thread]::Sleep(1300)
    Assert-True (-not (Test-Path Env:TEST_AK_BETA)) 'expired key remained exported while stationary'
    & (Join-Path $PSHOME 'pwsh.exe') -NoProfile -NonInteractive -Command 'if (Test-Path Env:TEST_AK_BETA) { exit 1 }'
    Assert-Equal $LASTEXITCODE 0 'new child process inherited an expired key'
    Assert-Equal $env:TEST_AK_OTHER 'unchanged' 'unmanaged variable was modified'
    $ExecutionContext.InvokeCommand.LocationChangedAction = $null

    Write-Host 'PASS: PowerShell AK startup, directory changes, allowlist, lock and expiry'
} finally {
    foreach ($name in 'TEST_AK_ALPHA', 'TEST_AK_BETA', 'TEST_AK_MISSING', 'TEST_AK_OTHER', 'TEST_AK_RETIRED', 'TEST_AK_INHERITED') {
        Remove-Item "Env:$name" -ErrorAction SilentlyContinue
    }
    Remove-Item -LiteralPath $work -Recurse -Force -ErrorAction SilentlyContinue
}
