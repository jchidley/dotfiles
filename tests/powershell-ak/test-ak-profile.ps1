#requires -Version 7.0
$ErrorActionPreference = 'Stop'

$testDir = if ($env:DOTFILES_TEST_DIR) { $env:DOTFILES_TEST_DIR } else { $PSScriptRoot }
$repoRoot = if ($env:DOTFILES_REPO_ROOT) {
    $env:DOTFILES_REPO_ROOT
} else {
    (Resolve-Path (Join-Path $testDir '..\..')).Path
}
$modulePath = Join-Path $repoRoot 'home\Documents\PowerShell\ak-profile.ps1'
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
    # A -File invocation should neither change directory nor initialize prompts.
    $oldHome = $env:USERPROFILE
    $oldLocal = $env:LOCALAPPDATA
    $profilePath = Join-Path (Split-Path $modulePath) 'Microsoft.PowerShell_profile.ps1'
    & {
        $env:USERPROFILE = $work
        $env:LOCALAPPDATA = $work
        Push-Location $work
        try {
            . $profilePath
            Assert-Equal (Get-Location).Path $work 'profile changed automation cwd'
            Assert-True (-not (Test-Path "$work/pwsh-cache")) 'profile ran interactive generators'
        } finally {
            Pop-Location
            $env:USERPROFILE = $oldHome
            $env:LOCALAPPDATA = $oldLocal
        }
    }
    . $modulePath

    Assert-True (Test-AkInteractiveStartup @('pwsh.exe')) 'ordinary console rejected'
    Assert-True (Test-AkInteractiveStartup @('pwsh.exe', '-NoExit', '-Command', 'setup', '-File')) 'Herdr pane rejected'
    Assert-True (Test-AkInteractiveStartup @('pwsh.exe', '-noe', '-c', 'setup')) 'abbreviated Herdr launch rejected'
    Assert-True (-not (Test-AkInteractiveStartup @('pwsh.exe', '.\task.ps1'))) 'implicit script accepted'
    Assert-True (-not (Test-AkInteractiveStartup @('pwsh.exe', '-NoLogo', 'C:\My Scripts\Task.PS1', '-NoExit'))) 'script arguments affected startup'
    Assert-True (Test-AkInteractiveStartup @('pwsh.exe', '-NoExit', '-Command', '.\setup.ps1')) 'interactive setup script rejected'
    foreach ($flag in '-NonInteractive', '-File', '-f', '-EncodedCommand', '-ec', '-Command', '-c') {
        Assert-True (-not (Test-AkInteractiveStartup @('pwsh.exe', $flag, '-NoExit'))) "automation accepted: $flag"
    }
    Assert-True (-not (Test-AkInteractiveStartup @('-NoExit', '-NonInteractive', '-Command'))) 'NonInteractive ignored'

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

    Set-Content -LiteralPath $script:AkVaultConfig -Value 'wsl_distro=Debian-Recovered'
    $unlocks = [System.Collections.Generic.List[string]]::new()
    $script:UnlockExit = 0
    function wsl.exe {
        $unlocks.Add(($args -join ' '))
        $global:LASTEXITCODE = $script:UnlockExit
    }
    Remove-Item Env:AK_PROFILE_REFRESH, Env:SSH_CONNECTION, Env:SSH_TTY -ErrorAction SilentlyContinue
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

    Remove-Item Env:TEST_AK_ALPHA -ErrorAction SilentlyContinue
    Set-Content -LiteralPath $script:AkExportProfile -Value @('use_ak alpha', 'export BAD=value')
    Assert-Throws { Import-AkExportProfile } 'Invalid ak export profile line' 'shell syntax in profile was accepted'
    Assert-True (-not (Test-Path Env:TEST_AK_ALPHA)) 'invalid profile partially mutated the environment'

    Assert-True (-not (Test-Path Env:TEST_AK_BETA)) 'invalid profile retained stale exports'
    Set-Content -LiteralPath $script:AkExportProfile -Value 'use_ak alpha private'
    Assert-Throws { Import-AkExportProfile } 'not exportable' 'non-exportable service did not fail closed'
    Assert-True (-not (Test-Path Env:TEST_AK_ALPHA)) 'non-exportable profile partially mutated the environment'

    Set-Content -LiteralPath $script:AkExportProfile -Value 'use_ak alpha beta'
    $script:LocationCalls = 0
    $ExecutionContext.InvokeCommand.LocationChangedAction = { $script:LocationCalls++ }
    $calls.Clear()
    $script:UnlockExit = 1
    $null = Initialize-AkProfile 3>&1
    Assert-Equal $calls.Count 0 'cancelled unlock still read the vault'
    Assert-True (-not (Test-Path Env:TEST_AK_BETA)) 'cancelled unlock retained a key'
    $script:UnlockExit = 0
    Initialize-AkProfile
    Assert-Equal $unlocks.Count 2 'startup did not check the shared credential window'
    Assert-True ($unlocks[1] -match '^-d Debian-Recovered --cd ~ --exec bash --noprofile --norc -ic .*credential-unlock$') 'incorrect interactive WSL launch'
    Assert-Equal $script:AkWslDistro 'Debian-Recovered' 'batch did not use the prompted distro'
    Assert-Equal $global:LASTEXITCODE 17 'startup clobbered the previous native exit code'
    $env:AK_PROFILE_REFRESH = '0'
    Remove-Item Env:TEST_AK_ALPHA
    Initialize-AkProfile
    Assert-Equal $env:TEST_AK_ALPHA 'fake-alpha-value' 'cached-only startup skipped import'
    Remove-Item Env:AK_PROFILE_REFRESH
    $env:SSH_CONNECTION = 'test'
    Initialize-AkProfile
    Remove-Item Env:SSH_CONNECTION
    Assert-Equal $unlocks.Count 2 'cached-only or SSH startup prompted'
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
    Assert-Equal $unlocks.Count 2 'location change prompted for GPG'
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
