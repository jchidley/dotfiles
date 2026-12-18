# WSL home backup

This directory owns the Linux-owned Restic home backup implementation and local operational records. Historical whole-distro export records are documented in [docs/DEBIAN4-BACKUP-CONTRACT.md](../../docs/DEBIAN4-BACKUP-CONTRACT.md).

Start with [`STATUS.md`](STATUS.md) for dated evidence and [`TASKS.md`](TASKS.md) for current incomplete work. Setup and operation examples below describe interfaces, not authorization to change an existing installation.

## Quick start

From the chezmoi source checkout inside WSL:

```bash
cd ~/.local/share/chezmoi
./scripts/wsl-backup/setup.sh
wsl-backup status
```

`setup.sh` is idempotent and non-destructive. It installs or updates the Linux Restic backup programs and Linux `systemd` scheduler units without enabling the timer or creating credentials, initializing a repository, or deleting snapshots.

## Everyday commands

Run the commands in this section inside WSL:

```bash
wsl-backup status
wsl-backup home snapshots
wsl-backup home backup
wsl-backup home check
```

Restore home data only into an empty ext4 staging directory:

```bash
wsl-backup home restore latest /var/tmp/restic-home-restore
```

## Components

| Path | Responsibility |
|---|---|
| [`home/`](home/README.md) | Frequent encrypted Restic snapshots, Linux-owned systemd scheduling, retention, checks, and staged restore |
| `setup.sh` | Non-destructive Linux installation of home backup programs, `wsl-backup`, and systemd units |
| `wsl-backup` | Installed operator command for home backup operations |

## Initialization boundary

A fresh machine needs a separately escrowed Restic password and explicit repository initialization. Setup intentionally stops before this security boundary. Follow [`home/README.md`](home/README.md#verify-the-enrolled-repository) and test the Bitwarden recovery value.

## Validation

Run the unified test command inside WSL:

```bash
bash scripts/wsl-backup/test-all fast               # ordinary behavior and lint, no mutations
bash scripts/wsl-backup/test-all mutations scheduler # scheduler mutation trials
# Require approval: integration uses sudo and can inspect production status.
WSL_BACKUP_ALLOW_INTEGRATION=1 bash scripts/wsl-backup/test-all integration
WSL_BACKUP_ALLOW_INTEGRATION=1 bash scripts/wsl-backup/test-all all                # fast, mutations, then integration
```

The fast lane does not modify production repositories. It covers isolated Linux source-measurement and scheduler/setup/CLI contracts, Bash syntax, and ShellCheck. The integration lane creates and removes a disposable Restic repository under `/var/tmp`; its production interaction is read-only status inspection.

See [`TESTING.md`](TESTING.md) for stable contracts and test details.

## Scheduling status

Linux-owned scheduler source defaults are `OnBootSec=2min`, `OnUnitActiveSec=2h`, and a 3-hour snapshot freshness limit (`MAX_SNAPSHOT_AGE_SECONDS=10800`). Backup runs before status and due retention; backup failure blocks both, so freshness is not independent monitoring. Locked/expired GPG-agent password-unlock failures are intentional. Sleep or a stopped distro provides no backup opportunities; Windows must not wake it to compensate. See [home scheduling](home/README.md#scheduling) for timer override/reset and credential behavior. Historical production state remains in `STATUS.md`; do not treat it as a live health check.

## Documentation ownership

- This README and [`home/README.md`](home/README.md): current commands and operational behaviour.
- [`STATUS.md`](STATUS.md): canonical local evidence, current limitations, and historical integration outcomes.
- [`TASKS.md`](TASKS.md): incomplete work only.
- [Backup contract](../../docs/DEBIAN4-BACKUP-CONTRACT.md): standing design, storage, and recovery acceptance boundaries.
- Source code and tests: implementation truth.
