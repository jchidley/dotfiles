# WSL backup component

## Commands

From WSL, run the smallest component test that covers the change. For a
subsystem-wide check, run `bash scripts/wsl-backup/test-all fast`. Run targeted
mutations when protected logic or its tests change, when test strength is
uncertain, or on request; don’t run every harness routinely. See
[test lanes](TESTING.md#test-lanes) for commands. Both `integration` and `all`
require user approval before opt-in: they use sudo and may read production status.

## OS ownership boundary

- Before changing scheduling, classify each operation by owning OS. If Linux
  can decide and execute it while running, keep both the decision and the
  schedule in Linux.
- Use Linux systemd services and timers for routine Restic backup, status,
  retention, checks, pruning decisions, due state, and serialization. Timers run
  only while the distro is up and may reconcile once on natural startup.
- Preserve `wsl --shutdown`: no Windows task, loop, or monitor may invoke
  `wsl.exe` to inspect, poll, schedule, or run routine Linux-owned work.
- Limit Windows integration to visible consent UI, AC-power state, temporary
  idle-sleep inhibition, and whole-distro export. A consented Windows action
  may enter WSL only for the exact approved fixed operation, never to poll.

## Production boundaries

- Tests must use disposable repositories, state directories, commands, and scheduler fixtures.
- Do not read or change real Scheduled Tasks, production Restic state, credentials, markers, or deployed files unless the user explicitly authorizes that production action.
- Preserve task definitions for rollback: disable legacy tasks before deleting them, and delete only after the replacement has passed its observation gate.
