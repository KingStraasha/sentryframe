# Owner acceptance: 28-aiport

## Preconditions
Use a disposable isolated setup, G3 and supported ONVIF camera, paired AI Port/Key, safe cable access and non-dispatching test alarm.

## Readings before
IDs, pairing, firmware, timelines, supported PTZ axes, recording mode, clock offset and playable interval.

## Steps
1. Disconnect the selected camera’s own network cable.
2. Wait 60 seconds.
3. Reconnect it and record actual outage bounds.
4. Play footage across both sides of the outage.
5. Exercise each supported PTZ axis.
6. Generate a controlled AI Port event.
7. Find it on its original camera timeline.
8. Read the associated test alarm.
9. Read its stored AI Key description.
10. Find the same event by search.
11. Perform a night detection run.
12. Present one known negative such as a moving curtain.
13. Repeat separately for the second camera.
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
