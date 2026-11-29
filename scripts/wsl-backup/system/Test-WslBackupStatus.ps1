#requires -Version 7.0
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
. (Join-Path $PSScriptRoot '../tests/TestProcess.Common.ps1')
$tests = 0
function Assert-True([bool]$Condition, [string]$Message) {
    $script:tests++
    if (-not $Condition) { throw "ASSERTION FAILED: $Message" }
}
$work = Join-Path $env:TEMP ('wsl-export-status-test-' + [guid]::NewGuid().ToString('N'))
$root = Join-Path $work 'full'
$generation = Join-Path $root '20260909T170315Z-091d2190'
$manifestPath = Join-Path $generation 'manifest.json'
$archivePath = Join-Path $generation 'rootfs.tar.gz'
$scriptPath = Join-Path $PSScriptRoot 'Get-WslBackupStatus.ps1'
$null = New-Item -ItemType Directory -Path $work
function Get-FixtureFingerprint {
    # Ignore access times, but detect file/directory additions, deletion, content,
    # attributes and last-write changes caused by the status invocation.
    @(Get-Item -LiteralPath $work; Get-ChildItem -LiteralPath $work -Recurse -Force) |
        Sort-Object FullName | ForEach-Object {
            # Windows enumeration can return a parent's pre-child-creation
            # timestamp. Query current directory metadata, not that cached value;
            # keep asserting last-write times rather than ignoring them.
            if ($_.PSIsContainer) { $_.Refresh() }
            $hash = if (-not $_.PSIsContainer -and -not ($_.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
                (Get-FileHash -LiteralPath $_.FullName).Hash
            } else { '' }
            "$($_.FullName)|$($_.Attributes)|$($_.LastWriteTimeUtc.Ticks)|$hash"
        } | Out-String
}
function Invoke-StatusCase([string]$Name, [bool]$Success, [string]$Pattern, [string]$Mode = 'Status') {
    $before = Get-FixtureFingerprint
    $psi = [Diagnostics.ProcessStartInfo]::new((Get-Command pwsh.exe -CommandType Application | Select-Object -First 1).Source)
    foreach ($arg in @('-NoLogo', '-NoProfile', '-NonInteractive', '-File', $scriptPath, '-Mode', $Mode, '-BackupRoot', $root)) {
        $psi.ArgumentList.Add($arg)
    }
    $result = Invoke-BoundedTestProcess -StartInfo $psi -Name $Name -TimeoutMilliseconds 15000
    $casePassed = $false
    try {
        $after = Get-FixtureFingerprint
        if ($after -cne $before) {
            # Write diagnostics only after comparison, outside the checked tree.
            $evidence = Join-Path $env:TEMP ('wsl-status-fingerprint-' + [guid]::NewGuid().ToString('N'))
            $null = New-Item -ItemType Directory -Path $evidence
            [IO.File]::WriteAllText((Join-Path $evidence 'before.txt'), $before)
            [IO.File]::WriteAllText((Join-Path $evidence 'after.txt'), $after)
            $diff = Compare-Object ($before -split "`r?`n") ($after -split "`r?`n") | Out-String -Width 4096
            [IO.File]::WriteAllText((Join-Path $evidence 'diff.txt'), $diff)
            [IO.File]::WriteAllText((Join-Path $evidence 'child-output.txt'), $result.Text)
            [Console]::Error.WriteLine("status_fingerprint_difference name=$Name evidence=$evidence`n$diff")
        }
        Assert-True (($result.ExitCode -eq 0) -eq $Success) "$Name exit classification: $($result.Text)"
        Assert-True ($result.Text -match $Pattern) "$Name diagnostic: $($result.Text)"
        Assert-True ($after -ceq $before) "$Name status performs no fixture writes"
        $casePassed = $true
    } finally {
        if ($casePassed -and $result.LogDirectory) { Remove-Item -LiteralPath $result.LogDirectory -Recurse -Force }
    }
    $result.Text
}
function New-ValidManifest {
    [ordered]@{
        schemaVersion = 3
        format = 'wsl-full-tar.gz'
        distro = 'Debian4'
        captureMethod = 'exclusive-cold-vhdx-copy-then-wsl-export'
        captureCloneDistro = 'FullCapture-Debian4-091d2190'
        captureCloneVhdx = 'C:\fixture\capture-sources\ext4.vhdx'
        captureCloneVhdxBytesBeforeRegistration = 1024
        sourceVhdxSha256 = ('a' * 64)
        coldCloneVhdxSha256BeforeRegistration = ('a' * 64)
        completedUtc = '2026-09-09T17:03:15.0000000Z'
        archive = 'rootfs.tar.gz'
        bytes = 4
        sha256 = ('b' * 64)
        exclusions = @()
        sourceState = 'stopped'
        restoreTested = $false
        storage = @{ driveLetter = 'C'; volumeUniqueId = 'fixture'; diskUniqueId = 'fixture' }
    }
}
function Write-FixtureManifest($Manifest) {
    $Manifest | ConvertTo-Json -Depth 5 | Set-Content -LiteralPath $manifestPath -Encoding utf8NoBOM
}
$suitePassed = $false
try {
    # Guard the nonwrite assertion itself: refreshing directory metadata must
    # not hide real timestamp, content, attribute or entry changes.
    $probe = Join-Path $work 'fingerprint-probe'
    $probeFile = Join-Path $probe 'file'
    $null = New-Item -ItemType Directory -Path $probe
    try {
        [IO.File]::WriteAllText($probeFile, 'aaaa')
        $before = Get-FixtureFingerprint
        [IO.Directory]::SetLastWriteTimeUtc($probe, [datetime]::UtcNow.AddDays(-1))
        Assert-True ((Get-FixtureFingerprint) -cne $before) 'fingerprint detects directory last-write changes'
        $before = Get-FixtureFingerprint
        [IO.File]::SetLastWriteTimeUtc($probeFile, [datetime]::UtcNow.AddDays(-1))
        Assert-True ((Get-FixtureFingerprint) -cne $before) 'fingerprint detects file last-write changes'
        $before = Get-FixtureFingerprint
        $timestamp = [IO.File]::GetLastWriteTimeUtc($probeFile)
        [IO.File]::WriteAllText($probeFile, 'bbbb')
        [IO.File]::SetLastWriteTimeUtc($probeFile, $timestamp)
        Assert-True ((Get-FixtureFingerprint) -cne $before) 'fingerprint detects same-size content changes with preserved timestamp'
        $before = Get-FixtureFingerprint
        [IO.File]::SetAttributes($probeFile, [IO.FileAttributes]::ReadOnly)
        Assert-True ((Get-FixtureFingerprint) -cne $before) 'fingerprint detects attribute changes'
        [IO.File]::SetAttributes($probeFile, [IO.FileAttributes]::Normal)
        $before = Get-FixtureFingerprint
        $extra = Join-Path $probe 'extra'
        [IO.File]::WriteAllText($extra, 'entry')
        Assert-True ((Get-FixtureFingerprint) -cne $before) 'fingerprint detects added entries'
        $before = Get-FixtureFingerprint
        Remove-Item -LiteralPath $extra
        Assert-True ((Get-FixtureFingerprint) -cne $before) 'fingerprint detects deleted entries'
    } finally { Remove-Item -LiteralPath $probe -Recurse -Force }
    $null = Invoke-StatusCase 'missing root' $false 'Cannot find path'
    $null = New-Item -ItemType Directory -Path $root
    $null = Invoke-StatusCase 'empty root' $false 'No completed schema-3'
    $null = New-Item -ItemType Directory -Path $generation
    $null = Invoke-StatusCase 'missing manifest' $false 'manifest.json'
    Set-Content -LiteralPath $manifestPath -Value '{broken'
    $null = Invoke-StatusCase 'malformed JSON' $false 'REJECTED'
    foreach ($case in @(
        @{Name='schema'; Key='schemaVersion'; Value=2; Pattern='schemaVersion 3'},
        @{Name='string schema'; Key='schemaVersion'; Value='3'; Pattern='schemaVersion 3'},
        @{Name='distro'; Key='distro'; Value='Debian-Recovered'; Pattern='Invalid manifest distro'},
        @{Name='archive traversal'; Key='archive'; Value='..\rootfs.tar.gz'; Pattern='Invalid manifest archive'},
        @{Name='archive absolute path'; Key='archive'; Value='C:\rootfs.tar.gz'; Pattern='Invalid manifest archive'},
        @{Name='alternate stream'; Key='archive'; Value='rootfs.tar.gz:stream'; Pattern='Invalid manifest archive'},
        @{Name='array archive'; Key='archive'; Value=@('rootfs.tar.gz'); Pattern='Invalid manifest archive'},
        @{Name='format'; Key='format'; Value='old-format'; Pattern='Invalid manifest format'},
        @{Name='timestamp'; Key='completedUtc'; Value='not-a-date'; Pattern='completedUtc'},
        @{Name='null timestamp'; Key='completedUtc'; Value=$null; Pattern='completedUtc'},
        @{Name='short precision timestamp'; Key='completedUtc'; Value='2026-09-09T17:03:15Z'; Pattern='completedUtc'},
        @{Name='non UTC timestamp'; Key='completedUtc'; Value='2026-09-09T17:03:15.0000000+01:00'; Pattern='completedUtc'},
        @{Name='negative bytes'; Key='bytes'; Value=-1; Pattern='manifest bytes'},
        @{Name='fractional bytes'; Key='bytes'; Value=4.5; Pattern='manifest bytes'},
        @{Name='missing hash'; Key='sha256'; Value=$null; Pattern='manifest sha256'},
        @{Name='cold-copy mismatch'; Key='coldCloneVhdxSha256BeforeRegistration'; Value=('c' * 64); Pattern='hashes disagree'},
        @{Name='exclusions'; Key='exclusions'; Value=@('/home'); Pattern='exclusions'},
        @{Name='restore flag type'; Key='restoreTested'; Value='true'; Pattern='restoreTested'}
    )) {
        $manifest = New-ValidManifest
        $manifest[$case.Key] = $case.Value
        Write-FixtureManifest $manifest
        $null = Invoke-StatusCase $case.Name $false $case.Pattern
    }
    Write-FixtureManifest (New-ValidManifest)
    $json = Get-Content -LiteralPath $manifestPath -Raw
    Set-Content -LiteralPath $manifestPath -Value ($json -replace '"schemaVersion": 3', '"schemaVersion": 2, "schemaVersion": 3')
    $null = Invoke-StatusCase 'duplicate key' $false 'Duplicate manifest key'
    Write-FixtureManifest (New-ValidManifest)
    $null = Invoke-StatusCase 'missing archive' $false 'archive_exists=false'
    [IO.File]::WriteAllBytes($archivePath, [byte[]]@(1,2,3))
    $null = Invoke-StatusCase 'size mismatch' $false 'archive_bytes=3 metadata_match=false'
    [IO.File]::WriteAllBytes($archivePath, [byte[]]@(1,2,3,4))
    $text = Invoke-StatusCase 'valid metadata' $true 'archive_bytes=4 metadata_match=true'
    Assert-True ($text -match 'completed_utc=2026-09-09T17:03:15.0000000Z manifest_bytes=4') 'completed timestamp and expected exact bytes are reported'
    Assert-True ($text -match 'No new checksum, archive-readability or recovery verification') 'metadata does not imply hash or recovery verification'
    # Deliberately non-gzip bytes and a different same-size file still match
    # metadata; this proves that the script does not pretend to verify content.
    [IO.File]::WriteAllBytes($archivePath, [byte[]]@(9,8,7,6))
    $null = Invoke-StatusCase 'same-size content not verified' $true 'metadata_match=true'
    $partial = Join-Path $root '20260910T170315Z-091d2190.partial'
    $null = New-Item -ItemType Directory -Path $partial
    $null = Invoke-StatusCase 'partial alongside valid' $false 'Incomplete .partial'
    Remove-Item -LiteralPath $partial
    $capture = Join-Path $root 'capture-sources'
    $null = New-Item -ItemType Directory -Path $capture
    Set-Content -LiteralPath (Join-Path $capture 'retained-evidence') -Value 'not a generation'
    $null = Invoke-StatusCase 'capture evidence is not an export' $true 'not inspected'
    $unexpected = Join-Path $root 'unexpected'
    $null = New-Item -ItemType Directory -Path $unexpected
    $null = Invoke-StatusCase 'unexpected entry' $false 'Unexpected entry'
    Remove-Item -LiteralPath $unexpected
    # Junctions need no symlink privilege on Windows; never follow a redirected
    # generation even if it contains a valid manifest/archive.
    $junction = Join-Path $root '20260911T170315Z-091d2190'
    $null = New-Item -ItemType Junction -Path $junction -Target $generation
    $null = Invoke-StatusCase 'redirected generation' $false 'unredirected'
    [IO.Directory]::Delete($junction)
    foreach ($mode in @('Preflight','Create','Export','Validate','Recover','ValidateManifest','Cleanup')) {
        $null = Invoke-StatusCase "refuse $mode" $false 'ValidateSet|validation|does not belong' $mode
    }
    # Installer is tested only against fixture LOCALAPPDATA; retained older
    # files are preserved, not overwritten or silently removed.
    $oldLocalAppData = $env:LOCALAPPDATA
    try {
        $env:LOCALAPPDATA = Join-Path $work 'appdata'
        $installed = Join-Path $env:LOCALAPPDATA 'WSLBackup/system'
        $null = New-Item -ItemType Directory -Path $installed -Force
        $obsolete = Join-Path $installed 'Backup-WslSystem.ps1'
        Set-Content -LiteralPath $obsolete -Value 'retained legacy sentinel'
        $null = & (Join-Path $PSScriptRoot '../Install-Windows.ps1')
        Assert-True ((Get-FileHash -LiteralPath (Join-Path $installed 'Get-WslBackupStatus.ps1')).Hash -eq
            (Get-FileHash -LiteralPath $scriptPath).Hash) 'installer publishes exact status source'
        Assert-True ((Get-Content -LiteralPath $obsolete -Raw).Trim() -ceq 'retained legacy sentinel') 'installer leaves older capture file untouched'
        Assert-True (@(Get-ChildItem -LiteralPath $installed).Count -eq 2) 'installer copies no legacy helper or capture source'
    } finally { $env:LOCALAPPDATA = $oldLocalAppData }
    Write-Output "WslBackupStatus tests passed: $tests assertions"
    $suitePassed = $true
} finally {
    if ($suitePassed) {
        Remove-Item -LiteralPath $work -Recurse -Force
    } else {
        [Console]::Error.WriteLine("status_fixture_retained path=$work")
    }
}
