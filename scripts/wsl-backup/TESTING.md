# WSL home backup testing reference

This page defines the local test strategy. Tests run inside WSL through `scripts/wsl-backup/test-all`.

## Test lanes

```bash
bash scripts/wsl-backup/test-all fast
bash scripts/wsl-backup/test-all mutations scheduler # scheduler mutation suite
bash scripts/wsl-backup/test-all mutations           # all active mutation suites
# Require approval: integration uses sudo and can inspect production status.
bash scripts/wsl-backup/test-all integration
bash scripts/wsl-backup/test-all all
```

| Lane | Coverage | Production effects |
|---|---|---|
| `fast` | Bash syntax, ShellCheck, isolated Linux source measurement and scheduler/setup/CLI contracts | None |
| `mutations [scheduler]` | Targeted mutation trials for the Linux `scheduler` | None |
| `integration` | Disposable GPG/Restic password-command tests (`home/test-gpg-password-command.sh`), disposable recovery-password PTY tests, real disposable Restic repository, backup, retention, structural/full-data checks, staged restore, and read-only production status | Creates/removes `/var/tmp/restic-home-test.*` and `/var/tmp/restic-password-test.*`; production inspection is read-only |
| `all` | `fast`, `mutations`, then `integration` | Same as `integration` |

Use `fast` for ordinary behavior and lint. When protected scheduler code or its tests change, run `mutations scheduler` as well.

The setup tests use `WSL_BACKUP_DESTDIR` plus fake `sudo`, Restic, and SQLite adapters. The operator tests inject command paths through `WSL_BACKUP_HOME_COMMAND` and `WSL_BACKUP_SUDO`. These are test seams, not alternate production configuration interfaces.

## Stable contracts tested

- Setup never needs root when installing into a disposable `DESTDIR`.
- Ordinary setup installs Linux systemd units without enabling the timer.
- The Linux scheduler runs backup first, blocks later work after failure/deferral, and owns retention due state atomically.
- Operator commands forward exact home arguments and adapter failures propagate through `wsl-backup`.
- Duplicate notifications are suppressed for less than six hours and resume at the boundary.
- `home/test-gpg-password-command.sh` exercises `home/restic-home-password` with disposable path substitutions and the real root-to-jack identity transition (cached GPG succeeds; locked GPG fails without prompting or fallback).

`home/test.sh` additionally injects failed `du` and source/session `find` commands that still emit plausible output. Both direct retention and prune must fail before any Restic forget/prune call, create a persistent hold, and remain blocked after measurements recover until explicit clearance. The same suite covers missing/malformed baseline state, landmark/session loss, repository identity and latest-snapshot selection across one-off path groups.

## Source-measurement race regression

`bash scripts/wsl-backup/home/test-source-measurement.sh` is a non-root fast-lane fixture. It removes only the root guard from a disposable program copy, substitutes a private configuration and command adapters, and never invokes production Restic, sudo, credentials, or deployed state. Real GNU `du` measures sparse/hardlinked fixture files and emits missing-path diagnostics (including an embedded newline) after simulated traversal disappearance. The retained suite checks successful second/third full passes, rejection of plausible partial totals, three-attempt exhaustion, immediate permission/I/O/mixed/silent/unexpected-exit refusal, persistent holds and blocked direct retention/prune after recovery, unchanged baseline, strict file/session-count failures, missing source/landmarks, and baseline threshold enforcement after a retry. It simulates the enumeration/metadata race deterministically; it does not reproduce live SQLite timing or establish production health.

## Linux-scheduler evidence

`test-scheduler.sh` uses only a temporary Linux state directory, lock, fake fixed home command, and injected clock. Its 30 retained assertions prove backup-before-health-before-retention ordering, no later work after backup or status failure, exact daily retention boundaries, lock deferral propagation, strict state validation, atomic state replacement, overlap refusal, systemd service/timer shape, and absence of `wsl.exe`, PowerShell, or Scheduled Task execution from the Linux scheduler.

`test-scheduler-mutations.sh` makes one parser-valid disposable source copy per mutation and requires failure at its named retained assertion:

| Mutation | Retained assertion |
|---|---|
| Ignore backup failure | Backup failure propagates and blocks all later Linux-owned work |
| Run retention before its exact due boundary | Retention remains not due before its exact Linux-owned boundary |
| Accept an unknown state schema | Malformed scheduler state fails closed before backup |
| Ignore the coordinator lock | Overlap refusal runs no second Linux coordinator |
| Copy state non-atomically | Atomic scheduler state writes leave no temporary file |

The setup/CLI fixture additionally proves that setup installs the scheduler and systemd units under a disposable `DESTDIR`, never enables the timer, and rejects unknown options. No scheduler test invokes real Restic, systemd, WSL, Windows Task Scheduler, credentials, markers, or deployed state.
