#requires -Version 7.0

$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false

$DefaultAgents = @('pi', 'agy', 'codex', 'claude')

function Show-Usage {
    @'
Usage: agentupdate [OPTIONS] [AGENT...]

Update installed agent CLIs (default: pi, agy, codex, claude).

Options:
      --no-extensions, -NoExtensions  Skip pi extensions (default runs `pi update --all`)
      --fail-fast, -FailFast          Stop after the first failed agent
  -h, --help, -Help                   Show this help message
'@
}

$includeExtensions = $true
$failFast = $false
$requestedAgents = [System.Collections.Generic.List[string]]::new()
$parsingOptions = $true

foreach ($arg in $args) {
    $textArg = [string]$arg
    if ($parsingOptions) {
        switch -CaseSensitive ($textArg) {
            { $_ -in @('--no-extensions', '-NoExtensions', '-noextensions') } {
                $includeExtensions = $false
                continue
            }
            { $_ -in @('--fail-fast', '-FailFast', '-failfast') } {
                $failFast = $true
                continue
            }
            { $_ -in @('-h', '--help', '-Help', '-help') } {
                Show-Usage
                exit 0
            }
            '--' {
                $parsingOptions = $false
                continue
            }
            default {
                if ($textArg.StartsWith('-')) {
                    [Console]::Error.WriteLine("agentupdate: unknown option: $textArg (see --help)")
                    exit 1
                }
                $parsingOptions = $false
                $requestedAgents.Add($textArg)
            }
        }
    } else {
        $requestedAgents.Add($textArg)
    }
}

$explicitMode = $requestedAgents.Count -gt 0
$targets = [System.Collections.Generic.List[string]]::new()

if ($explicitMode) {
    foreach ($agent in $requestedAgents) {
        if ($DefaultAgents -cnotcontains $agent) {
            [Console]::Error.WriteLine("agentupdate: unknown agent: $agent (expected one of: $($DefaultAgents -join ', '))")
            exit 1
        }
        if ($targets -cnotcontains $agent) {
            $targets.Add($agent)
        }
    }
} else {
    foreach ($agent in $DefaultAgents) {
        $targets.Add($agent)
    }
}

$results = [System.Collections.Generic.List[pscustomobject]]::new()
$failures = 0
$printedHeader = $false

for ($i = 0; $i -lt $targets.Count; $i++) {
    $agent = $targets[$i]
    $resolved = Get-Command -Name $agent -CommandType Application,ExternalScript,Function,Alias -ErrorAction SilentlyContinue | Select-Object -First 1

    if ($null -eq $resolved) {
        if ($explicitMode) {
            [Console]::Error.WriteLine("agentupdate: $agent not found on PATH")
            $results.Add([pscustomobject]@{ Agent = $agent; Status = 'missing (not found)' })
            $failures++
            if ($failFast) {
                for ($j = $i + 1; $j -lt $targets.Count; $j++) {
                    $results.Add([pscustomobject]@{ Agent = $targets[$j]; Status = 'not run' })
                }
                break
            }
        } else {
            [Console]::Error.WriteLine("agentupdate: $agent not found on PATH (skipping)")
            $results.Add([pscustomobject]@{ Agent = $agent; Status = 'skipped (not found)' })
        }
        continue
    }

    [string[]]$agentArgs = if ($agent -ceq 'pi' -and $includeExtensions) {
        @('update', '--all')
    } else {
        @('update')
    }

    if ($printedHeader) {
        Write-Output ''
    }
    $printedHeader = $true
    Write-Output "==> $agent $($agentArgs -join ' ')"

    $exitCode = 0
    $global:LASTEXITCODE = 0
    try {
        & $resolved @agentArgs
        $ok = $?
        if ($null -ne $global:LASTEXITCODE) {
            $exitCode = [int]$global:LASTEXITCODE
        } elseif (-not $ok) {
            $exitCode = 1
        }
    } catch {
        [Console]::Error.WriteLine("agentupdate: $agent failed: $($_.Exception.Message)")
        $exitCode = 1
    }

    if ($exitCode -eq 0) {
        $results.Add([pscustomobject]@{ Agent = $agent; Status = 'ok' })
    } else {
        $results.Add([pscustomobject]@{ Agent = $agent; Status = "failed (exit $exitCode)" })
        $failures++
        if ($failFast) {
            for ($j = $i + 1; $j -lt $targets.Count; $j++) {
                $results.Add([pscustomobject]@{ Agent = $targets[$j]; Status = 'not run' })
            }
            break
        }
    }
}

if ($printedHeader) {
    Write-Output ''
}
Write-Output 'Summary:'
foreach ($entry in $results) {
    Write-Output ("  {0,-8}{1}" -f $entry.Agent, $entry.Status)
}

if ($failures -gt 0) {
    exit 1
}
exit 0
