# Protect 7.4.114 CLIP score and image-crop calibration — 3 December 2026

**Status: `calibration` — threshold and control-design input only. Not Issue #21
Phase-4 acceptance evidence.**

This record preserves the sanitized score measurements used to freeze the
[7.4.114 Phase-0 contract](../planning/issue-21-find-anything-phase-0-protect-7.4.114.md).
Private material (controller address, credentials, pins, camera/event/object IDs,
raw queries, timestamps precise enough to locate an event, thumbnails, response
payloads, embeddings) remains outside the repository.

## Context

| Item | Value |
| --- | --- |
| Procedure date | 2026-12-03 (`America/New_York`, UTC-05:00) |
| Hardware / version | UNVR-Instant, Protect `7.4.114` (explicit operator opt-in) |
| Source revision | `f11b640` (deployed `src` tree equal to `f11b640:src`) |
| Profile / encoding | `clip-basic-v1`, `clip-ViT-L-14`, 768 d, cosine, `clip-rgb-shortest224-bicubic-center224-meanstd-v1`, `text_policy literal` |
| Encoder identity | revision `77d5c971…bdb6`, fingerprint `b53d3859…8200`, unchanged across the measurements and a Key restart |
| Method | Native text rows through the console's `detection-nls` endpoint; image rows through the console's own `detection-search/by-image` endpoints; independent re-embedding through the pinned local CLIP service (`/v1/image`) against the stored index vectors. No index mutation, no profile change. |

## Text matrix observations

| Row class | Observed `vectorSimilarity` band | Outcome at 30 | Outcome at 50 |
| --- | --- | --- | --- |
| Positive, class-level phrase on the target camera | 39–47 | top-five hit on all three cameras | `[]` on all three |
| Absent concept (out-of-vocabulary scene) | no rows | 0 | 0 |
| Disjoint half-open date window | no rows | 0 | 0 |
| Positive phrase scoped to a different camera holding its own same-class crop | 35–46 | 1–3 rows | 0 |

The class-level rows show that attribute words inside a class do not separate
cameras: a phrase naming one camera's clothing still scores any other camera's
person crop in the same band. All wrong-camera rows were below `50`, which is why
the committed `7.3.74` value of `50` and the `7.4.114` value of `30` disagree
about the wrong-camera control rather than about retrieval quality.

## Image search observations

Each console object thumbnail was re-embedded locally and compared (cosine) with
the stored index vector for the same object; the console's own reported top
similarity was reproduced to within `0.004` on the passing camera, confirming
both paths use the same encoder and preprocessing.

| Camera alias | Cosine, whole console thumbnail | Cosine, tight centre crop of the same thumbnail | Console result at 70 |
| --- | --- | --- | --- |
| C1 | 0.927 | 0.925 | rank 1, similarity 93 |
| C2 | 0.594 | 0.743 | 0 rows |
| C3 | 0.682 | 0.890 | own object below threshold; two other crops at 70/74 |

Interpretation: the Key indexes the detection crop of each object, while the
console's object thumbnail is a wider frame around the same detection. On
loosely framed cameras the two differ enough to fall under `70`. A crop close to
the detection box restores `0.74–0.89`, i.e. the image control depends on the
UI upload dialog's crop step, not on encoder quality.

## Consequences frozen into the contract

1. Text threshold `30`; none of the tested text queries reached `50`.
2. Wrong-camera controls must be **concept-level** and verified against the label
   inventory before the run; attribute-level controls are inadmissible at `30`.
3. Positive image rows must use the UI crop step; an uncropped thumbnail
   submission is recorded as an inconclusive variant.
4. `searchCondition` does not echo threshold or cameras, so scope is verified per
   returned row, and the Key's `queries` counter is not a submission count.

## Limits of this record

Calibration only: it does not establish retrieval quality, coverage, hardware
parity, controller temporary-upload deletion, or acceptance for any version other
than the tested one. The 3 December exploratory matrix that produced these ranges
is preserved in the owner's private record and is not acceptance evidence; the
contract requires a fresh owner-run matrix with counters reset to zero.
