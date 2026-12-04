# Owner acceptance: 24-recovery

## Preconditions
Use only an isolated disposable NAS and staging update. Restore the backup successfully on a spare target before fault injection. No production, paid calls or shared power circuit.

## Readings before
Record exact build, identity, settings digest, indexed row count plus sample keys/content digests, pairings, playback samples, and job IDs/execution counts/mock billing ledger. Define acceptable recovery limits before testing.

## Steps
1. Capture baseline readings.
2. Interrupt power to the isolated NAS during a test workload.
3. Recover via documented startup procedure.
4. Compare all readings with baseline.
5. Start a supported test update from a known version.
6. Interrupt that update at a recorded phase.
7. Run the documented recovery procedure.
8. Compare all readings again.
9. Run the 72-hour qualification window.
10. Run the seven-day pilot with one log entry each day.

### Stale-backup negative control (disposable system only)

1. Save a snapshot before submitting the fixture job.
2. Submit the job to a local counting model service, with no paid credentials.
3. Stop the worker after the service records the attempt.
4. Restore the earlier snapshot in isolation with the worker stopped.
5. Apply the [restore gate](../uninstall-restore.md#restore-into-isolation-first)
   using the independent service ledger.
6. Record whether the worker reconnected and the independent service’s attempt count for the fixture job. Score both against the table below.

A refusal to reconnect is a safe stop, not successful recovery. Record full
recovery separately, using a consistent state set that includes the attempt.

## Readings after
Daily log: date/time and offset | host/revision | uptime/restarts | identity/settings | index count/sample | attempts per job | billing ledger | playback | failures/recovery | operator.

For each observation window, take a storage baseline before the workload and
one reading per day for each persistent volume. Name each volume and record
its backing identity, measurement method and scope so the samples are comparable.
Measure allocated bytes (not index rows or apparent file length).

| Timestamp with offset | Volume ID / scope | Method | Allocated bytes | Change since previous sample (bytes/day) |
|---|---|---|---:|---:|
| Start of window | | | | N/A (baseline) |
| Daily reading | | | | |

For comparable consecutive readings, report the signed byte difference divided
by elapsed seconds and multiplied by 86,400. Mark missing readings or intervals
with monitoring gaps as `needs_evidence`, not zero growth. Start a new baseline
if the volume, scope or measurement method changes; do not compare across the
change. Report the two windows separately.

## Pass/fail table
| Observation | Decision |
|---|---|
| Recovery | Same identity/settings; expected rows and sample content retained; playback succeeds. |
| Stale-backup negative control | Pass only if the worker stayed disconnected and the service recorded exactly one attempt. A reconnect fails even if the count stayed at one. |
| Job execution | No unexplained repeated execution or duplicate billing entry; counts alone insufficient. |
| Duration | 72 hours and seven days logged separately; gaps explicitly unresolved. |

## What this does not prove
A mock ledger cannot establish external billing outcomes. A sample cannot exclude every loss.

## Search backup publication and recovery

Discover restore points by `search-<stamp>.json`. Its `dump` field names the
sibling file to copy or restore. Legacy backups use `search-<stamp>.dump`;
new backups use a private `.index-v2-<stamp>-<32 hex digits>.dump`. Include
hidden files when copying backups. Updated verify, readiness, maintenance
and prune readers accept both layouts; older tools that infer the dump name
from the manifest or glob only visible files are not compatible with v2.
Do not mix old and new **writers** in one directory.

The writer syncs the completed payload, staged manifest and directory before
publishing the manifest with one non-replacing hard link, then syncs the
directory again. Before the link there is no new restore point; after it
both files are complete. This requires local filesystem hard-link and
directory fsync support. Process-kill tests do not qualify hardware power loss.

An interrupted attempt may leave an unreferenced private payload or
`.incomplete-index-*` staging file. Retention does not guess whether it is
abandoned. With writers, restores and retention stopped, inventory every
manifest's exact dump reference before removing confirmed abandoned files;
never bulk-delete dotfiles. Unknown orphan legacy files still stop pruning
for manual review. No existing backup needs conversion.

For isolated AI Key image rollback with a settings change under the newer
version, use the [digest-pinned qualification](key-image-rollback.md).
A single-version fixture run does not satisfy this gate.
