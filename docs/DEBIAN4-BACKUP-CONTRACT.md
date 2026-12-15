# Debian4 backup and recovery contract

## Agreed design — 9 September 2026

Use two complementary backups:

- **Incremental home backup:** Restic snapshots of `/home/jack`, retaining file history and efficient recovery of accidental changes or deletions.
- **Complete-distro export:** an ordinary full-system tar/gzip produced by `wsl --export`, in addition to the home backup. It includes home, the local Restic repository and other root-filesystem contents without custom exclusions.

The owner selected this combination for efficiency and security considerations. Restic encrypts its repositories as part of how it works; encryption is not an independently requested requirement or the reason for choosing this backup layout. No additional system-archive encryption or new key-management scheme is required. Existing Restic credentials still need to be preserved because Restic requires them to recover its snapshots.

The full export intentionally includes plaintext home and may include credentials, temporary files, staged restores and duplicated home history. This is accepted scope, not an exclusion bug. The owner relies on physical security for storage; the archive must nevertheless be treated as sensitive and must not be published or logged by content. An unencrypted VHDX is not a security boundary either.

## Storage and capture

The primary full export belongs on the Windows internal drive, outside Debian4's VHDX, including through aliases. External copying is separate replication; optional Debian4 replication remains undecided and is not a prerequisite for internal export/recovery work. Storage on the same physical drive protects against logical loss, not failure or loss of that drive.

Capture requires an approved maintenance window and a stopped source distro. Do not automatically terminate Debian4 or wake it for routine polling. The source must remain stopped after capture for archive verification and recovery preparation.

Production full-distro capture requires an approved maintenance window, a stopped source distro, and verified internal Windows storage outside Debian4's VHDX (selected production destination: `C:\WSL-Backups\Debian4\full` on the C: NVMe boot/system disk, outside `C:\WSL\Debian4\ext4.vhdx`). Do not automatically terminate Debian4 or wake it for routine polling. The source must remain stopped after capture for archive verification and recovery preparation.

Capture must copy the stopped source `ext4.vhdx` with exclusive read access to a retained cold VHDX while hashing both sides, keep the source handle open through publication, register only the cold copy under a fresh `FullCapture-*` name, run unfiltered `wsl --export --format tar.gz`, validate gzip and a full archive listing without logging names, and record pre-registration source/clone SHA-256 hashes and archive size/SHA-256 in a schema-3 manifest. Failed partial directories (`.partial`), cold clones, and accepted archives are never cleaned up automatically.

## Home history and scheduling

Existing Linux-owned Restic home backups, systemd scheduling, operation locks and deletion holds remain unchanged. A full export does not replace incremental history, and the latest Restic snapshot can predate the export. Do not claim a single atomic snapshot spanning both operations.

The existing GPG-backed Restic password provider and independent Bitwarden recovery route remain necessary implementation details, not a request for additional encryption. No new key, AK service, Windows password process or automated Bitwarden access is needed.

Do not add Windows scheduling or polling of routine Linux-owned work. Backup cadence, deployment, retention and cleanup are not changed by this design decision.

## Recovery acceptance

1. Verify the full archive's manifest, size and checksum.
2. Import it into a new disposable destination, without replacing an existing distro.
3. Keep the original Debian4 stopped, import under a unique recovery name and location, and observe the restored services and schedules during a normal first boot.
4. Verify actual system/home content and relevant Linux ownership, modes, links and metadata after import and boot.
5. Separately verify that retained Restic history can be authenticated and restored with the independently recoverable password. Direct full-system recovery does not require reconstructing home from Restic first.
6. Preserve original distros and recovery evidence until the real recovery and reconciliation gates pass; retirement requires separate approval.

## Completed production checkpoint — 9 September 2026

Production generation `20260909T170315Z-091d2190` passed schema-3, SHA-256, gzip, and full archive listing checks (`restoreTested=false` in the immutable manifest; recovery acceptance was verified separately). Normal boot of an isolated recovery import verified system/home landmarks and scheduler state; private entry of the independently recovered password authenticated the 106-snapshot repository, passed `check --read-data` across all 296 packs, and verified a staged snapshot restore (ACL/user-xattr/capability examples were not compared because no retained source examples were available). Temporary recovery artifacts and clones were removed after explicit closeout approval; the accepted archive and manifest remain retained.

This document records the owner's selected design and completed production capture/recovery assurance. Dated evidence belongs in [scripts/wsl-backup/STATUS.md](../scripts/wsl-backup/STATUS.md); outstanding work belongs in [scripts/wsl-backup/TASKS.md](../scripts/wsl-backup/TASKS.md).
