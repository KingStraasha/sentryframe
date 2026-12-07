# Issue #21 Phase-0 acceptance contract (Protect 7.4.114 / UNVR-Instant)

**Status: `frozen` for the next bounded owner acceptance run.** Frozen by the
installation owner on 3 December 2026 after the 2 December compatibility probe
and the 3 December CLIP score/output calibration, and amended on 5 December 2026
with the retrieval/filter separation and the **ledger-A** submission budget
(console witness rechecks, per-camera cap `8`). This contract extends the
native search matrix to Protect `7.4.114` on UNVR-Instant; it does not replace
or relax the frozen `7.3.74` acceptance criteria. A phase-4
run on `7.4.114` is valid only under this document, and only as a bounded native
observation of the tested version, profile, camera scope and conditions.

It is a test plan, not acceptance evidence. Camera, event, object and query
mappings remain in the owner's private working record and are never committed.

## Basis for the frozen values

The [2 December compatibility probe](../evidence/protect-7.4.114-find-anything-probe-20261202.md)
and the [3 December score calibration](../evidence/protect-7.4.114-clip-score-calibration-20261203.md)
established, on this hardware:

- `minSimilarity` is an integer `0–100` percentage (fractional values are rejected);
- healthy `clip-ViT-L-14` text-to-crop `vectorSimilarity` scores sit in the
  `27–47` band on these cameras, so `minSimilarity=50` filters out healthy
  matches and returns `[]`;
- `searchCondition.searchMode` reports a mode (`"hybrid"` on matched phrases,
  `"vector"` on zero-result queries) that is not defined in the `7.3.74`
  contract;
- image search is the search-socket `IMAGE_SEARCH` flow, not `detection-nls`;
- the console does not echo `minSimilarity` or `cameras` in `searchCondition`,
  so declared scope must be verified against every returned row.

The integer `minSimilarity` and CLIP score band cannot be attributed
exclusively to `7.4.114` without a `7.3.74` baseline on the same hardware; this
contract therefore claims nothing about other versions.

## Fixed compatibility contract

| Item | Frozen value |
| --- | --- |
| Native acceptance target | Protect `7.4.114` on UNVR-Instant only |
| Continuous-caption version gate | Explicit operator opt-in override (`UNVERIFIED_OVERRIDE_VERSIONS` in `src/aikey/protocol.py`). The override admits the version for continuous-caption configuration and inventory only; it does not supply compatibility evidence, and every run under it must be recorded as opt-in. |
| Native index-session gate | Separate from the override, and separate from the console Find Anything feature this contract measures. `NativeIndexSession.__aenter__` (`src/aikey/index_native.py`, used by native pairing and the index commands) checks the controller's reported version through `is_supported_protect_version()` **without** passing `allow_unverified`, so neither `UNVERIFIED_OVERRIDE_VERSIONS` nor `allow_unverified_controller_version` can admit that session. Unless `7.4.114` is in the validated set it fails at start with "The native index controller version is unsupported". |
| Basic search profile | `clip-basic-v1` |
| Paired text/image model | `clip-ViT-L-14` |
| Vector contract | 768 finite, L2-normalized values; cosine similarity |
| Preprocessing | `clip-rgb-shortest224-bicubic-center224-meanstd-v1` |
| Tokenizer / text policy | `literal` (`checkpoint-tokenizer-json-lowercase-context77-v1`) |
| Encoder identity | `revision` `77d5c9711edb956c6b79c98d127d9c43a36fb7bc88174af12ac6892ef101bdb6` and profile `fingerprint` `b53d3859f2d78a92ae8843e10e5feee5023326b64ec061f63791f01312c98200` locked in `search-profile.json` before the run and unchanged through reload and restart |
| Fixed text threshold | `30` (integer `0–100`; frozen before the run, never changed mid-run) |
| Fixed image threshold | `70` (integer `0–100`; frozen before the run, submitted through the UI `IMAGE_SEARCH` path) |
| Camera matrix | Three independently enrolled index-camera aliases: `C1`, `C2`, `C3` |
| Provider boundary | Text, object crops and image-search bytes use only the configured local CLIP service (`local-clip-onnx`); no provider fallback |
| Declared out of scope | `ramDescription` captions; inactive `multilingual-e5-small` (`:8081`) session search; model-quality claims beyond the observed rows |

## Witness rule

A zero result is evidence only to the extent that a search ignoring the tested
filter would have returned something. Every absence-based row — absent text,
wrong camera, disjoint date — is therefore admissible only if it has a
**witness**: a crop that the positive query scores at or above the frozen
threshold, positioned where a filter-ignoring search would have returned it.

The witness is verified twice: at predeclaration, from the label inventory
(`ramDetectionLabels` / `ramDetections`); and again immediately before the row is
submitted, because the index changes under the run — controller row cleanup
deletes indexed rows, and the positive row's own crop can age out between rows.
A row whose witness is missing or no longer indexed at submission time is
recorded as **inconclusive**, never as passed. Each row records its witness set
in the private worksheet.

## Retrieval and filter separation (2026-12-05)

Retrieval quality and filter correctness are recorded as different questions, one
change at a time, on one known indexed event with the frozen query, profile and
threshold:

1. **R0 — positive baseline.** Correct camera and declared window at `30`. The
   event must be returned, must appear among the returned detections, and
   selecting the result must play the recorded passage. Navigation is a required
   observation here, not something inferred from a hit.
2. **F1 — camera filter only.** The identical query, window and threshold with
   only the searched camera replaced by the predeclared control camera.
3. **F2 — time filter only.** The identical query, camera and threshold with only
   the window replaced by the predeclared disjoint half-open range.

`F1` is the wrong-camera row and `F2` the disjoint-date row; they are submitted
once and are not rescored as separate rows. Each row is recorded independently: an
`R0` pass does not make `F1` or `F2` pass, and an `F1`/`F2` pass evidences filters,
not retrieval quality.

`top five` is defined against the measured ordering. `order_idx` is time-ordered,
not similarity-ordered, and a window typically returns one to seven detections, so
each row records the returned count, the target's returned position and its
`vectorSimilarity`; the target is within the top five when it appears among the first
five returned detections, even when the response contains more than five.

Text and image evidence are not interchangeable. A text pass does not satisfy the
image clause, and console-originated by-image rows do not evidence the Key's
`IMAGE_SEARCH` socket path.

### Submission ledger

Every submission targets exactly one camera, and the cap is charged to the camera
the request is aimed at, not to the camera whose row is being run. Per camera the
matrix therefore costs: its own four rows (`R0`, `T2`, `T3`, `T4`), the `T4`
witness recheck (that witness sits on the target camera, outside the window), the
`T2` and `T3` rechecks (which aim at other cameras), and the single post-restart
readback.

Arithmetic, before any assignment is chosen: three cameras × (4 rows + 1 own-`T4`
recheck + 1 restart readback) = 18, plus six rechecks aimed at other cameras =
**24 submissions across three cameras**, an average of 8 per camera. A
seven-per-camera cap therefore cannot hold if every witness recheck is a console
request. Two admissible ledgers:

| Ledger | Rechecks | Charge per camera | Cap consequence |
| --- | --- | --- | --- |
| **A — console rechecks (adopted 2026-12-05)** | `detection-nls` GETs at `30`, each charged to the witness camera | 5 direct + 3 balanced witness rechecks = **8**; for example, use cyclic `T3` targets, next-camera `T2` witnesses, matrix-camera `T3` witnesses and same-camera `T4` witnesses outside the target window | the per-camera cap is **`8`** for this run; there is no headroom at all |
| B — local rechecks (fallback only) | local index plus the pinned text encoder, diagnostic only; console confirmations only within the spare budget | 4 rows + 1 restart readback = **5**, leaving 2 spare per camera for console confirmations | the frozen `7` would stand, but only **two of the three** absence rows per camera could carry a console witness; the third would be inconclusive |

A full nine-row acceptance therefore needs ledger A and the raised cap. Ledger B
bounds the claim to six qualified absence rows and three inconclusive rows, and
makes the first acceptance criterion untickable for this profile on those three
camera/row pairs.

The installation owner adopted **ledger A** on 2026-12-05 and the choice is
recorded verbatim in the private worksheet. Under ledger A, if a camera's control
camera is forced by the physical layout and the assignment cannot be balanced, the
run is over budget: record the affected rows as inconclusive rather than exceed
the cap. Ledger B would require separate authorization; do not silently substitute it.

Either way the private predeclaration must state the planned charge per camera,
and `tools/issue21_witness_check.py` enforces it: it sums each camera's own rows,
every console recheck charged to it, and the restart readback, and reports any
camera above the cap. The tool takes `--cap` and `--restart-readbacks` so the
chosen ledger is checked as written.

## Control-design rule

At `minSimilarity=30`, a class-level text query matches any crop of that class
regardless of attribute words: measured scores for "person" phrasing against
any person crop span `35–47`, so colour, clothing or similar attribute words
cannot separate cameras. Attribute-level controls are therefore not admissible
under this contract.

For each camera, the positive text query must name a **concept** that is absent
from the wrong-camera target's indexed content **within the predeclared control
window**. The absence is verified from the label inventory (`ramDetectionLabels`
/ `ramDetections`) at predeclaration time, before any row is submitted.

Class absence is necessary but not sufficient. At `30` a crop of a *different*
class can still score at or above the frozen threshold for the positive query,
and a correctly scoped search would return it. The target camera must therefore
also hold no crop that the positive query scores at or above the frozen
threshold; where one exists, the row is recorded as inconclusive rather than
failed.

Where the physical layout makes a class-distinct control camera impossible — for
example when only one camera can see a vehicle, or when every controllable class
is already present on the other enrolled cameras — the control window may be
predeclared so that the control camera holds rows of other classes but none of
the positive class. That row is recorded as a **scope-isolation control**, not as
a class-discrimination control, and its claim is limited to the boundaries a
witness covers: it shows that the search did not return rows from the target
camera when at least one other enrolled camera held a witness. It does **not**
show that an off-scope camera holding no witness was excluded, because a search
that wrongly included such a camera would also have returned zero; those
boundaries are recorded as **untested**, not as passing. The phase-5 record
states which kind each row was and which boundaries its witnesses covered.
Neither is evidence about the time boundary: window isolation is attributed only
to the disjoint-date row.

An empty control window is **not** by itself evidence of isolation: a search that
ignored the camera filter would also return zero if nothing anywhere matched. The
window is therefore admissible only when at least one crop on **another** enrolled
camera inside that same window is one the positive query scores at or above the
frozen threshold — a crop that merely matches the concept but scores below it
would not be returned by a filter-ignoring search either, so it cannot carry the
control. Where no such eligible crop exists, the row is recorded as inconclusive
rather than passed. That witness is re-verified immediately before submission
under the witness rule: a window whose only eligible crop has aged out of the
index by then is inconclusive, not passed.

If neither a class-distinct control camera nor a class-free control window can be
predeclared, the wrong-camera row is **not** run and that camera's acceptance is
recorded as inconclusive. Thresholds and query scope are never adjusted after
seeing a result to manufacture separation.

## Image-control rule

The positive image control runs through the Protect UI `IMAGE_SEARCH` path from
the controlled event's detection thumbnail. What the console exposes is a
property of the build, not a choice: on `7.4.114` each event yields exactly one
fixed 360×360 scene thumbnail (`width`/`height` overrides are ignored) and the
by-image upload path accepts no region or crop parameter, so the submitted image
is the whole scene and cannot be cropped to the detection box. The row is
submitted uncropped and judged on the rows it returns.

Cropping to the detected object is **preferred where the build offers a crop or
region control**, and the input actually used is recorded with the row. The
admissibility rule is scoped accordingly: on a build with no crop control there
is no cropped variant to compare against, so an uncropped row is a test of this
matrix as written, and a zero or low-rank result is recorded as observed — not
reclassified as an inconclusive variant.

The synthetic negative image runs through the same path, scope and threshold and
must return zero results with no encoding failure. Neither row exports the
thumbnail: the image is supplied to the console's own upload path and is not
written to repository or public storage.

## Preconditions specific to this contract

In addition to the private `C1`–`C3` matrix and budget caps defined in this
contract:

1. Confirm `find_anything.retroactive` and the intake queue are settled and not
   replaying before the run.
2. Confirm the profile identity above and the `7.4.114` opt-in build are the
   deployed revision recorded in the private worksheet.
3. Zero the direct-request counters before the matrix: the Key is restarted
   after any calibration upload, and the restart is recorded.
4. Complete any image calibration **before** the matrix. Calibration is not an
   acceptance row and grants no extra upload: there is no separate calibration
   budget, so a calibration upload is one of that camera's two, and a camera that
   spends an upload on calibration cannot also run the `I1`/`I2` pair.
5. Record the wrong-camera concept check from the label inventory in the private
   worksheet.

## Frozen test matrix

| Control | Scope | Required result |
| --- | --- | --- |
| Positive text | Correct camera and date | Predeclared object appears among the first five returned detections at `30`, and selecting it plays the recorded passage |
| Absent text | Same camera and date | Zero results at `30` in both the native request and the UI behavior |
| Wrong camera | Positive text against a concept-distinct different enrolled camera, or a verified class-free window inside another enrolled camera **holding a threshold-meeting witness, re-verified at submission** (scope-isolation; claim limited to witnessed boundaries; the target holds no crop scoring at or above `30` for the query) | Zero results at `30` |
| Disjoint date | Positive text, non-overlapping half-open range on the target camera, predeclared after verifying the range holds no eligible matches, with a threshold-meeting witness outside the range still indexed at submission | Zero results at `30` |
| Positive image | Correct camera/date, UI `IMAGE_SEARCH` from the event thumbnail as the build exposes it — uncropped where no crop control exists, cropped where one does | Same object is rank one at `70` and navigates to the original event |
| Synthetic image negative | Correct camera/date, UI `IMAGE_SEARCH` | Zero results at `70`, no encoding failure |
| Reload/restart | Repeat the positive text readback after an approved normal reload/restart | Same locked profile identity, top-five result and navigation behaviour |

Every absence-based row is verified at predeclaration **and** again at
submission, and is never inferred from a zero result: the control window is
checked for a threshold-meeting witness on another camera, the wrong-camera
target for any crop the query scores at or above the threshold, and the disjoint
range for eligible matches on the target camera plus a witness outside it that is
still indexed. A zero from a row whose witness is missing or stale proves nothing
and is not recorded as a pass.

The maximum planned direct activity per camera is `8` under the adopted ledger A
(four rows, two incoming rechecks, one own-`T4` recheck, one post-restart
readback), plus two image uploads. Controller-initiated automatic requests are
excluded from the cap but are still recorded.

## Interpretation rules

- `searchCondition` on `7.4.114` does not echo the threshold or the camera set.
  A declared scope is verified by checking every returned row's camera and time
  bounds; an echo is not evidence of scope and its absence is not a broadening.
- The Key's `search.queries` counter does not increment once per submitted
  search and undercounts direct activity; submissions are counted in the
  private worksheet. Counters alone are not acceptance evidence.
- `searchMode` values are recorded as observed. A change of mode between a hit
  row and a zero-result row is not by itself an automatic broadening.
- Threshold broadening and every other automatic scope change are recorded as
  **`inconclusive`** on an absence row: the submitted threshold did not decide the
  row, so it is neither a filter pass nor a filter failure. On a positive row a
  broadening invalidates the row and the camera stops; it is never restated as a
  pass. In both cases the browser-initiated requests are counted and kept
  separate from the direct submissions.
- Do not change the profile, encoder revision, preprocessing or tokenizer to
  make a row pass; that invalidates the fingerprint and the index generation.
- Do not post-filter results, add query-specific rules, or remove a
  wrong-camera/wrong-date row before judging scope behavior.

## Phase gates

1. This contract is committed before the run, with no `TBD` fields. **Done.**
2. Run phase 4 on the clean committed revision with explicit owner
   authorization and a private working record.
3. Publish phase 5 as a new dated, sanitized evidence record that preserves
   every pass, fail, error and inconclusive outcome, and states the opt-in
   version gate and the crop/threshold limitations above.
4. Post-run corrections (2026-12-03) separate the native-search admission rule
   from the continuous-caption override, restate control admissibility in
   threshold terms, describe the image control as the build actually exposes it,
   and add the witness rule: every absence-based row needs a threshold-meeting
   witness that is still indexed when the row is submitted. They correct the
   contract's description; they change no observed result and no recorded
   outcome.
5. Post-run corrections (2026-12-05) add the retrieval/filter separation
   (`R0` baseline with a required navigation observation, then camera-only `F1`,
   then time-only `F2`), define `top five` against the measured time-ordered
   `order_idx`, record an absence-row threshold broadening as `inconclusive`
   rather than a pass or a failure, and state the submission ledger. The original seven-per-camera cap was
   superseded by the ledger A decision below. They add requirements for the next run; they
   do not regrade the 3 December rows.
6. Ledger decision (2026-12-05): the installation owner adopted **ledger A** —
   console witness rechecks at `30`, per-camera cap raised from `7` to **`8`**,
   balanced witness assignment, no retry headroom. The checker enforces `8` by
   default; a run that cannot be balanced is recorded inconclusive rather than
   over-cap. Ledger B remains a documented fallback with a reduced claim and is
   not authorized for this run.
