#requires -Version 7.0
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

# Automation needs the environment above, but not prompts, navigation or a new cwd.
if (-not (Test-AkInteractiveStartup ([Environment]::GetCommandLineArgs()))) { return }

$cacheDir = "$env:LOCALAPPDATA\pwsh-cache\$($PSVersionTable.PSVersion.Major)"
if (-not (Test-Path $cacheDir)) { $null = New-Item -ItemType Directory -Path $cacheDir -Force }

function Get-CachedInit([string]$Name, [string[]]$Arguments) {
    $exe = Get-Command $Name -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
    if (-not $exe) { return }
    $binary = Get-Item -LiteralPath $exe.Source
    # Scoop updates the application behind the shim.
    $shim = [IO.Path]::ChangeExtension($binary.FullName, 'shim')
    if ((Test-Path -LiteralPath $shim) -and (Get-Content -Raw -LiteralPath $shim) -match '^path = "([^"]+)"') {
        $binary = Get-Item -LiteralPath $Matches[1] -ErrorAction Stop
    }
    $key = "# $($binary.FullName) $($binary.LastWriteTimeUtc.Ticks) $Arguments"
    $file = Join-Path $cacheDir "$Name.ps1"
    if ((Test-Path -LiteralPath $file) -and (Get-Content -LiteralPath $file -TotalCount 1) -ceq $key) {
        return $file
    }
    $content = & $exe.Source @Arguments | Out-String
    if ($LASTEXITCODE -ne 0 -or [string]::IsNullOrWhiteSpace($content)) {
        Write-Warning "Cannot initialise $Name"
        return
    }
    $temp = "$file.$PID.tmp"
    Set-Content -LiteralPath $temp -Value "$key`n$content" -ErrorAction Stop
    [IO.File]::Move($temp, $file, $true)
    return $file
}

$starshipInit = Get-CachedInit starship @('init', 'powershell', '--print-full-init')
if ($starshipInit) { . $starshipInit }
$zoxideInit = Get-CachedInit zoxide @('init', 'powershell')
if ($zoxideInit) { . $zoxideInit }

$scratchDir = "$env:USERPROFILE\tmp"
if (-not (Test-Path $scratchDir)) { $null = New-Item -ItemType Directory -Path $scratchDir -Force }
if ((Get-Location).ProviderPath -eq $env:USERPROFILE) {
    Set-Location $scratchDir
}

if ($Host.Name -eq 'ConsoleHost' -and -not [Console]::IsInputRedirected -and
    -not [Console]::IsOutputRedirected -and $env:TERM -ne 'dumb') {
    if ($Host.UI.SupportsVirtualTerminal -and (Get-Command Set-PSReadLineOption -ErrorAction SilentlyContinue)) {
        Set-PSReadLineOption -PredictionSource History -PredictionViewStyle ListView
    }
    if (Test-Path -LiteralPath "$env:USERPROFILE\ps_shell_hints") {
        Write-Host "get-content ~/ps_shell_hints"
    }
    Initialize-AkProfile
}
