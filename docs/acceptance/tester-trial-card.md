# Community installation trial card

One published artifact, one installation, one report. This card is for an outside tester who has an
isolated supported system and no developer access. It does not replace the
[deployment guide](../deployment.md) or the [acceptance record](issue-27-community.md); it collects the
four conditions that most often make a first clean-room attempt look like a failure when it is not.

Report states and counts only. Never include caption text, media, camera or event identifiers,
hostnames, addresses or credentials.

## Before starting

| Check | Why it matters |
|---|---|
| Python **3.12.x** for the host installation | Python 3.13 enables strict X.509 validation. A 7.4.114 installation reported `invalid CA certificate` for the console's device-service leaf on 3.13 and connected on 3.12.3. The [README](../../README.md) carries the condition and what a trust import does and does not prove. Do not disable verification to work around it. |
| If an interpreter other than 3.12 is all you have, say so in the report | The control session will not connect, and that is a recordable `blocked` result rather than a failed trial. |
| A downloaded release asset with a verified digest | Record the tag, the wheel or source digest, and that it matched the published `SHA256SUMS`. Do not install a similarly named package from an index. |
| MP4 exports requested | Profiles created before the first-run default changed store `worker.request_mp4_exports` as false. Video caption jobs then fail at the media-decode phase with no callback. The [worker contract](../worker-contract.md) describes the setting; the first-run flow now requests supported MP4 exports by default. |
| One test camera and one expected caption event | Native readback needs an event of your own. There is no API to inject motion. |
| A backup method you can actually restore | The recovery step is a real restore on a fresh instance, not a reinstall, so plan where the copy lives. |

## Steps, with the state to record for each

| Step | Record | Notes |
|---|---|---|
| Install | `passed`, `failed`, `blocked` or `not run`; artifact digest; installation method | Include the runtime version and architecture. |
| Trust import | state; whether the connection attempt count stayed at zero before the first contact | A successful import confirms the fingerprint you supplied, not that the runtime accepts the chain. |
| Readiness check | state; whether the reported errors were empty | Do not paste the whole configuration. |
| Adoption | state; whether the console shows the device adopted and connected | Pre-adoption control retries are expected; see below. |
| Caption request | state; the phase if it failed | Distinguish the continuous path from an on-demand test scope. |
| Readback after reload | state; whether the saved description was still on the same original event | This is the native acceptance observation. Callback status alone is not readback. |
| Backup and restore | state; which artifacts you compared; whether identity and readback survived | Restore on a fresh instance and compare the identity files byte for byte. |
| Release-to-release update | state | Only possible between two distinct published versions. Reinstalling the same version is not an update. |
| Speech, search or faces | state | Mark `not run` unless the capability was configured and exercised. |

## Four conditions that are not trial failures

1. **Repeated pre-adoption control retries.** On at least one 7.4.x console the new device logged
   `Control connection failed (ContractError)` until it was adopted through the Protect interface, and
   then reported both adopted and connected. The message alone proves neither state. Record it, do not
   abandon the trial over it; the [README](../../README.md) describes the pattern.
2. **MP4 export default.** A profile created before the default changed needs
   `worker.request_mp4_exports` set to true, or every video job stops at media decode. That is a
   configuration default, not a media, transport or model defect.
3. **Version-gated captions.** Continuous captioning is admitted only on console versions with
   published evidence. On a newer console the continuous worker refuses unless the operator opts in to
   an unverified version, and every gate then reports `needs_evidence`. That state is honest, not
   broken.
4. **On-demand test scope.** A single-use scope admits exactly one job for one camera and is not
   version-gated. It is useful for a first end-to-end caption, but it is not the continuous path, and
   its result must be labelled as an on-demand permit in the report. The
   [one-camera test procedure](../scoped-camera-test.md) lists the exact requirements, including a
   fresh permit ID per attempt.

## Submitting

Open one [compatibility report](https://github.com/Olli0103/unifi-protect-local-ai/issues/new?template=compatibility_report.yml)
per installation, with the installation context and per-step states above. Keep retries and follow-ups
on the same report so distinct installations stay countable.

Two independent installations, by different people, each completing install, restore and a same-event
caption readback, are what the [acceptance record](issue-27-community.md) counts. A partial or failed
run is useful evidence and is not counted as a completed installation.
