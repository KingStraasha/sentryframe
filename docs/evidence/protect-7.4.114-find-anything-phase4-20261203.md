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
| Submitted activity | Run 2: 5 direct text submissions and 2 image uploads per camera (caps 7 / 2). Total across both runs on the day: 10 text submissions and 4 image uploads per camera, plus one retracted calibration upload on C1 — see "Two runs and the no-retry rule" |
| Automatic broadening | none observed in any row |
| Original-event navigation | **pass on all three cameras** — uploading each camera's controlled crop to the Find Anything image control reproduced that camera's recorded result set (C1: 2 results, 89 and 71; C2: 1 result, 77; C3: 2 results, 87 and 78) and opening the top result played the controlled event on the correct camera each time. Each camera's recorded set was obtained with the filter set to that camera; one stray upload with the previous camera's filter still active is described under Results |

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
in the window = 0; C2 rows of the positive class = 0 (C2 held 9 index rows at the
time, none of them a vehicle).

The two control strengths are **not equivalent**, and the distinction is load
bearing: C1's control is class-distinct — the control camera has never held a row
of the positive class — while C2's and C3's are scope-isolation controls, proving
the query does not cross the camera or window boundary but not proving class
discrimination. The contract requires that difference to be recorded, and it is:
only C1's wrong-camera row carries the stronger claim.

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
| I1 positive image (70) | pass — n=2, rank 1, sim 89 | pass — n=1, rank 1, sim 77 | pass — n=2, rank 1, sim 87 |
| I2 synthetic negative | pass — 0 | pass — 0 | pass — 0 |
| R1 after restart | pass — n=7, rank 2, sim 42 | pass — n=1, rank 1, sim 40 | pass — n=1, rank 1, sim 46 |

18 of 18 matrix rows (T1–T4 and I1–I2, for each of the three cameras) pass, and
all three restart readbacks (R1) reproduce their pre-restart row. `rank` is the
order Protect returned the controlled event in, which in hybrid mode is **not**
similarity order; `sim` is the maximum similarity among the returned rows.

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

`searchCondition` behaviour, verified row by row: text rows echoed the window
bounds; `T1`, `T3`, `T4` and `R1` echoed `searchMode: hybrid` whether or not they
returned rows, while `T2` echoed `vector`; image rows echoed only
`searchMode: vector` and **no** window bounds. Neither the threshold nor the camera
is echoed in any row. No broadening was observed. R1 reproduced T1 exactly on all three cameras
(same count, rank and similarity) after a Key restart, with the profile revision
and fingerprint unchanged and the device adopted and connected.

**UI scope check (inadvertent, and informative).** One upload during the
navigation checks was made with the camera filter still set to C3 while the image
came from the C2 crop. The search returned only C3's own animal event. Read
strictly, that is evidence **for** scope enforcement on the image path: a query
restricted to one camera returned rows from that camera only, even when the query
image originated on another camera — the opposite of a cross-camera leak. It also
shows the same object matching across cameras, which is expected for one shared
embedding space and consistent with the concept-level matching the text rows
already demonstrate. With the filter set to C2, the C2 crop returned exactly one
result. Neither observation is a matrix row; every endpoint row passed an explicit
camera list and no endpoint result escaped its scope.

Activity accounting per camera: 5 direct text submissions and 2 image uploads —
inside the 7 / 2 caps. No controller-initiated requests were observed. The Key's
own search counters read zero throughout: the Console's search path embeds through
the local CLIP service directly and does not increment them, so the Key counter is
not a submission tally (as the Phase-0 contract states).

## Two runs and the no-retry rule

This acceptance took **two complete matrix runs on the same day**, and the record
states both rather than presenting the second as a first attempt.

| | Run 1 | Run 2 |
| --- | --- | --- |
| Rows submitted | 21 (T1–T4, I1, I2, R1 × 3 cameras) | 21 (same matrix) |
| Result | 17/18 pass; C1 image positive returned 0 | 18/18 pass |
| C1 controlled object | car driving on the roadway | vehicle parked close to the lens |
| Activity per camera | 5 text + 2 image uploads | 5 text + 2 image uploads |
| Run boundary | Key restart, counters zeroed | Key restart, counters zeroed |

Total console activity for the day: **30 text submissions and 12 image uploads**
(10 and 4 per camera), plus one retracted calibration upload on C1.

The procedure forbids retrying a failed row with a different query, event, model,
threshold or scope, and requires a failed row to be preserved and investigated
before *another planned run*. Run 2 is a separate run with its own predeclaration
and its own run boundary, not a re-submission inside run 1 — but it did change the
C1 controlled object from a distant car to a close-parked vehicle, which narrows
the condition under which image acceptance holds. That is stated here, and in the
limitation section below, rather than left for a reader to infer: **run 2's image
result is valid for an object that dominates the event thumbnail**, and run 1's
failure on the distant car is preserved as evidence of the boundary.

## Measured limitation of the native image path

Run 1 of this acceptance staged a **car driving on the roadway**. The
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
   index rows. The Key's own worker failure note for that job is preserved in the
   private archive (`category: worker_error`, `phase: media_fetch`,
   `journal_state: failed`), and the job journal carried the error string quoted
   above when it was read; the journal entry has since rotated. After the change,
   62.1 s and 56.4 s events indexed normally as 30 s windows, and the Key's
   duration-limit counter showed four prior exceedances. A shrink-and-refetch
   fallback in the worker would remove the dependence on this setting; tracked
   separately.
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
cameras and conditions:

- **Text search — accepted on all three cameras.** Positive rank 2 / 1 / 1 at the
  frozen threshold, every negative and both scope controls empty, no row outside
  its declared camera or window, no broadening, and identical results after a Key
  restart with the pinned identity unchanged.
- **Image search — accepted on all three cameras at rank 1** (89 / 77 / 87), with
  the synthetic negative empty. Original-event navigation was verified through the
  UI on all three cameras: each upload reproduced its endpoint result set, and the
  top result opened the controlled event on the correct camera.
- **Control strength differs by camera.** C1's wrong-camera control is
  class-distinct; C2's and C3's are scope-isolation controls, which prove camera
  and window isolation but not class discrimination.
- **Two runs were required.** Run 1 passed 17/18 with the image positive failing on
  a small distant object; run 2 passed 18/18 with the same concept staged close to
  the lens. Both runs, both tallies and the full day's console activity are
  disclosed above.

Stated limitation: image search requires the object to dominate the event
thumbnail; small distant objects cannot self-match through the native by-image
path on this build.
