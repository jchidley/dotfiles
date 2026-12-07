#requires -Version 7.0

$ErrorActionPreference = 'Stop'

function Show-Usage {
    @'
Usage: clip1 [OPTIONS] [TEXT...]

Flatten multi-line text (clipboard by default, or piped stdin / arguments)
into a single line, print it, and update the clipboard.

Options:
  -n, --no-space, -NoSpace      Join broken lines with no space (for hard-wrapped URLs/paths)
  -c, --clipboard, -Clipboard   Force reading from the clipboard even when stdin is redirected
      --no-copy, -NoCopy        Print the cleaned line without updating the clipboard
  -h, --help, -Help             Show this help message
'@
}

function Invoke-WithClipboardRetry {
    param([Parameter(Mandatory)][scriptblock]$Operation)

    for ($attempt = 0; $attempt -lt 10; $attempt++) {
        try {
            return & $Operation
        } catch {
            if ($attempt -eq 9) { throw }
            Start-Sleep -Milliseconds 100
        }
    }
}

function ConvertTo-SingleLine {
    param(
        [string]$Text,
        [bool]$NoSpace
    )

    if ([string]::IsNullOrEmpty($Text)) {
        return ''
    }

    $separator = if ($NoSpace) { '' } else { ' ' }
    $rawLines = $Text -split "\r?\n"
    $lines = [System.Collections.Generic.List[string]]::new()

    foreach ($rawLine in $rawLines) {
        $trimmed = $rawLine.Trim(" `t`r")
        if ($trimmed.Length -gt 0) {
            $lines.Add($trimmed)
        }
    }

    $parts = [System.Collections.Generic.List[string]]::new()
    for ($i = 0; $i -lt $lines.Count; $i++) {
        $line = $lines[$i]
        if ($i -lt ($lines.Count - 1)) {
            $line = [regex]::Replace($line, '[ \t]+[\\`]$', '')
        }
        if ($line.Length -gt 0) {
            $parts.Add($line)
        }
    }

    return ($parts -join $separator)
}

$noSpace = $false
$forceClipboard = $false
$noCopy = $false
$positional = [System.Collections.Generic.List[string]]::new()
$parsingOptions = $true

foreach ($arg in $args) {
    $textArg = [string]$arg
    if ($parsingOptions) {
        switch -CaseSensitive ($textArg) {
            { $_ -in @('-n', '--no-space', '-NoSpace', '-nospace') } {
                $noSpace = $true
                continue
            }
            { $_ -in @('-c', '--clipboard', '-Clipboard', '-clipboard') } {
                $forceClipboard = $true
                continue
            }
            { $_ -in @('--no-copy', '-NoCopy', '-nocopy') } {
                $noCopy = $true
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
                    [Console]::Error.WriteLine("clip1: unknown option: $textArg (see --help)")
                    exit 1
                }
                $parsingOptions = $false
                $positional.Add($textArg)
            }
        }
    } else {
        $positional.Add($textArg)
    }
}

$raw = ''
if ($forceClipboard) {
    if ($positional.Count -gt 0) {
        [Console]::Error.WriteLine('clip1: --clipboard cannot be combined with positional text')
        exit 1
    }
    $clipValue = Invoke-WithClipboardRetry { Get-Clipboard -Raw -ErrorAction Stop }
    if ($null -ne $clipValue) { $raw = [string]$clipValue }
} elseif ($positional.Count -gt 0) {
    $raw = ($positional -join ' ')
} elseif ($MyInvocation.ExpectingInput) {
    $piped = @($input)
    $raw = ($piped | ForEach-Object { [string]$_ }) -join "`n"
} elseif ([Console]::IsInputRedirected) {
    $raw = [Console]::In.ReadToEnd()
} else {
    $clipValue = Invoke-WithClipboardRetry { Get-Clipboard -Raw -ErrorAction Stop }
    if ($null -ne $clipValue) { $raw = [string]$clipValue }
}

$cleaned = ConvertTo-SingleLine -Text $raw -NoSpace $noSpace
if ([string]::IsNullOrEmpty($cleaned)) {
    [Console]::Error.WriteLine('clip1: input is empty')
    exit 1
}

if (-not $noCopy) {
    Invoke-WithClipboardRetry { Set-Clipboard -Value $cleaned -ErrorAction Stop }
}

Write-Output $cleaned
exit 0
