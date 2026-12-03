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

## Readings after
Daily log: date/time and offset | host/revision | uptime/restarts | identity/settings | index count/sample | attempts per job | billing ledger | playback | failures/recovery | operator.

## Pass/fail table
| Observation | Decision |
|---|---|
| Recovery | Same identity/settings; expected rows and sample content retained; playback succeeds. |
| Job execution | No unexplained repeated execution or duplicate billing entry; counts alone insufficient. |
| Duration | 72 hours and seven days logged separately; gaps explicitly unresolved. |

## What this does not prove
A mock ledger cannot establish external billing outcomes. A sample cannot exclude every loss.

If the backup writer was killed during pg_dump, an owner-only
`.incomplete-index-*` staging file can remain in the backup directory.
It is not a restore point and retention deliberately ignores it. After
confirming no backup process or dump is still writing, inspect such files
privately and remove only confirmed abandoned staging files. Do not remove
a published dump or its manifest as part of staging cleanup.
