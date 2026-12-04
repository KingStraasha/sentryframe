# Owner acceptance: 27-community

## Preconditions
For each outside tester: isolated supported test system, recovery backup and test camera; no developer access. Do not post identifiers or media.

## Readings before
Tester alias, OS/architecture, runtime, camera family, starting version, backup method, expected caption event.

## Steps
1. Install the published alpha following its installation guide.
2. Update by the documented path between two distinct published versions. If only one release is available, mark the update **not run**, continue the remaining steps, and file a partial report. Reinstalling the same version is not an update.
3. Restore from the test backup.
4. Trigger a caption on the test camera.
5. Reload Protect, reopen the same event, and confirm whether its saved description is still visible. Report the outcome, not the description.
6. Submit the [repository compatibility report form](https://github.com/Olli0103/unifi-protect-local-ai/issues/new?template=compatibility_report.yml) with versions, outcomes and blockers.

## Readings after
Record install/update/restore versions, recovery outcome, persisted caption readback and public report URL per independent installation.

## Pass/fail table
| Observation | Decision |
|---|---|
| Per tester | Pass only with complete install, update, restore and native caption readback. |
| Community gate | Two independent completed installations; blocked/not run reports do not count as passes. |

## What this does not prove
A report template or one installation does not establish release readiness.

## Community field report: Protect 7.4.112

[KingStraasha's report (#347)](https://github.com/Olli0103/unifi-protect-local-ai/issues/347)
covers console firmware 6.1.7 and a **locally patched** emulator based on
`f57edd2`. These are the reporter's observations, not a reproduction on a
published release or a change to the validated version list.

| Workflow | What the tester observed |
|---|---|
| Adoption | `device-service` completed adoption. With `ucp4` the connection upgraded, but there was no `timeSync` reply and adoption was not confirmed. |
| Native captions | Five completed jobs received HTTP 200 callbacks. The camera had to be admitted by the continuous worker; an out-of-policy camera returned code 95. Protect showed the camera's AI Summary setting only after the device advertised `supportAiSummary.enabled`. The tester then enabled the setting to receive requests with `postVLM: true`. |
| Speech-to-text | After the device advertised `supportTts` for the configured speech camera and the camera detected speech, one request returned four segments and an HTTP 200 callback. Transcript accuracy was not assessed. |

If caption inference returns no text, inspect the provider's finish reason.
In this setup a reasoning model ran out of completion tokens; a non-reasoning
vision model with a larger budget returned a description.

**Acceptance decision:** useful evidence for these workflows, not a community
gate pass. The report does not document a published-release update, backup
restore, or persisted caption readback. Callback success is not UI readback.
