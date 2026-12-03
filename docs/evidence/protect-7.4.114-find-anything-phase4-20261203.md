# Protect 7.4.114 — Find Anything Phase 4 run record (2026-12-03)

Sanitized record of the bounded native acceptance run for basic Find Anything on
Protect `7.4.114` (UNVR-Instant). Cameras appear only as `C1`, `C2`, `C3`; no
controller addresses, object/event identifiers, thumbnails or response payloads
appear here. The detailed working record is private and not committed.

## Run provenance

| Item | Value |
| --- | --- |
| Procedure date | 2026-12-03, `America/New_York` (EST) |
| Native target | Protect `7.4.114` on UNVR-Instant, explicit operator opt-in |
| Source commit | `f11b640` (7.4.114 opt-in override) |
| Key image | `local-aikey:0.1.0-74114-20261202` |
| Run windows | `09:00–13:00` ET positive scope; `2026-12-01 00:00 → 2026-12-02 00:00` ET disjoint |
| Submitted activity | 5 direct text submissions and 2 image uploads per camera (caps 7 / 2) |
| Automatic broadening | none observed in any row |
| Original-event navigation | **pass** — the Find Anything bar's image-upload control returned 2 results for the controlled crop (89%, 71%), matching the endpoint row exactly; opening the top result played Driveway at the controlled event's timestamp |

## Frozen identity (unchanged before, during and after the run)

| Item | Value |
| --- | --- |
| Profile | `clip-basic-v1` / `clip-ViT-L-14` / 768 / cosine |
| Preprocessing | `clip-rgb-shortest224-bicubic-center224-meanstd-v1` |
| Text policy | `literal`, `checkpoint-tokenizer-json-lowercase-context77-v1` |
| Revision | `77d5c9711edb956c6b79c98d127d9c43a36fb7bc88174af12ac6892ef101bdb6` |
| Fingerprint | `b53d3859f2d78a92ae8843e10e5feee5023326b64ec061f63791f01312c98200` |
| Text threshold | `minSimilarity=30` |
| Image threshold | `minSimilarity=70` |

## Design

`person` is present on every camera, so an attribute query ("a person wearing a
beige jacket") cannot separate cameras at threshold 30 — an earlier run measured
false hits at 36–46. This run used **class-orthogonal concepts**, one per camera:

| Alias | Concept | Controlled event | Wrong-camera control | Control kind |
| --- | --- | --- | --- | --- |
| C1 | vehicle | truck parked nose-in, filling the frame | C2 | class-distinct (C2 has no vehicle rows at any time) |
| C2 | animal | dog pass at the camera | C1 | scope-isolation (C1 holds persons and vehicles, no animals in window) |
| C3 | animal | dog pass at the camera | C1 | scope-isolation (same) |

Controls were verified from the index immediately before the run: C1 animal rows
in the window = 0; C2 vehicle rows at any time = 0.

## Results

`n` = returned rows, `rank` = position of the controlled event, `sim` = top
similarity. Every returned row was inside the declared camera **and** the declared
half-open window.

| Row | C1 | C2 | C3 |
| --- | --- | --- | --- |
| T1 positive text | pass — n=7, rank 2, sim 42 | pass — n=1, rank 1, sim 40 | pass — n=1, rank 1, sim 46 |
| T2 absent text | pass — 0 | pass — 0 | pass — 0 |
| T3 wrong camera | pass — 0 | pass — 0 | pass — 0 |
| T4 disjoint date | pass — 0 | pass — 0 | pass — 0 |
| I1 positive image (70) | pass — n=2, rank 1, sim 89 | pass — rank 1, sim 77 | pass — n=2, rank 1, sim 87 |
| I2 synthetic negative | pass — 0 | pass — 0 | pass — 0 |
| R1 after restart | pass — n=7, rank 2, sim 42 | pass — n=1, rank 1, sim 40 | pass — n=1, rank 1, sim 46 |

18 of 18 matrix rows pass on all three cameras.

**Failure categories preserved from the run (neither hidden nor reclassified):**

1. `media_fetch` / `worker_error` — a controlled event was refused intake with
   `HTTP response exceeds configured byte limit`; the job failed and produced zero
   index rows. Recorded, investigated, addressed by the disclosed configuration
   change, and the affected event was re-staged rather than retried with a
   different query or threshold.
2. Image positive on a small distant object — no result at the frozen threshold;
   root cause measured at 0.5624 and documented below.

The wrong-camera control — which returned false hits for every camera under
attribute prompting — is zero on all three cameras here.

`searchCondition` echoed `searchMode: hybrid` on hit rows and `vector` on miss
rows; it echoed the window bounds but neither the threshold nor the camera. No
broadening was observed in any row. R1 reproduced T1 exactly on all three cameras
(same count, rank and similarity) after a Key restart, with the profile revision
and fingerprint unchanged and the device adopted and connected.

Activity accounting per camera: 5 direct text submissions and 2 image uploads —
inside the 7 / 2 caps. No controller-initiated requests were observed. The Key's
own search counters read zero throughout: the Console's search path embeds through
the local CLIP service directly and does not increment them, so the Key counter is
not a submission tally (as the Phase-0 contract states).

## Measured limitation of the native image path

An earlier attempt in this run staged a **car driving on the roadway**. The
Console exposes exactly one image per event — a fixed 360×360 scene thumbnail
(`width`/`height` overrides are ignored, and there is no per-object crop
endpoint) — and the by-image upload path has no region or crop parameter, so the
whole scene is embedded. The index row is a crop of the native-resolution frame.

| Controlled object | Cosine: exposed thumbnail vs stored row | Outcome at 70 |
| --- | --- | --- |
| Car on the roadway (~100 px wide in the square) | **0.5624** | no result |
| Truck parked nose-in (fills the frame) | **0.8946** | rank 1, similarity 89 |

Native image search therefore resolves objects that dominate the event thumbnail
and cannot self-match a small distant object on this build, regardless of
threshold or configuration. That is a property of the exposed image assets and the
by-image request shape, not of the model or the index. Covering small distant
objects would need a region-aware upload or a native-resolution crop source.

## Configuration changes made before the run (all disclosed)

1. **Key worker media budget** — `worker.max_video_duration_ms` 120000 → 30000,
   backed up, applied before the run. Cause: a 62.3 s controlled event failed
   intake with `HTTP response exceeds configured byte limit`; events up to 120 s
   were fetched whole and a 4K export exceeded the 100 MB cap, producing zero
   index rows. After the change, 62.1 s and 56.4 s events indexed normally as 30 s
   windows. A shrink-and-refetch fallback in the worker would remove the
   dependence on this setting; tracked separately.
2. **C1 smart detection** — `vehicle` and `licensePlate` enabled on the camera by
   the owner; they were supported but not enabled, so no vehicle event could have
   been produced (7-day census before the change: person 58, face 38, vehicle 0).
3. **C1 detection zone** — extended by the owner onto the near roadway, so a
   passing car can be classified at all. The motion zone was not changed.

## Deviations

- The matrix image rows were originated through the Console's own
  `detection-search/by-image` endpoints, with the thumbnail held in memory, rather
  than through the UI control. **Correction to an earlier claim in this record:** a
  first pass over the UI bundle concluded there was no image-search affordance and
  the record said so; that was wrong. The Find Anything panel does expose an
  image-upload control. The endpoint path was used for the matrix because the UI
  flow was not available to the operator at the time, not because the UI lacks it.
  The two paths were then reconciled directly: the same crop through the UI
  returned the same two results with the same ordering and scores (89, 71) as the
  endpoint row, and the top result navigated to the original event. That UI check
  is a post-run verification and is not counted as a matrix row.
- A pre-run calibration upload of a 360 px scene thumbnail was retracted as a
  method error; it is the measurement source for the 0.5624 figure and is not
  counted as a matrix row.

## Verdict

**Bounded native acceptance for Protect `7.4.114`** on the tested profile,
cameras and conditions: text search and image search both return the controlled
object at the required rank, the negative controls and both scope controls are
empty, the top image result navigates to the original event, and the behaviour
survives a Key restart with the pinned identity unchanged.

Stated limitation: image search requires the object to dominate the event
thumbnail; small distant objects cannot self-match through the native by-image
path on this build.
