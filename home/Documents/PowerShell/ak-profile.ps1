#requires -Version 7.0

function Test-AkInteractiveStartup([string[]]$Arguments) {
    $noExit = $false
    foreach ($arg in $Arguments) {
        if ($arg -match '^-(NonI\w*|File|f|EncodedCommand|e|ec|enc)$') { return $false }
        if ($arg -match '^-(Command|c)$') { return $noExit }
        if ($arg -match '^-(NoExit|noe)$') { $noExit = $true }
    }
    return $true
}

function Initialize-AkVault {
    if ($script:AkWslDistro) { return }
    if (-not (Test-Path $script:AkVaultConfig)) {
        throw "ak vault config not found: $script:AkVaultConfig"
    }

    $entries = @(Get-Content $script:AkVaultConfig | Where-Object { $_ -match '^wsl_distro=' })
    if ($entries.Count -ne 1) {
        throw "Expected exactly one wsl_distro entry in $script:AkVaultConfig"
    }

    $distro = ($entries[0] -replace '^wsl_distro=', '').Trim()
    if ($distro -notmatch '^[A-Za-z0-9._-]+$') {
        throw "Invalid wsl_distro in $script:AkVaultConfig"
    }
    $script:AkWslDistro = $distro
}

function Invoke-AkCredentialUnlock {
    $unlock = 'export PATH="$HOME/.local/bin:$PATH"; source ~/.local/lib/credential-agent.sh && source ~/.local/lib/credential-login.sh && credential-unlock'
    & wsl.exe -d $script:AkWslDistro --cd '~' --exec bash --noprofile --norc -ic $unlock
    if ($LASTEXITCODE -ne 0) { throw 'WSL credential unlock failed' }
}

function Get-AkProfileBatch {
    param(
        [ValidatePattern('^[A-Za-z0-9._-]+$')][string[]]$Services,
        [ValidatePattern('^(?:[a-f0-9]{64}|-)$')][string]$Previous = '-'
    )
    $bash = @'
set -euo pipefail
cd "$HOME"
export AK_INTERACTIVE_UNLOCK=0 AK_DIR="$HOME/git/ak"
ak="$AK_DIR/bin/ak"
services=(@SERVICES@)
record="${XDG_RUNTIME_DIR:-$HOME/.ssh}/credential-session"
remaining() {
    local boot deadline pid start up rest
    [[ -r $record ]] && read -r boot deadline pid start <"$record" || return 1
    [[ $boot == "$(</proc/sys/kernel/random/boot_id)" && $deadline =~ ^[0-9]+$ &&
       $pid =~ ^[0-9]+$ && -r /proc/$pid/stat &&
       $start == "$(awk '{print $22}' "/proc/$pid/stat")" ]] || return 1
    read -r up rest </proc/uptime
    local seconds=$((deadline - ${up%%.*} - 1))
    (( seconds > 0 )) || return 1
    printf '%d' "$seconds"
}
stamp() {
    {
        printf '%s\n' "$WSL_DISTRO_NAME" "${services[@]}"
        cat "$record"
        for service in "${services[@]}"; do
            stat -c '%n %i %z' "$AK_DIR/services/$service.yaml" "$AK_DIR/secrets/$service.gpg" || return 1
        done
    } | sha256sum | cut -d' ' -f1
}
ttl=$(remaining) || ttl=0
fingerprint=-
if (( ttl > 0 )); then
    fingerprint=$(stamp 2>/dev/null) || fingerprint=-
    if [[ $fingerprint != - && $fingerprint == '@PREVIOUS@' ]]; then
        printf 'unchanged'
        exit 0
    fi
fi
printf '%s\0' "$fingerprint"
for service in "${services[@]}"; do
    name=$("$ak" env-var "$service") || exit 2
    value=
    if (( ttl > 0 )); then value=$("$ak" get "$service" 2>/dev/null) || value=; fi
    printf '%s\0%s\0' "$name" "$value"
done
remaining || printf '0'
'@
    $bash = $bash.Replace('@SERVICES@', ($Services -join ' ')).Replace('@PREVIOUS@', $Previous)
    $result = & "$HOME/git/agent-skills/skills/windows-env/Invoke-WslExec.ps1" `
        -Distribution $script:AkWslDistro -Script $bash -Capture
    if ($result.exitCode -ne 0) { throw 'AK profile unavailable or service not exportable' }
    $result.stdout
}

function Initialize-AkProfileEnvironment {
    if ('AkProfileEnvironment' -as [type]) { return }
    Add-Type -TypeDefinition @'
using System;
using System.Collections;
using System.Text.RegularExpressions;
using System.Threading;

public static class AkProfileEnvironment
{
    private const string Marker = "AK_PROFILE_VARS";
    private static readonly object Gate = new object();
    private static Timer timer;
    private static long deadline;

    public static bool IsActive {
        get { lock (Gate) return timer != null && Environment.TickCount64 < deadline; }
    }

    public static void Clear() {
        lock (Gate) ClearLocked();
    }

    private static void ClearLocked() {
        timer?.Dispose();
        timer = null;
        deadline = 0;
        foreach (string name in (Environment.GetEnvironmentVariable(Marker) ?? "").Split(','))
            if (Regex.IsMatch(name, @"\A[A-Za-z_][A-Za-z0-9_]*\z"))
                Environment.SetEnvironmentVariable(name, null);
        Environment.SetEnvironmentVariable(Marker, null);
    }

    public static void Set(Hashtable values, long expiresAt) {
        lock (Gate) {
            ClearLocked();
            if (expiresAt <= Environment.TickCount64) return;
            var names = new string[values.Count];
            values.Keys.CopyTo(names, 0);
            Environment.SetEnvironmentVariable(Marker, string.Join(",", names));
            foreach (string name in names) {
                var value = (string)values[name];
                Environment.SetEnvironmentVariable(name, string.IsNullOrEmpty(value) ? null : value);
            }

            long remaining = expiresAt - Environment.TickCount64;
            if (remaining <= 0) {
                ClearLocked();
                return;
            }
            deadline = expiresAt;
            Timer next = null;
            next = new Timer(_ => {
                lock (Gate) {
                    if (ReferenceEquals(timer, next)) ClearLocked();
                }
            }, null, Timeout.Infinite, Timeout.Infinite);
            timer = next;
            next.Change(remaining, Timeout.Infinite);
        }
    }
}
'@
}

function Clear-AkProfile {
    [AkProfileEnvironment]::Clear()
}

function Import-AkExportProfile {
    param([switch]$LocationChange, [switch]$RefreshGpg)
    $previousExit = $global:LASTEXITCODE
    $ErrorActionPreference = 'Stop'
    Initialize-AkProfileEnvironment
    try {
        if (-not (Test-Path -LiteralPath $script:AkExportProfile)) { Clear-AkProfile; return }
        $services = [System.Collections.Generic.List[string]]::new()
        $unset = @()
        foreach ($rawLine in Get-Content -LiteralPath $script:AkExportProfile) {
            $line = $rawLine.Trim()
            if (-not $line -or $line.StartsWith('#')) { continue }
            if ($line -cmatch '^unset(?:\s+[A-Za-z_][A-Za-z0-9_]*)+$') {
                $unset += ($line -split '\s+' | Select-Object -Skip 1)
                continue
            }
            if ($line -cnotmatch '^use_ak(?:\s+[A-Za-z0-9._-]+)+$') {
                throw 'Invalid ak export profile line'
            }
            foreach ($service in ($line -split '\s+' | Select-Object -Skip 1)) {
                if (-not $services.Contains($service)) { $services.Add($service) }
            }
        }
        foreach ($name in $unset) { Remove-Item -LiteralPath "Env:$name" -ErrorAction SilentlyContinue }
        if (-not $services.Count) { Clear-AkProfile; return }

        $script:AkWslDistro = $null
        Initialize-AkVault
        if ($RefreshGpg) {
            Clear-AkProfile
            Invoke-AkCredentialUnlock
        }

        $previous = '-'
        if ($LocationChange -and [AkProfileEnvironment]::IsActive -and $script:AkStamp) {
            $previous = $script:AkStamp
        }
        $started = [Environment]::TickCount64
        $batch = Get-AkProfileBatch -Services $services -Previous $previous
        if ($previous -ne '-' -and $batch -ceq 'unchanged') { return }
        Clear-AkProfile
        $fields = $batch -split "`0"
        if ($fields.Count -ne (2 * $services.Count + 2) -or $fields[-1] -notmatch '^[0-9]+$' -or
            $fields[0] -cnotmatch '^(?:[a-f0-9]{64}|-)$') {
            throw 'Invalid AK profile response'
        }
        $resolved = @{}
        $missing = @()
        for ($i = 0; $i -lt $services.Count; $i++) {
            $name = $fields[2 * $i + 1]
            if ($name -cnotmatch '^[A-Za-z_][A-Za-z0-9_]*$' -or $resolved.ContainsKey($name)) {
                throw 'Invalid or duplicate AK export name'
            }
            $resolved[$name] = $fields[2 * $i + 2]
            if (-not $resolved[$name]) { $missing += $services[$i] }
        }
        $deadline = $started + [long]$fields[-1] * 1000
        if ($deadline -le [Environment]::TickCount64) { return }
        $script:AkStamp = if ($missing.Count) { '-' } else { $fields[0] }
        [AkProfileEnvironment]::Set($resolved, $deadline)
        if ($missing.Count) { Write-Warning "ak export profile skipped unavailable services: $($missing -join ', ')" }
    } catch {
        Clear-AkProfile
        throw
    } finally {
        $global:LASTEXITCODE = $previousExit
    }
}

function Invoke-AkRefresh {
    param([switch]$LocationChange, [switch]$RefreshGpg)
    try { Import-AkExportProfile -LocationChange:$LocationChange -RefreshGpg:$RefreshGpg }
    catch { Write-Warning 'AK refresh failed. Check ~/.envrc and the nominated WSL vault. Retry with Import-AkExportProfile -RefreshGpg.' }
}

function Initialize-AkProfile {
    if (-not $script:AkLocationHandler) {
        $script:AkLocationHandler = [System.EventHandler[System.Management.Automation.LocationChangedEventArgs]]{
            Invoke-AkRefresh -LocationChange
        }
        $ExecutionContext.InvokeCommand.LocationChangedAction = [Delegate]::Combine(
            $ExecutionContext.InvokeCommand.LocationChangedAction, $script:AkLocationHandler)
    }
    $refresh = $env:AK_PROFILE_REFRESH -ne '0' -and -not $env:SSH_CONNECTION -and -not $env:SSH_TTY
    Invoke-AkRefresh -RefreshGpg:$refresh
}
