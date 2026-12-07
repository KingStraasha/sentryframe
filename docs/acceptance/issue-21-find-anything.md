# Owner acceptance: 21-find-anything

For Protect 7.4.114 use the [version-specific run guide and witness worksheet](../planning/issue-21-find-anything-phase-4-home-run.md). The summary below is not sufficient to qualify an empty result.

## Preconditions
Use WP-A and an enrolled camera. Confirm that single-event retroactive processing is supported; a walk alone may not trigger multipleImages. Keep IDs private.

## Readings before
Camera, version, local offset, time, worker start, enrolment and retroactive.intake_traced / intake_ties / intake_trace_failed / refused_unindexed_camera; predeclare a distinctive object query.

## Steps
1. Walk through Flur carrying the chosen object.
2. Note the minute.
3. Identify the event and its end time on Flur’s timeline.
4. Wait 30 minutes after the event ends.
5. If necessary request supported single-event retroactive processing; never reindex the library.
6. Read counters and the private retroactive-intake record for that exact camera/event.
7. Read job status by jobId.
8. Filter Find Anything to Flur and today (event date across midnight).
9. Search for the chosen object.
10. Search for purple helicopter (known absent).
11. Start image search from the event thumbnail.
12. Repeat independently on two other enrolled cameras with their own filters.

## Readings after
Same counters and worker start; event ID, job state, received vs selected IDs by tracker/moment, persistence, query ranks and any automatic broadening.

## Pass/fail table
| Observation | Decision |
|---|---|
| No record/no counter change | No trace observed, not proof nothing arrived. Restart or trace failure makes attribution inconclusive. |
| refused / unindexed_camera | Check enrolment. |
| refused / invalid_payload | Validation failed. |
| refused / admission_failed | Check queue/admission. |
| duplicate | Original job reused; not another queue insertion. |
| queued then failed | Worker-stage failure. |
| Indexed but missing | Compare selected crop ID with native thumbnails. |
| Per-camera search | Pass only if object event top five, negative zero results, same event first in image search, and the returned text result plays the recorded passage. |
| Threshold broadened by the UI on an absence row | Inconclusive — the submitted threshold did not decide the row. Not a filter pass and not a filter failure; do not resubmit. |

## What this does not prove
Worker-wide counters cannot identify a camera. Records are last observations per key. This excludes indexKeyFrames and does not establish general quality.
