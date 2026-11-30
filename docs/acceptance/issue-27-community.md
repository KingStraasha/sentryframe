# Owner acceptance: 27-community

## Preconditions
For each outside tester: isolated supported test system, recovery backup and test camera; no developer access. Do not post identifiers or media.

## Readings before
Tester alias, OS/architecture, runtime, camera family, starting version, backup method, expected caption event.

## Steps
1. Install the published alpha following its installation guide.
2. Update by the documented path.
3. Restore from the test backup.
4. Trigger a caption on the test camera.
5. Read the saved description for that event in Protect.
6. Submit the repository compatibility report form with versions, outcomes and blockers.

## Readings after
Record install/update/restore versions, recovery outcome, persisted caption readback and public report URL per independent installation.

## Pass/fail table
| Observation | Decision |
|---|---|
| Per tester | Pass only with complete install, update, restore and native caption readback. |
| Community gate | Two independent completed installations; blocked/not run reports do not count as passes. |

## What this does not prove
A report template or one installation does not establish release readiness.
