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
| Python **3.12 or newer**; 3.12.x is the tested runtime | `pyproject.toml` declares `>=3.12` and the [README](../../README.md) says 3.12+. **3.13 is exploratory.** The README records a Protect 7.4.114 comparison: CPython 3.12.16 with OpenSSL 3.0.22 completed TLS 1.3 and the controller answered HTTP 401 for an unadopted identity, while CPython 3.13.5 with OpenSSL 3.5.6 was rejected during the handshake before any HTTP response. That is one controller's certificate, not a general version rule. Record your Python and OpenSSL versions and exactly where the connection stopped. |
| If you run 3.13 or another untested runtime, label it exploratory in the report | Record the runtime pair and the observed stop point — before TLS, during the handshake, or an HTTP status. A certificate error is a `blocked` transport result carrying its diagnostic, not a predicted failure and not a failed trial. |
| A downloaded release asset with a verified digest | Record the tag, the wheel or source digest, and that it matched the published `SHA256SUMS`. Do not install a similarly named package from an index. |
| MP4 exports requested explicitly | On the published `v0.1.0a1` wheel, select **Request supported MP4 exports** during first setup or pass `--request-mp4-exports`; the enabled-by-default setup in the published beta `v0.1.0b3` does not apply to a new installation of the alpha wheel. With the option off, a video job can stop at the media-decode phase without a callback, but that is one possible cause, not the diagnosis for every decode failure. The [worker contract](../worker-contract.md) describes the setting. |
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
| Backup and restore | state; which artifacts you compared; whether identity and readback survived, and whether the restored Key reports **both adopted and connected** | Restore on a fresh instance, **stop the original instance before starting the restored identity**, and compare the identity files byte for byte. Two live processes holding one identity invalidate the result; `adopted` without `connected` is a partial restore. |
| Release-to-release update | state | Only possible between two distinct published versions. Reinstalling the same version is not an update. |
| Speech, search or faces | state | Mark `not run` unless the capability was configured and exercised. |

## Four conditions that are not trial failures

1. **Repeated pre-adoption control retries.** On at least one 7.4.x console the new device logged
   `Control connection failed (ContractError)` until it was adopted through the Protect interface, and
   then reported both adopted and connected. The message alone proves neither state. Record it, do not
   abandon the trial over it; the [README](../../README.md) describes the pattern.
2. **MP4 export opt-in on the published wheel.** On `v0.1.0a1` exports are off by
   default, so a new installation must select **Request supported MP4 exports** or pass
   `--request-mp4-exports`. With it off, a video job can stop at media decode without a callback.
   Exclude that cause before attributing a decode failure to media, transport or the model.
3. **Version-gated captions, and no override on the alpha wheel.** Continuous captioning is
   admitted by default only on console versions with published caption evidence. In the published
   beta `v0.1.0b3`, a listed unverified version
   (`7.4.110`, `7.4.114`) can be admitted with an explicit operator opt-in
   (`worker.continuous.allow_unverified_controller_version`), and the
   override covers only those listed versions — not every newer console — with each gate reporting
   `needs_evidence`. The `inventory --allow-unverified-version` flag only affects inventory.
   The published `v0.1.0a1` wheel has no such override, so on a 7.4.x console its
   continuous path refuses; on that artifact the on-demand scope below is the end-to-end option.
   Recording that as `blocked` or `not run` is honest, not broken.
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
caption readback, are what the [acceptance record](issue-27-community.md) counts. A site also needs a
release-to-release update to be complete: with one published version, report it as partial rather than
complete, because reinstalling the same version is not an update. A beta release being available does not
make an older trial complete retroactively. A partial or failed run is useful
evidence and is not counted as a completed installation.
