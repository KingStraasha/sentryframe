# Owner acceptance: 27-community

## Preconditions
For each outside tester: isolated supported test system, recovery backup and test camera; no developer access. Do not post identifiers or media.

## For the next outside installation

The gate still needs a second independent installation, by a different person. The
[trial card](tester-trial-card.md) collects the four conditions that most often make a first clean-room
attempt look like a failure: the tested controller runtime pairs, the `v0.1.0a1` MP4 export opt-in,
pre-adoption control retries, and version-gated versus on-demand captions. Use one report per
installation and keep retries on that report so distinct installations stay countable.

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

## Same installation: published wheel on Protect 7.4.114

[KingStraasha's follow-up (#398)](https://github.com/Olli0103/unifi-protect-local-ai/issues/398)
supersedes the earlier report for this site; it is not a second installation.
The tester verified the published `v0.1.0a1` wheel, adopted the Key, and restored
the same identity from backup on Ubuntu AMD64 with Python 3.12.3.

With MP4 exports enabled and a single-use caption permit, one event retained
its description after Protect was reloaded. This is native readback, not a
continuous-caption test. The trial did not exercise speech, a container
installation, or an update between distinct published releases.

**Acceptance decision:** one partially documented site; zero of the two required sites have completed the full flow. This does not satisfy
the two-installation gate or add 7.4.114 to the validated version list.

## Public compatibility and quality report

The installation count above and the quality of individual features answer
different questions. Consult the [Key matrix](../evidence/compatibility-matrix.md)
and [Port matrix](../evidence/aiport-compatibility-matrix.md) for versioned
native observations, fixture coverage and unsupported paths. For example, Port
adoption on a tested version does not establish support for ONVIF ingest.

| Quality finding | What it establishes |
|---|---|
| [Legacy G3 feasibility (#6)](https://github.com/Olli0103/unifi-protect-local-ai/issues/6) | GO for the tested software bridge: the original camera retained a Port-attributed Person event and its description, with one matching ordinary Person alarm execution. Playback was verified for an earlier passage. This does not establish query alarms, phone delivery, ONVIF support or hardware parity. |
| [Synthetic CPU measurements](../evidence/synthetic-multimodal-cpu-20261103.md) | Ten CLIP queries: 12.60 ms median, 56.30 ms p95; 898.433 ms combined process-group CPU time, excluding loading, warmup and index construction. Two synthetic events reached a loopback receiver (17,588 / 17,653 ms p50/p95), not Protect or a phone. The two negative windows emitted no event and have no latency sample. No paid provider was called; monetary charges were not measured. |
| [Person detection and multimodal benchmarks](../benchmark.md) | The CPU pilot classified person presence correctly on 24 related drawings. On the separate multimodal baseline, speech negatives and positive retrieval missed their targets. Neither measures field accuracy. |
| [Face matching (#20)](https://github.com/Olli0103/unifi-protect-local-ai/issues/20#issuecomment-6673889685) | In the reported diagnostic, all 50 known probes matched correctly, but 48 of 300 unknown probes falsely matched. A stricter policy evaluated on the same probes is not an independent validation. |
| [Native search (#21)](https://github.com/Olli0103/unifi-protect-local-ai/issues/21#issuecomment-7344193677) | On Protect 7.4.112 the target was absent from the first five text results; the negative query broadened to 11 hits. The unrelated image query also returned the object. These are observed failures, not an established root cause. |

**Release decisions:** The [published alpha record](../alpha-release.md) covers
only `v0.1.0a1`: face enrollment was outside its qualification and unrelated
search false positives were disclosed. Neither statement assigns remediation
or decides beta readiness. The [maintainer policy](../../MAINTAINERS.md)
identifies who can approve a release, not who has accepted each defect.

**Still needed for beta triage:** a public severity assessment and, for each
defect classified as severe, an accountable owner and a linked decision for
the target release. The findings above are inputs to that decision, not
severity assignments or approvals.
