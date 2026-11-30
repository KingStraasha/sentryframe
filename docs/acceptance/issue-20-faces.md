# Owner acceptance: 20-faces

## Preconditions
Obtain both participants’ consent. Use a test gallery and no bystanders.

## Readings before
Camera, light, policy threshold/margin, identity count, participant aliases and test time. Neither participant initially registered.

## Steps
1. Group sightings of the consenting enrollee.
2. Register the group under a test alias.
3. Have the enrollee walk past.
4. Read that event’s stored identity.
5. Have an unregistered participant walk past.
6. Read that event’s stored identity.
7. Delete the registered identity.
8. Have the former enrollee walk past again.
9. Read the post-deletion event.

## Readings after
Event/time and label per passage, face detected or not, final gallery count and alias absence.

## Pass/fail table
| Observation | Decision |
|---|---|
| Registered passage | Pass: correct alias. |
| Unregistered passage | Pass: detected but unknown. |
| After deletion | Pass: alias absent and detected face unknown. Missing detection is inconclusive. |

## What this does not prove
Population accuracy, deletion from backups or a safe change of default.
