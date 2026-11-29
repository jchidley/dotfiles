# WSL backup and recovery tasks

[Status](STATUS.md) records completed work, including the repository data check, bounded restore, and [fixture validation](STATUS.md#backup-maintenance-validation--29-november-2026). Those checks are not pending tasks.

## Backup maintenance follow-up

1. With explicit deployment approval, install the reviewed Linux source-measurement and Windows status changes using the maintained procedures. Verify the installed versions against the reviewed source. If that source changes, rerun the [affected tests](TESTING.md#test-lanes).
2. Validate source measurement against the existing enrolled baseline. Do not re-enroll the baseline to make validation pass. A successful measurement, backup, or restore does not clear a persistent retention hold. Hold clearance and snapshot-deleting operations require separate authorization.
3. Test recovery with an independently supplied password. The owner must enter it manually; do not retrieve it automatically, log it, or store it for the test.
4. Obtain approval for an independent off-disk destination and confirm capacity and a maintenance window before creating a new cold copy. The previously accepted export is not evidence of a new off-disk copy.
5. Choose the notification destination and decide how expected locked-credential deferrals should be reported before enabling notifications.
6. Verify scheduling after a fresh boot in an approved maintenance window. The observed periodic runs did not test that trigger.

## Preservation boundaries

- Preserve unique recovered material, conflicting originals, and the private evidence that records their disposition. Do not choose a preferred version, flatten variants, or infer duplicates from names.
- Do not execute recovered content or replay superseded recovery handoffs. Project integrations and production database restoration belong to the owning projects.
- The [backup contract](../../docs/DEBIAN4-BACKUP-CONTRACT.md) governs recovery constraints. Publishing source does not authorize deployment, production access, destructive maintenance, or a new backup destination.
