#requires -Version 7.0
[CmdletBinding()]
param(
    [ValidateSet('Status')]
    [string]$Mode = 'Status',
    [string]$BackupRoot = 'C:\WSL-Backups\Debian4\full'
)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

function Assert-RegularItem([string]$Path, [bool]$Directory) {
    $item = Get-Item -LiteralPath $Path -Force
    if ($item.PSIsContainer -ne $Directory -or ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
        throw "Not a regular unredirected $(if ($Directory) { 'directory' } else { 'file' }): $Path"
    }
    $item
}

# ConvertFrom-Json alone can silently replace duplicate keys. Refuse ambiguous
# records, including nested/case-only duplicates, before reading status fields.
function Assert-UniqueJsonKeys([System.Text.Json.JsonElement]$Element) {
    if ($Element.ValueKind -eq [System.Text.Json.JsonValueKind]::Object) {
        $keys = [Collections.Generic.HashSet[string]]::new([StringComparer]::OrdinalIgnoreCase)
        foreach ($property in $Element.EnumerateObject()) {
            if (-not $keys.Add($property.Name)) { throw 'Duplicate manifest key' }
            Assert-UniqueJsonKeys $property.Value
        }
    } elseif ($Element.ValueKind -eq [System.Text.Json.JsonValueKind]::Array) {
        foreach ($value in $Element.EnumerateArray()) { Assert-UniqueJsonKeys $value }
    }
}

function Read-StatusManifest([string]$Path) {
    $null = Assert-RegularItem $Path $false
    $json = Get-Content -LiteralPath $Path -Raw
    $document = [System.Text.Json.JsonDocument]::Parse($json)
    try {
        Assert-UniqueJsonKeys $document.RootElement
        $manifest = ConvertFrom-Json -InputObject $json -AsHashtable
        if ($manifest -isnot [Collections.IDictionary]) { throw 'Manifest must be a JSON object' }
        # PowerShell 7 converts ISO strings to DateTime. Preserve the JSON string
        # for exact timestamp validation and reporting without requiring 7.5's DateKind.
        $timestamp = $document.RootElement.GetProperty('completedUtc')
        if ($timestamp.ValueKind -ne [System.Text.Json.JsonValueKind]::String) {
            throw 'Invalid manifest completedUtc; expected a round-trip UTC timestamp'
        }
        $manifest.completedUtc = $timestamp.GetString()
    } finally { $document.Dispose() }
    if (($manifest.schemaVersion -isnot [long] -and $manifest.schemaVersion -isnot [int]) -or $manifest.schemaVersion -ne 3) {
        throw 'Expected manifest schemaVersion 3'
    }
    foreach ($field in @{
        distro = 'Debian4'
        format = 'wsl-full-tar.gz'
        archive = 'rootfs.tar.gz'
        captureMethod = 'exclusive-cold-vhdx-copy-then-wsl-export'
        sourceState = 'stopped'
    }.GetEnumerator()) {
        if ($manifest[$field.Key] -isnot [string] -or $manifest[$field.Key] -cne $field.Value) {
            throw "Invalid manifest $($field.Key); expected $($field.Value)"
        }
    }
    if (($manifest.bytes -isnot [long] -and $manifest.bytes -isnot [int]) -or $manifest.bytes -le 0) {
        throw 'Invalid manifest bytes; expected a positive integer'
    }
    $completed = [datetime]::MinValue
    if ($manifest.completedUtc -isnot [string] -or
        -not [datetime]::TryParseExact($manifest.completedUtc, 'o', [Globalization.CultureInfo]::InvariantCulture,
            [Globalization.DateTimeStyles]::RoundtripKind, [ref]$completed) -or $completed.Kind -ne [DateTimeKind]::Utc) {
        throw 'Invalid manifest completedUtc; expected a round-trip UTC timestamp'
    }
    foreach ($key in @('sha256', 'sourceVhdxSha256', 'coldCloneVhdxSha256BeforeRegistration')) {
        if ($manifest[$key] -isnot [string] -or $manifest[$key] -cnotmatch '^[a-f0-9]{64}$') {
            throw "Invalid manifest $key"
        }
    }
    if ($manifest.sourceVhdxSha256 -cne $manifest.coldCloneVhdxSha256BeforeRegistration) {
        throw 'Manifest cold-copy hashes disagree'
    }
    if ($manifest.exclusions -isnot [array] -or $manifest.exclusions.Count -ne 0 -or $manifest.restoreTested -isnot [bool]) {
        throw 'Invalid manifest exclusions or restoreTested'
    }
    $manifest
}

Write-Output 'Debian4 full-export status (read-only metadata)'
Write-Output 'No new checksum, archive-readability or recovery verification is performed; manifest restoreTested is not recovery assurance.'
if ($BackupRoot -notmatch '^[A-Za-z]:[\\/]') { throw 'BackupRoot must be a local Windows drive-letter path' }
$root = [IO.Path]::GetFullPath($BackupRoot)
$ancestor = $root
while ($ancestor) {
    $null = Assert-RegularItem $ancestor $true
    $ancestor = Split-Path -Parent $ancestor
}
Write-Output "backup_root=$root"
$issues = 0
$accepted = 0
foreach ($entry in @(Get-ChildItem -LiteralPath $root -Force | Sort-Object Name)) {
    try {
        # Retained cold-copy evidence is not an export generation. Do not enter it.
        if ($entry.Name -ceq 'capture-sources') {
            $null = Assert-RegularItem $entry.FullName $true
            Write-Output 'capture-sources: retained capture evidence; not inspected'
            continue
        }
        if ($entry.Name -like '*.partial') { throw 'Incomplete .partial generation retained; not accepted' }
        if ($entry.Name -cnotmatch '^[0-9]{8}T[0-9]{6}Z-[a-f0-9]{8}$') { throw 'Unexpected entry in export root' }
        $null = Assert-RegularItem $entry.FullName $true
        $manifest = Read-StatusManifest (Join-Path $entry.FullName 'manifest.json')
        # Only this fixed basename is ever resolved, never an arbitrary manifest path.
        $archive = Join-Path $entry.FullName 'rootfs.tar.gz'
        Write-Output "generation=$($entry.Name) completed_utc=$($manifest.completedUtc) manifest_bytes=$($manifest.bytes)"
        if (-not (Test-Path -LiteralPath $archive)) {
            Write-Output 'archive_exists=false metadata_match=false'
            throw 'Archive is missing'
        }
        $file = Assert-RegularItem $archive $false
        $matchesSize = $file.Length -eq $manifest.bytes
        Write-Output "archive_exists=true archive_bytes=$($file.Length) metadata_match=$($matchesSize.ToString().ToLowerInvariant())"
        if (-not $matchesSize) { throw 'Archive size does not match manifest bytes' }
        $accepted++
    } catch {
        $issues++
        Write-Output "REJECTED $($entry.Name): $($_.Exception.Message)"
    }
}
Write-Output "metadata_matched_generations=$accepted rejected_entries=$issues"
if ($issues -gt 0) { throw 'Full-export status has rejected or incomplete records; inspect the diagnostics above. No files were changed.' }
if ($accepted -eq 0) { throw 'No completed schema-3 full-export manifest found. No files were changed.' }
