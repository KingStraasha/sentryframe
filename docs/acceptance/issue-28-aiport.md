# Owner acceptance: 28-aiport

## Preconditions
Use a disposable isolated setup with a paired AI Port/Key and a non-dispatching test alarm. Plan two separate camera paths: G3 and ONVIF. Record missing test hardware as **not run** and missing build support as **unsupported**; neither is a pass. Record whether each test camera uses Ethernet or Wi-Fi and how it is powered. The outage must interrupt only its network link, not its power or another camera. If this is not possible, mark the link-loss test not run.

Check the [compatibility matrix](../evidence/aiport-compatibility-matrix.md) for the tested build. If ONVIF ingest or recording association is unsupported, mark that camera path unsupported, not passed. A standalone RTSP decoder test is not a substitute.

## Readings before
IDs, pairing, firmware, timelines, supported PTZ axes, recording mode, clock offset and playable interval.

## Steps
1. Interrupt only the selected test camera’s network link (for Wi-Fi, isolate its dedicated test access point’s uplink; for Ethernet, preserve camera power, including PoE).
2. Wait 60 seconds.
3. Restore the same link and record actual outage bounds.
4. Play footage across both sides of the outage.
5. Exercise each supported PTZ axis.
6. Generate a controlled AI Port event.
7. Find it on its original camera timeline.
8. Read the associated test alarm.
9. Read its stored AI Key description.
10. Find the same event by search.
11. Perform a night detection run.
12. Present one known negative such as a moving curtain.
13. Record steps 1–12 separately for the G3 and the ONVIF camera, testing each available, supported path.
14. Restore test alarm settings.

## Readings after
IDs and pairing, playable interval boundaries, unexplained gap, day/night labels, alarm, description, search identity, negative outcome.

## Pass/fail table
| Observation | Decision |
|---|---|
| Reconnect | Same identity, no playback gap beyond measured outage. |
| PTZ | Supported axes work; unsupported N/A. |
| Chain | Same event on original timeline, in alarm, stored description and search. |
| Night and negative | Expected night label and no false target alarm. |

## What this does not prove
Two models do not establish blanket ONVIF or overload qualification.
