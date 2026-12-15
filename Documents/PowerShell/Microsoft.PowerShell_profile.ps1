#requires -Version 7.0
$cacheDir = "$env:LOCALAPPDATA\pwsh-cache\$($PSVersionTable.PSVersion.Major)"
if (-not (Test-Path $cacheDir)) { $null = New-Item -ItemType Directory -Path $cacheDir -Force }

function Add-PathOnce {
    param([string]$Dir, [switch]$First)
    if (-not $Dir -or -not (Test-Path -LiteralPath $Dir -PathType Container)) { return }
    $entries = @(if ($env:PATH) { $env:PATH -split ';' })
    if ($First) {
        $env:PATH = (@($Dir) + ($entries -ne $Dir)) -join ';'
    } elseif ($entries -notcontains $Dir) {
        $env:PATH = ($entries + $Dir) -join ';'
    }
}

Add-PathOnce "$env:USERPROFILE\.local\bin" -First

if (Get-Command hx -ErrorAction SilentlyContinue) {
    $env:VISUAL = 'hx'
    $env:EDITOR = 'hx'
}

function pimin {
    & pi -ne -ns -np -nc --no-themes --no-approve -e builtin:codemode --no-mcp --tools 'read,powershell,edit,write,codemode' @args
}

$script:AkVaultConfig = "$env:USERPROFILE\.config\ak\vault.conf"
$script:AkExportProfile = "$env:USERPROFILE\.envrc"
$script:AkWslDistro = $null
. (Join-Path $PSScriptRoot 'ak-profile.ps1')

if (Test-Path "$env:LOCALAPPDATA\Android\Sdk") {
    $env:ANDROID_HOME = "$env:LOCALAPPDATA\Android\Sdk"
    foreach ($jbr in @('C:\Program Files\Android\Android Studio\jbr', 'C:\Program Files\Android\Android Studio1\jbr')) {
        if (Test-Path $jbr) {
            $env:JAVA_HOME = $jbr
            break
        }
    }
    Add-PathOnce "$env:ANDROID_HOME\platform-tools"
    Add-PathOnce "$env:ANDROID_HOME\cmdline-tools\latest\bin"
    Add-PathOnce "$env:ANDROID_HOME\emulator"
}

$env:RIPGREP_CONFIG_PATH = "$env:USERPROFILE\.ripgreprc"

function Invoke-CachedInit([string]$Name, [scriptblock]$Generator) {
    $file = "$cacheDir\$Name.ps1"

    $needsRegen = $true
    if (Test-Path $file) {
        try {
            $item = Get-Item $file -ErrorAction Stop
            $needsRegen = ($item.Length -lt 20)
        } catch {
            $needsRegen = $true
        }
    }

    if ($needsRegen) {
        $content = & $Generator | Out-String
        if (-not [string]::IsNullOrWhiteSpace($content)) {
            Set-Content -Path $file -Value $content
        }
    }

    if (Test-Path $file) {
        . $file
    }
}

if (Get-Command starship -ErrorAction SilentlyContinue) {
    Invoke-CachedInit 'starship' { & starship init powershell --print-full-init }
}
if (Get-Command zoxide -ErrorAction SilentlyContinue) {
    Invoke-CachedInit 'zoxide' { zoxide init powershell }
}

$scratchDir = "$env:USERPROFILE\tmp"
if (-not (Test-Path $scratchDir)) { $null = New-Item -ItemType Directory -Path $scratchDir -Force }
if ((Get-Location).ProviderPath -eq $env:USERPROFILE) {
    Set-Location $scratchDir
}

if ($Host.Name -eq 'ConsoleHost' -and -not [Console]::IsInputRedirected -and
    -not [Console]::IsOutputRedirected -and $env:TERM -ne 'dumb' -and
    (Test-AkInteractiveStartup ([Environment]::GetCommandLineArgs()))) {
    if ($Host.UI.SupportsVirtualTerminal -and (Get-Command Set-PSReadLineOption -ErrorAction SilentlyContinue)) {
        Set-PSReadLineOption -PredictionSource History -PredictionViewStyle ListView
    }
    if (Test-Path -LiteralPath "$env:USERPROFILE\ps_shell_hints") {
        Write-Host "get-content ~/ps_shell_hints"
    }
    Initialize-AkProfile
}
