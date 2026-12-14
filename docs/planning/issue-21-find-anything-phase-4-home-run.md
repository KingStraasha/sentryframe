# Issue #21 Phase-4 home-run guide

Use this guide only when the installation owner is present, has authorized the
run, and has an approved recovery path. It is a practical checklist for the
bounded native acceptance run; the normative requirements are the frozen `7.4.114`
acceptance contract in [Phase 0](issue-21-find-anything-phase-0-protect-7.4.114.md),
which replaces the `7.3.74` thresholds and adds its own control rules.

Do not put controller addresses, credentials, certificate pins, browser
exports, camera/event/object IDs, raw queries, thumbnails, uploads, response
payloads, embeddings, or screenshots in Git. Keep the detailed working record
private and only for the retention period authorized by the installation owner.

## Before travelling to the installation

1. Start from the committed revision that contains the Phase-0 through
   Phase-3 changes. At the installation, record that commit ID in the private
   record; do not test a modified or unknown worktree.
2. Read the 7.4.114 contract in full. This guide does not relax it.
3. Obtain explicit owner authorization for:
   - normal Find Anything searches and the two permitted image uploads per
     camera;
   - the selected three enrolled cameras;
   - a controlled object event per camera;
   - the approved Key restart and recovery/rollback path; and
   - retention of a private, sanitized-at-source working record.
4. Prepare a private worksheet. Use aliases `C1`, `C2`, and `C3` only in
   anything that might later be published. Prepare one harmless synthetic
   negative image with no camera or personal content.

## Private pre-run worksheet

Before submitting a search, privately record the following for each camera:

| Item | Record privately |
| --- | --- |
| Compatibility identity | Tested Protect version and its Phase-0 contract; source commit; `clip-basic-v1`; `clip-ViT-L-14`; 64-hex encoder revision; 768 dimensions; profile fingerprint |
| Encoding identity | `clip-rgb-shortest224-bicubic-center224-meanstd-v1`; selected installed `text_policy` and tokenizer identifier |
| Scope | Alias, selected enrolled camera, controller timezone/offset, controlled event/object reference, and bounded half-open date window |
| Controls | Positive text query, known-absent text query, different enrolled wrong-camera scope, disjoint date scope, expected positive text rank (at most five), and expected image rank (one) |
| Safety | Owner authorization, recovery contact/path, worker health, queue state, enrolment state, and direct-request/upload counters beginning at zero |

Confirm that the active profile is compatible with the indexed generation.
Lock the profile fingerprint, encoder revision, preprocessing, and
tokenizer/text-policy identity. Do not change any of them through the run,
reload, or restart.

Before the first submission of a session, confirm that specific controlled event is present at `minSimilarity=0` with `tools/intake_window_check.py` (an exact local event-identity match, not a row count), and record the Key's process start time next to it. A row whose controlled event is absent is `not graded — intake absent`, and a row whose controlled event cannot be established is `not graded — intake unverifiable`, distinct from `absent` and not a retrieval failure.

### Witness worksheet for the nine absence rows (7.4.114)

Copy the [blank CSV](issue-21-private-witness-worksheet.csv) **outside the
checkout** before the run. Never commit the completed copy. The positive
baseline (`R0`) uses its own [blank baseline CSV](issue-21-private-baseline-worksheet.csv),
copied outside the checkout in the same way; it records the returned count, the
target's returned position, its similarity and whether the result plays the
recorded passage. Validate either filled copy without moving it into the tree:

```sh
python tools/issue21_witness_check.py /path/outside/checkout/absence.csv --kind absence
python tools/issue21_witness_check.py /path/outside/checkout/baseline.csv --kind baseline
```

The checker prints row slots and broken rules only — it never echoes witness
references, ids, queries or timestamps, and it writes nothing. A clean run means
the private record does not contradict this contract; it is not acceptance
evidence by itself. Record the observed effective threshold for each definitive
absence result. If it cannot be verified as 30, record the row as inconclusive.

The first alias is the matrix camera; the target is the camera actually searched. Bind each row
to its submitted query and half-open window privately. Use that exact query,
the locked profile and native threshold 30 for both checks; a class label or
raw cosine alone is not a threshold observation.

| Row | Target check | Position of qualifying indexed witness |
| --- | --- | --- |
| T2 | Absent query has no eligible match in the searched camera/window | Another enrolled camera in the searched window matching the **absent query** at 30 or higher |
| T3 | Wrong-camera target has neither the class nor a crop meeting 30 in the control window; record class-distinct vs scope-isolation design | A different enrolled camera in the same control window matching the positive query at 30 or higher |
| T4 | Disjoint window does not overlap the original window and has no eligible match on the target | On the target camera **outside** the disjoint window, so ignoring time alone would reveal the match; a crop only on a different camera does not test time isolation |

Record the inventory check and the private witness reference, camera, crop
time and score at predeclaration. Immediately before **each** submission,
recheck the target and that same indexed witness and record both again,
with the check and submission times. Record which boundaries had witnesses;
do not generalize to other cameras. If a necessary witness is unavailable
or stale, mark the row inconclusive rather than substituting another query,
loosening a filter or spending extra submissions to find a witness. Record
native counts, UI behavior and any broadening separately from that decision.
This blank worksheet neither grades results nor changes any historical row.

For a T2 pass, record the observed UI result count as `ui_count=0`
in addition to `native_count=0`. Use `ui_behavior` solely for notes. If the
UI count was not observed, leave it blank; do not infer zero or rerun.

## Per-camera execution order

Run the complete matrix once for `C1`, then independently for `C2` and `C3`.
Do not retry a failed row with a different query, event, model, threshold, or
scope. Record controller-initiated automatic requests separately.

The rows are separated so retrieval and filtering are judged independently. For
each camera the order is fixed: `R0` positive baseline (the target event is
returned **and** selecting it plays the recorded passage), then `F1`/`T3` with
only the camera changed, then `F2`/`T4` with only the window changed, then `T2`.
`R0`, `F1` and `F2` use the same query, profile and threshold; nothing else
changes between them. Each witness is rechecked with the same query at `30`
immediately before its absence row is submitted.

The ledger is **ledger A**, adopted by the installation owner on 2026-12-05, because
every submission is charged to the camera it aims at, not to the camera whose row
is being run:

| Mode | Rows + restart readback | Console rechecks | Spare per camera |
| --- | --- | --- | --- |
| **A — console rechecks (adopted)** | 5 | 3 (including own `T4`) | none; the cap is `8` |
| B — reduced coverage (fallback, not authorized for this run) | 5 | 2, balanced across cameras | none under a cap of `7`; one absence row per matrix camera remains inconclusive |

Before the first submission, write the planned charge per camera in the private
record. Mark each planned absence row `not-run`, fill its target, declared
witness and charged camera, and set `recheck_console_get=yes`. Then check it with
`python tools/issue21_witness_check.py /path/outside/checkout/absence.csv --planned --cap 8`; the assignment
must use valid witnesses and balance charges at eight per camera. For example,
use cyclic `T3` targets, `T2` witnesses on the next camera, `T3` witnesses on
the matrix camera itself, and `T4` witnesses on that same camera outside the
target window. For `T2` and `T3`, a witness must differ from the queried camera.
Record a row that would need a second
attempt as observed instead of resubmitting it.

1. Create or identify the approved controlled event. Wait for its normal
   worker/intake path; do not fabricate a crop, callback, or index entry.
2. Record the intake/worker result for that exact event. A refusal, queue
   failure, duplicate, or missing index result is an outcome, not a reason to
   expand the run.
3. At the correct camera and date scope, submit the predeclared positive text
   query once at the frozen text threshold. Record the submitted scope and threshold,
   exact integer returned count and target position (if found) in the private
   worksheet, whether each result remains in scope, and whether selecting the
   returned result plays the recorded passage. Use count and rank buckets only
   in the sanitized Phase-5 record. A returned hit that does not open the expected event is a recorded
   failure, not a partial pass.
4. At the frozen text threshold, submit the positive text query once with the
   predeclared different enrolled camera. Record the wrong-camera count bucket
   and any broadening.
5. At the frozen text threshold, submit the positive text query once with the
   predeclared disjoint half-open date range on the target camera. Record the
   disjoint-date count bucket and any broadening.
6. Restore the declared matrix camera and date window (the scope used in step 3),
   then, at that unchanged scope and the frozen text threshold, submit the
   known-absent text query once. Do not carry the disjoint range from step 5
   into this row. Record every request and any automatic broadening.
7. Run image search from the controlled event's Protect thumbnail at
   the frozen image threshold. Record the image-rank bucket, original-event-navigation
   result, and the Key's image-query counter with any recorded image failure. Read
   the counters immediately before and after the row: they reset on every Key
   restart, so a reading taken after a restart evidences nothing. Do not export the
   thumbnail.
8. Submit the harmless synthetic negative image once at the same camera/date
   scope and the frozen image threshold. Record its count bucket and any image
   encoding failure or broadening. Clear the UI query afterwards; this is not
   evidence that a controller-side temporary upload was deleted.
9. Reload the relevant Protect view, perform only the approved controlled Key
   restart, recheck the locked identity, and repeat the predeclared positive
   text readback once at the frozen text threshold.

Never exceed the adopted per-camera cap of `8` (ledger A: four rows, two incoming
rechecks, one own-`T4` recheck, one restart readback). The two image uploads are a
separate cap and are not consumed by these rows. The remaining budget is not an
invitation to investigate or tune — there is no headroom at 8. Stop rather than
extending the matrix if the safety, budget, provider-boundary, profile-identity,
or controller-health precondition fails.

## Protect 7.4.114 operational notes

These are properties of the tested console, not relaxations of the matrix:

- **Thresholds** come from the version contract: `30` text, `70` image for
  `7.4.114`; `50`/`70` for `7.3.74`. Never move them between rows.
- **Scope is verified per row.** `searchCondition` does not echo `minSimilarity`
  or `cameras`; check every returned row's camera and time bounds. An absent echo
  is not a broadening.
- **Counters undercount.** The Key's `queries` counter does not increment once
  per submitted search; keep the submission count in the private worksheet.
- **Wrong-camera controls must be concept-level.** At `30`, attribute words
  inside a class score any crop of that class (observed `35–47`). Predeclare a
  control camera whose indexed content lacks the positive concept and verify that
  from the label inventory before submitting; if none exists, record the camera
  as inconclusive instead of running a meaningless row.
- **This build exposes no crop step.** The console serves one fixed scene thumbnail
  per event and the by-image upload path takes no region or crop parameter, so the
  row is submitted from that thumbnail as it stands; there is no cropped variant to
  compare against. An object occupying a small fraction of the square is recorded as
  a limitation of the exposed input, not as a procedure error. On a build that does
  expose a crop control, use it and treat an uncropped submission as inconclusive
  rather than a failure.
- **Image search is `IMAGE_SEARCH`, not `detection-nls`.** The upload goes to the
  console's by-image path. Record the Key's image-query counter and any image
  failure around each row. A single probe showed the counter increasing by one
  across a search, but it resets on restart, so only a reading taken across the row
  itself is meaningful; a per-search increment was not established for every path.
- **Console writes need `X-Csrf-Token`**, returned by the login response header;
  reuse one persisted session rather than logging in per row (login is
  rate-limited).
- **There is no separate calibration budget.** The contract allows two image
  uploads per camera, and a calibration upload is an image upload: spending one
  leaves that camera a single matrix image row, so the `I1`/`I2` pair is only
  available to a camera that spends neither upload on calibration. Plan calibration
  elsewhere or not at all. Where a calibration upload was made in addition to the
  pair, record it as an over-cap deviation — it is not authorized retrospectively,
  and restarting the Key does not restore the upload budget.

## Decision and stop rules

Treat any of the following as a recorded failure or inconclusive outcome, as
specified by the contract:

- the controlled event does not complete the normal path;
- the positive text result is not top five at the frozen text threshold, or the
  returned result does not play the recorded passage;
- an absent-text, wrong-camera, or disjoint-date check has a result at the frozen text threshold;
- Protect broadens the threshold **or widens the camera/date scope automatically**
  on an absence row — that row is recorded **inconclusive**, neither a pass nor a
  filter failure, and is not resubmitted;
- a result simply escapes the declared scope under unchanged filters, or a
  positive row is broadened — that is a failure; stop the camera;
- the positive image is not rank one at the frozen image threshold or does not navigate to the
  original event;
- the synthetic image negative has a result, is broadened, or cannot be
  encoded; or
- restart changes the locked identity, loses the expected readback, or leaves
  an unexplained failure.

Do not lower thresholds, mix CLIP with E5 or another vector space, add a
query-specific filter, change labels, post-filter results, mutate the index,
or treat HTTP success/counters/capability flags as acceptance. Preserve the
historical broad `train` false positive if it occurs; do not hide it.

## After the home run

1. Keep the private raw working record out of the repository. Preserve pass,
   fail, error, and inconclusive outcomes exactly as observed.
2. Decide whether the Phase-4 result is complete for all three cameras. A
   partial or failed run is still useful evidence but is not broad native
   acceptance.
3. For Phase 5, create a new dated sanitized evidence record. Include only:
   procedure date/timezone; source commit; version/profile/encoding identity;
   thresholds; automatic-broadening status; per-camera outcome and
   direct/automatic request counts; rank/count buckets; navigation result;
   restart result; failure categories; and limitations.
4. Review the evidence for private information before adding it to Git. Do not
   overwrite historical evidence or state general retrieval quality, full
   version coverage, temporary-upload deletion, or hardware equivalence.
5. Run the relevant documentation checks, then make a separate local commit
   for the sanitized Phase-5 evidence. Do not push unless the owner explicitly
   requests it.
