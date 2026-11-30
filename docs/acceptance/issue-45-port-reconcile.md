# Owner acceptance: 45-port-reconcile

## Preconditions
Isolate the test Mac/NAS installations. Prepare recovery, free distinct address, disposable candidate and a test camera with historical footage. Abort if removal deletes recordings.

## Readings before
List every camera’s name, MAC, ID and pairing; record slot addresses, listener/service IDs, AI Key adoption, health, and exact playback sample.

## Steps
1. Play the historical sample.
2. Remove only the test camera by the supported non-erasing procedure.
3. Play the same historical interval.
4. Compare every other camera and pairing.
5. Add a Port on the reserved distinct address.
6. Read adoption and listener identity.
7. Configure a nonexistent image tag on the disposable candidate only.
8. Attempt candidate startup once.
9. Compare existing Mac and NAS deployments with both baselines.
10. Restore the test configuration.

## Readings after
Full inventory after each phase, historical playback, new Port address/identity, candidate failure and surviving service health.

## Pass/fail table
| Observation | Decision |
|---|---|
| Removal | Old recording plays; no surviving camera changed. |
| Addition | New distinct address adopted; existing identity not displaced. |
| Failed start | Candidate failed without altering healthy Mac/NAS deployment. |

## What this does not prove
Missing-image failure does not cover every failure or concurrent rollout.
