#requires -Version 7.0
# PowerShell 7 is the supported Windows shell for these dotfiles.

# # SSH Agent setup (run once as Administrator):
# Get-Service ssh-agent | Set-Service -StartupType Automatic
# Start-Service ssh-agent
# ssh-add $env:USERPROFILE/.ssh/id_ed25519

# --- Cache dir for shell init scripts ---
# Regenerate all caches: Remove-Item "$env:LOCALAPPDATA\pwsh-cache\*"
$cacheDir = "$env:LOCALAPPDATA\pwsh-cache\$($PSVersionTable.PSVersion.Major)"
if (-not (Test-Path $cacheDir)) { $null = New-Item -ItemType Directory -Path $cacheDir -Force }

# --- PATH helpers ---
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

# Git Bash unix tools (needed by pi's bash tool when launched from PowerShell)
Add-PathOnce "$env:USERPROFILE\scoop\apps\git\current\usr\bin"
Add-PathOnce "$env:USERPROFILE\scoop\apps\git\current\mingw64\bin"

# Preferred editor (Helix if installed)
if (Get-Command hx -ErrorAction SilentlyContinue) {
    $env:VISUAL = 'hx'
    $env:EDITOR = 'hx'
}

# --- Pi shortcut ---
function pimin {
    & pi -ne -ns -np -nc --no-themes --no-approve -e builtin:codemode --no-mcp --tools 'read,powershell,edit,write,codemode' @args
}

# API Keys Manager
# Only Debian's visible login unlocks the vault.
$script:AkVaultConfig = "$env:USERPROFILE\.config\ak\vault.conf"
$script:AkExportProfile = "$env:USERPROFILE\.envrc"
$script:AkWslDistro = $null
. (Join-Path $PSScriptRoot 'ak-profile.ps1')

# Android Studio / SDK (only if installed)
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

# Ripgrep config
$env:RIPGREP_CONFIG_PATH = "$env:USERPROFILE\.ripgreprc"

# Hints
Write-Host "get-content ~/ps_shell_hints"

# --- Shell integrations (cached) ---
# First run generates caches; regenerate: Remove-Item "$env:LOCALAPPDATA\pwsh-cache\*"

function Invoke-CachedInit([string]$Name, [scriptblock]$Generator) {
    $file = "$cacheDir\$Name.ps1"

    $needsRegen = $true
    if (Test-Path $file) {
        try {
            $item = Get-Item $file -ErrorAction Stop
            # Treat tiny files as broken/empty cache and regenerate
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

# Start top-level home shells in the scratch directory, preserving deliberate working directories.
$scratchDir = "$env:USERPROFILE\tmp"
if (-not (Test-Path $scratchDir)) { $null = New-Item -ItemType Directory -Path $scratchDir -Force }
if ((Get-Location).ProviderPath -eq $env:USERPROFILE) {
    Set-Location $scratchDir
}

# Refresh after the initial directory and other shell integrations are in place.
if ($Host.Name -eq 'ConsoleHost' -and -not [Console]::IsInputRedirected -and
    -not ([Environment]::GetCommandLineArgs() -match '^-(?:NonI\w*|File|f|Command|c|EncodedCommand|ec)$')) {
    if (-not [Console]::IsOutputRedirected -and $Host.UI.SupportsVirtualTerminal -and
        (Get-Command Set-PSReadLineOption -ErrorAction SilentlyContinue)) {
        Set-PSReadLineOption -PredictionSource History -PredictionViewStyle ListView
    }
    Initialize-AkProfile
}
