# WSL backup and recovery status

[Open tasks](TASKS.md) tracks remaining work. The [reconciliation plan](../../docs/DEBIAN4-PLAN.md) and [backup contract](../../docs/DEBIAN4-BACKUP-CONTRACT.md) define the approval and recovery boundaries.

## Backup maintenance validation — 29 November 2026

**The source-measurement retry and read-only Windows export status passed fixture validation. Neither was deployed as part of this work.** The tested snapshot combined the backup changes through `f10ae1f` with the test changes published in `069191b` and `4503f63`. The published backup scripts and fixtures were compared with that snapshot and matched.

| Check | Result |
|---|---|
| Ordinary fast suite | Passed, including setup/CLI, 107 source-measurement assertions, 55 consent assertions, and 125 Windows status assertions |
| Targeted consent mutations | All seven injected faults failed at their original named assertions |
| Shadow scheduling | 32 ordinary assertions passed; 38 passed with its six mutation trials enabled |
| PowerShell lint | PSScriptAnalyzer 1.25.0 reported no findings in 26 files |

Earlier consent trials hit a 30-second child-process deadline before reaching their expected assertions. The revised tests run each mutation against its relevant scenario and launch Windows fixtures from Windows temporary storage. The deadline is unchanged: a timeout is a test failure, not a successful mutation check. The pass does not establish that the intermittent slowdown can never recur. See [test lanes](TESTING.md#test-lanes) for the commands. Privileged integration was not run.

## Source measurement and retention

A failed source-size scan previously triggered a persistent retention hold. A file disappearing during traversal is consistent with the reported failure, but does not establish that the live source is healthy. The retry keeps the enrolled byte metric, discards partial totals, and retries only a missing-entry error. Other errors still fail immediately.

Neither the code change nor the passing tests cleared the hold, changed the enrolled baseline, or authorized pruning. Live hold state and source health were not rechecked during validation.

## Production maintenance verification — 7 November 2026

The recorded full repository data check passed. A bounded restore verified the selected files and passed the database integrity check. Two stale operation locks were removed after the corresponding processes were confirmed inactive. These checks are complete; they did not change snapshot history or clear the retention hold.

The restore was not a full-system recovery or a test with an independently supplied recovery password. Scheduled opportunities and expected deferrals while credentials were locked were observed; a fresh-boot trigger was not tested. An independent off-disk copy still requires an approved destination, enough capacity, and a maintenance window.

## Recovered-data reconciliation

Approved placement, duplicate cleanup, and archive verification are complete. Unique recovered material and conflicting original session records were preserved. Where records disagree, no version was chosen as authoritative. Candidate project integrations remain separate decisions for the owning projects. No database was restored to a live service.

Detailed recovery inventories and diagnostic logs are retained privately. The fixture results above qualify the tested source, not deployment or production recovery.
