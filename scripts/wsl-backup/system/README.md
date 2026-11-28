# Debian4 complete-distro export

The selected system backup is an ordinary **complete-distro tar/gzip export**, in addition to incremental Restic backups of `/home/jack`. It includes home and the local Restic repository without custom exclusions. Restic encryption is an implementation property, not an additional owner requirement. See the [backup contract](../../../docs/DEBIAN4-BACKUP-CONTRACT.md) for scope, storage and recovery acceptance.

## Read-only status

After a reviewed deployment of `Get-WslBackupStatus.ps1`, run this in Windows
PowerShell **7** (no checkout required):

```powershell
& "$env:LOCALAPPDATA\WSLBackup\system\Get-WslBackupStatus.ps1" -Mode Status
```

The script reads `C:\WSL-Backups\Debian4\full` without invoking Linux,
`wsl.exe`, capture, tasks, or any write operation. `-BackupRoot` is an explicit
local Windows fixture/inspection override; distro identity remains Debian4.
Only `-Mode Status` is accepted. Success means at least one completed schema-3
generation has an existing regular `rootfs.tar.gz` whose exact byte length
matches its manifest, with no rejected entries. Output includes completion
time, expected/actual size and metadata-match results for each accepted record.
It does **not** recompute SHA-256, read archive contents, certify the complete
capture/storage manifest, or establish fresh recovery assurance. Historical
capture/recovery acceptance remains in the backup contract; the immutable
manifest's `restoreTested` flag is not a live recovery verdict.

Malformed/ambiguous JSON, wrong schema/distro/format, unsafe archive names,
invalid status metadata, redirected paths, missing archives, size mismatches,
unexpected root entries and retained `.partial` generations cause nonzero
status with diagnostics, even alongside valid generations. The known
`capture-sources` directory is identified as retained evidence and not entered.

Setup now selects this script in `/etc/wsl-backup/windows-system-script`;
`Install-Windows.ps1` copies only this status source and creates no tasks.
Existing installations are **not** updated by a source change. Preserve the
installed files and config before an approved deployment. The older installed
`Backup-WslSystem.ps1` may still have active capture modes: never invoke it or
treat it as the current interface. Installation leaves old files untouched
rather than deleting recovery/rollback material.

Inside WSL, `wsl-backup system Status` uses the configured Windows script.
`wsl-backup status` runs home status first and stops before Windows status if
home fails, including stale snapshots or locked GPG credentials. It does not
promise an independent Windows report after a home failure. Home scheduling
and intentional credential failures are unchanged.

## Current capture source candidates

- `Export-WslFullBackup.ps1`: Windows PowerShell 7 helper requiring an already-stopped source and reviewed storage identity. Holds an exclusive source-VHDX handle while copying it, registers the retained cold clone, and exports that clone using `wsl --export --format tar.gz`. Validates archive readability and records schema-3 size/hash metadata outside WSL. Never terminates or restarts the source automatically and does not itself prove recovery.
- `Test-WslFullExport.ps1`: builds a synthetic seed using Debian4, imports a fixture distro, exports it, imports the result and checks fixture content after boot. Retains both fixture registrations and generated files. It is not a real Debian4 restore or a Restic recovery test.

These are source candidates, not installed production orchestration. Running the test creates real WSL registrations and starts its restored fixture; it is not part of the side-effect-free fast lane. Production capture and isolated real restore require their own reviewed operations. The export destination must be internal Windows storage outside the source VHDX; the helper's drive-letter check alone does not verify disk identity.

## Preserved older implementations

`capture-offline-system` implements the superseded exclusion-aware design: archive an isolated read-only ext4 root, include `/var/lib/restic/home`, exclude plaintext home and staging contents. Its fixtures remain useful historical metadata/recovery evidence, but completing its production VHDX coordinator is no longer the selected work.

`Backup-WslSystem.ps1` retains the older combined external-Restic/root-freeze controller. Its Preflight/Create modes are disabled. Do not reactivate it.

## Validation and evidence

Run `bash scripts/wsl-backup/test-all fast` from the repository root in WSL.
The gate runs `system/Test-WslBackupStatus.ps1` immediately after
`system/Test-WslSystemBackup.ps1`, using its existing unchanged-source staging
to a unique local Windows TEMP directory and PowerShell 7 runner. This avoids
RemoteSigned restrictions on WSL UNC scripts without changing execution policy.
The status test uses only disposable roots and fixture LOCALAPPDATA, checks
status exit codes/diagnostics, exact UTC timestamp strings, byte matching, mode
refusal, ambiguous/redirected/partial-record rejection and unchanged fixture
contents/last-write metadata. It does not inspect production state.

Run `bash scripts/wsl-backup/tests/test-setup-and-cli.sh` from the repository
root for the isolated setup/config-selection test. The fast gate also covers
broader components and PowerShell lint; it does not run the full-export/import
fixture or prove production recovery.

See [STATUS](../STATUS.md) for dated evidence and [TASKS](../TASKS.md) for remaining work. Preserve existing archives, failed partials and recovery evidence; no cleanup or source retirement is implied by the new design.
