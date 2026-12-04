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
| Submitted activity | Run 2: 5 of 7 permitted text submissions (2 unused) and 2 of 2 permitted image uploads per camera — the image allowance was exhausted. Whole day, counted by kind: **30** matrix text submissions, **12** matrix image uploads, **1** retracted calibration upload, **4** post-run UI uploads, **1** follow-up counter probe, counted outside the two-per-camera image allowance (18 image uploads in total) — see "Two runs and the no-retry rule" |
| Automatic broadening | none observed in any row |
| Original-event navigation | **observed on all three cameras, outside the upload allowance** — uploading each camera's controlled crop to the Find Anything image control reproduced that camera's recorded result set (C1: 2 results, 89 and 71; C2: 1 result, 77; C3: 2 results, 87 and 78) and opening the top result played the controlled event on the correct camera each time. Each camera's recorded set was obtained with the filter set to that camera; one stray upload with the previous camera's filter still active is described under Results. All three cameras had already spent both permitted image uploads, so these four uploads are over the two-per-camera cap and are observations, not an in-budget acceptance pass |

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
| C1 | vehicle | truck parked nose-in, filling the frame | C2 | class-distinct (C2 held no vehicle rows when the index was verified before the run) |
| C2 | animal | dog pass at the camera | C1 | scope-isolation (C1 holds persons and vehicles, no animals in window; target-side condition only) |
| C3 | animal | dog pass at the camera | C1 | scope-isolation (same; target-side condition only) |

Controls were verified from the index immediately before the run: C1 animal rows
in the window = 0; C2 rows of the positive class = 0 (C2 held 9 index rows at the
time, none of them a vehicle).

The two control strengths are **not equivalent**, and the distinction is load
bearing: C1's control is class-distinct — the control camera held no row of the
positive class when the label inventory was verified before the run — while C2's
and C3's are scope-isolation controls, which address class discrimination not at all.

The witness rule governs what any of these controls can support, and it applies to
**every** absence-based row — absent text (`T2`), wrong camera (`T3`) and disjoint
date (`T4`) alike. For a wrong-camera row the *target* camera must hold no
threshold-meeting match, and the *witness* belongs on a **different** enrolled camera:
a crop the row's query scores at or above the frozen threshold, positioned where a
filter-ignoring search would have returned it. `C1` holding no animal rows is
therefore the target-side condition the `C2`/`C3` rows require, not the absence of a
witness. The witness must be verified twice — at predeclaration from the label
inventory, and again immediately before the row is submitted — and a row whose
witness is missing or no longer indexed at submission time is **inconclusive**, never
passed. A class-distinct control is not exempt from that rule.

**What the existing worksheet establishes, per absence row.** The private worksheet
holds each row's submitted scope, returned count, whether every returned row was in
scope, and the predeclaration target-absence check (`C1` animal rows in the window =
0; `C2` vehicle rows at any time = 0). It records no threshold-meeting witness crop on
another enrolled camera and no before-submission re-verification for any absence row.
On the contract's terms that makes every absence row **inconclusive** and the boundary
it addresses **untested** — not because the returned output was wrong, but because
this record cannot show the witness the contract requires.

| Row | Camera | Scope searched | Witness on another enrolled camera | Submission-time check | Status |
| --- | --- | --- | --- | --- | --- |
| `T2` absent text | `C1`, `C2`, `C3` | own camera | not recorded | not recorded | inconclusive; scope untested |
| `T3` wrong camera | `C1` | `C2` | not recorded — `C2`'s zero vehicle rows is the target-side check | not recorded | inconclusive; camera boundary untested |
| `T3` wrong camera | `C2` | `C1` | not recorded — `C1`'s zero animal rows is the target-side check | not recorded | inconclusive; camera boundary untested |
| `T3` wrong camera | `C3` | `C1` | not recorded — same | not recorded | inconclusive; camera boundary untested |
| `T4` disjoint date | `C1`, `C2`, `C3` | own camera, disjoint window | not recorded | not recorded | inconclusive; window boundary untested |

Witness required in every case: a crop the row's query scores at or above the frozen
text threshold, positioned where a filter-ignoring search would have returned it.

No row in this record therefore establishes camera isolation or window isolation. The
contract attributes the time boundary only to the disjoint-date row (`T4`), and `T4`
is untested here as well. The zero results themselves are retained as observations,
and a future run would need the witness sets recorded — per row, with the
before-submission re-check — before any of these rows could be claimed as a pass.

## Results

`n` = returned rows, `rank` = position of the controlled event, `sim` = top
similarity. Every returned row was inside the declared camera **and** the declared
half-open window.

| Row | C1 | C2 | C3 |
| --- | --- | --- | --- |
| T1 positive text | pass — n=7, rank 2, sim 42 | pass — n=1, rank 1, sim 40 | pass — n=1, rank 1, sim 46 |
| T2 absent text | 0 observed — **inconclusive**; scope **untested** | 0 observed — **inconclusive**; scope **untested** | 0 observed — **inconclusive**; scope **untested** |
| T3 wrong camera | 0 observed — **inconclusive**; camera boundary **untested** | 0 observed — **inconclusive**; camera boundary **untested** | 0 observed — **inconclusive**; camera boundary **untested** |
| T4 disjoint date | 0 observed — **inconclusive**; window boundary **untested** | 0 observed — **inconclusive**; window boundary **untested** | 0 observed — **inconclusive**; window boundary **untested** |
| I1 positive image (70) — result-based | pass — n=2, rank 1, sim 89 | pass — n=1, rank 1, sim 77 | pass — n=2, rank 1, sim 87 |
| I2 synthetic negative — result-based | pass — 0 | pass — 0 | pass — 0 |
| R1 after restart | pass — n=7, rank 2, sim 42 | pass — n=1, rank 1, sim 40 | pass — n=1, rank 1, sim 46 |

For every cell in the three absence rows above, the reason is the same: no
threshold-meeting witness on another enrolled camera, and no submission-time check,
are recorded in the worksheet. The zero is a retained observation, not a pass.

Image-row passes are **result-based**: they rest on the returned detections, their
ranks and their scores. The per-row image-query counter was not captured for these
rows (see "Counter readings and what they can support"), so no image row is
counter-verified and the tally below does not imply otherwise.

18 of 18 matrix rows returned their expected **observed output**, and all three
restart readbacks (`R1`) reproduce their pre-restart row. These are observed-output
counts, not frozen-contract pass tallies: all nine absence rows — `T2`, `T3` and `T4`
on each camera — are **inconclusive** because this record does not establish the
witness the contract requires, so none of them is counted as evidence of camera or
window isolation (see "Witness rule" above). `rank` is the order Protect returned the
controlled event in, which in hybrid mode is **not** similarity order; `sim` is the
maximum similarity among the returned rows.

**Failure categories preserved from the run (neither hidden nor reclassified):**

1. `media_fetch` / `worker_error` — a controlled event was refused intake with
   `HTTP response exceeds configured byte limit`; the job failed and produced zero
   index rows. Recorded, investigated, addressed by the disclosed configuration
   change, and the affected event was re-staged rather than retried with a
   different query or threshold.
2. Image positive on a small distant object — the matrix submission returned no
   rows at the frozen threshold. A separate calibration measurement of the exposed
   thumbnail against the stored row read 0.5624 (calibration, not a returned
   score): the search returned nothing to score. It is an observation and does not
   establish the cause of the empty response.

The wrong-camera control — which returned false hits for every camera under
attribute prompting — is zero on all three cameras here.

`searchCondition` behaviour, verified row by row: text rows echoed the window
bounds; `T1`, `T3`, `T4` and `R1` echoed `searchMode: hybrid` whether or not they
returned rows, while `T2` echoed `vector`; image rows echoed only
`searchMode: vector` and **no** window bounds. Neither the threshold nor the camera
is echoed in any row. No broadening was observed. R1 reproduced T1's result count,
controlled-event rank and maximum similarity on all three cameras after a Key
restart, with the profile revision and fingerprint unchanged and the device adopted
and connected. Event identities were not compared for this record, so "exactly" or
"identical results" is not claimed: the pre- and post-restart result sets are held
privately and are not in the repository.

**UI scope check (inadvertent, and informative).** One upload during the
navigation checks was made with the camera filter still set to C3 while the image
came from the C2 crop. The search returned only C3's own animal event. Read
strictly, that is evidence **for** scope enforcement on the image path: a query
restricted to one camera returned rows from that camera only, even when the query
image originated on another camera — the opposite of a cross-camera leak. It also
shows a crop from one camera matching an event on the filtered camera within the
shared embedding space — consistent with the concept-level matching the text rows
demonstrate, and **not** evidence that both cameras recorded the same individual. With the filter set to C2, the C2 crop returned exactly one
result. Neither observation is a matrix row; every endpoint row passed an explicit
camera list and no endpoint result escaped its scope.

Activity accounting per camera in run 2: 5 direct text submissions of the 7
permitted (two text submissions unused) and both permitted image uploads (the
image allowance exhausted, with no remaining image headroom). Within run 1, `C1`
received a third image upload (the calibration thumbnail) against that run's
two-per-camera cap; that upload is recorded as an over-cap deviation, not as an
authorized row. It was not C1's third upload of the day — C1 received two matrix
uploads in each of the two runs, and the day's four post-run UI uploads sit outside
the run accounting entirely. No controller-initiated requests were observed. The Key's
search counters were only ever read at restart boundaries during this run, so they
cannot evidence per-row activity; the counters are per-process and reset on
restart. Whether the Console embedded those uploads itself or the reading missed
them is **not determined** by this record and is not asserted. See "Counter
readings and what they can support".

## Two runs and the no-retry rule

This acceptance took **two complete matrix runs on the same day**, and the record
states both rather than presenting the second as a first attempt.

| | Run 1 | Run 2 |
| --- | --- | --- |
| Rows submitted | 21 (T1–T4, I1, I2, R1 × 3 cameras) | 21 (same matrix) |
| Result (observed output) | 17 of 18 rows returned their expected observed output; C1 image positive returned 0 | 18 of 18 rows returned their expected observed output |
| C1 controlled object | car driving on the roadway | vehicle parked close to the lens |
| Activity per camera | 5 text + 2 image uploads | 5 text + 2 image uploads |
| Run boundary | Key restart, counters zeroed | Key restart, counters zeroed |

Total console activity for the day, counted by kind rather than lumped together:

| Activity | Count | Notes |
| --- | --- | --- |
| Matrix text submissions | 30 | 5 per camera, per run (2 runs) |
| Matrix image uploads | 12 | 2 per camera, per run (2 runs) |
| Calibration upload (retracted) | 1 | C1, during run 1; measurement source for the 0.5624 figure, not a matrix row; the third upload on that camera within run 1, so over that run's two-upload cap |
| Post-run UI uploads | 4 | one per camera for navigation, plus one issued while the previous camera's filter was still active; **over-cap in every case** — all three cameras had already used both permitted image uploads, so these are navigation observations outside the allowance, not in-budget acceptance |
| Follow-up counter probe | 1 | issued after the run to settle the image-query counter question; outside the two-per-camera image allowance (all three cameras had already used both), so it is a diagnostic reading, not an in-budget acceptance pass; see "Counter readings and what they can support" |
| **Total image uploads** | **18** | 12 + 1 + 4 + 1 |

The total is reconciled from those four groups. Anything outside them — for
example console-side traffic not attributable to these submissions — is
**unknown** and is not counted or claimed.

The procedure forbids retrying a failed row with a different query, event, model,
threshold or scope, and requires a failed row to be preserved and investigated
before *another planned run*. Run 2 is a separate run with its own predeclaration
and its own run boundary, not a re-submission inside run 1 — but it did change the
C1 controlled object from a distant car to a close-parked vehicle, which narrows
the condition under which image acceptance holds. That is stated here, and in the
limitation section below, rather than left for a reader to infer: **run 2's image
result is valid for an object that dominates the event thumbnail**, and run 1's
failure on the distant car is preserved as evidence of the boundary.

## Counter readings and what they can support

The contract asks for one recorded successful image query per search and no image
failure. The Key's search counters are per-process and reset on restart, and this
record's snapshots were taken at restart boundaries, so they read `0 / 0` and cannot
evidence per-row activity during the run.

A follow-up probe on the same installation settled the counter behaviour directly:
one by-image search moved `image_queries` from `3` to `4`, returned 2 results with a
top similarity of 89, and recorded no image failure. Across that one observed search
the counter increased by one; a per-search increment for every path and every row is
not established by a single probe.

What this record therefore does **not** claim is a per-row counter value. Success is
verified from the returned detections, their ranks and their scores, which the
snapshots do not replace. A run that wants the counter as a criterion must read it
immediately before and after each row, without a restart in between.

## Measured limitation of the native image path

Run 1 of this acceptance staged a **car driving on the roadway**. The
Console exposes exactly one image per event — a fixed 360×360 scene thumbnail
(`width`/`height` overrides are ignored, and there is no per-object crop
endpoint) — and the by-image upload path has no region or crop parameter, so the
whole scene is embedded. The index row is a crop of the native-resolution frame.

| Controlled object | Calibration cosine: exposed thumbnail vs stored row | Matrix row at 70 |
| --- | --- | --- |
| Car on the roadway (~100 px wide in the square) | **0.5624** — from the retracted calibration upload | no rows returned |
| Truck parked nose-in (fills the frame) | **0.8946** — calibration cosine, a different scale from the returned similarity | rank 1, similarity 89 |

The car's figure is a measurement of how closely the exposed thumbnail sits to the
stored row; it is **not** a score returned by the matrix search, which returned
nothing to score. The two numbers are on different scales — a raw cosine and a
returned similarity — and are reported side by side without being equated. The
matrix search returned the row the calibration had compared against; how the search
score relates to the calibration cosine is not established here and no relationship
is claimed.

The guide's "uncropped submission is an inconclusive variant" rule applies only to a
build that exposes a crop control. This one exposes none: the console serves a single
fixed scene thumbnail and the by-image path accepts no region or crop parameter, so
there is no cropped variant to compare against. The run-1 image row therefore stands
as a failure of the frozen acceptance test, not as an inconclusive variant.

**Observation, not a general conclusion.** At the frozen threshold of 70 on this
build, the small distant object returned no result while the frame-filling object
ranked first. That is the whole of what the measurement supports: it does not
establish that such an object cannot be matched at a different threshold, through
a different request shape, or under a different configuration. The cosine figures
describe the images the console actually exposed; whether a region-aware upload or
a native-resolution crop would change the outcome was not tested.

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
  counted as a matrix row. It was a third image upload on `C1` and therefore
  exceeded the contract's two-upload cap: an overage that was not authorized,
  disclosed here rather than covered by any later grant.
- The four post-run UI uploads used for the navigation checks are **also over the
  two-per-camera cap**: run 2 had already spent both permitted image uploads on each
  of the three cameras, and the guide grants no post-run exemption. They are recorded
  above as navigation observations outside the allowance, not as an in-budget
  acceptance pass, and the navigation result is qualified accordingly.
- The follow-up counter probe is outside the same allowance: all three cameras had
  already used both permitted image uploads when it was issued. It is a diagnostic
  reading of the counter, not an acceptance row, and it authorizes no further
  upload.

## Verdict

**Bounded native observation for Protect `7.4.114`** on the tested profile,
cameras and conditions — a **partial** acceptance: positive retrieval and restart
behaviour are accepted on observed results, while every absence-based criterion is
inconclusive as recorded. It is not a frozen-contract acceptance.

- **Text search positives — accepted on all three cameras.** Positive rank 2 / 1 / 1
  at the frozen threshold, no row outside its declared camera or window, no
  broadening, and the same result count, rank and maximum similarity after a Key
  restart with the pinned identity unchanged. Event identities were not compared
  between the two reads.
- **Image search positives — accepted on results at rank 1 on all three cameras**
  (89 / 77 / 87), with the synthetic negative empty.
  **Caveat:** the contract's per-row image-query counter criterion was not captured
  for the matrix — the counters were only read at restart boundaries. The single
  follow-up probe shows the counter increments, but does not retroactively verify
  each row. This acceptance is therefore result-based (detections and ranks), not
  counter-verified.
- **Original-event navigation — observed, not accepted.** All three cameras had
  already spent both permitted image uploads, so the navigation checks and their four
  uploads are over-cap observations. Each of the three checks reproduced its recorded
  result set and the top result opened the controlled event on the correct camera; the
  separate wrong-filter upload is not one of those three and is described under
  Results. Navigation is not part of the acceptance basis.
- **Absence rows — inconclusive.** `T2`, `T3` and `T4` on all three cameras returned
  zero, but this record does not establish the threshold-meeting witness on another
  enrolled camera, nor a before-submission re-verification, so each row is recorded
  inconclusive and the boundary it addresses untested. `C1`'s class-distinct
  wrong-camera design is not an exemption from the witness rule. No row in this
  record supports a camera- or window-isolation claim.
- **Control strength differs by camera.** `C1`'s wrong-camera control is
  class-distinct by design; `C2`'s and `C3`'s are scope-isolation controls whose
  target-side condition held (`C1` held no animal rows). Neither kind is
  witness-established in this record, and neither speaks to the window boundary.
- **Two runs were required.** Run 1 returned its expected observed output on 17 of 18
  rows, with the image positive failing on a small distant object; run 2 returned its
  expected observed output on 18 of 18 with the same concept staged close to the
  lens. Both tallies are observed-output counts, not frozen-contract passes, and the
  absence rows in both runs are inconclusive. Both runs and the full day's console
  activity are disclosed above.

Stated observation: at the frozen threshold of 70, the matrix image positive on a
small distant object returned no result, while a frame-filling object ranked first
with similarity 89. A separate calibration measurement of the small object's exposed
thumbnail against the stored row read 0.5624; the frame-filling object's calibration
cosine was 0.8946. The record does not extend this to other thresholds, request shapes
or configurations.
