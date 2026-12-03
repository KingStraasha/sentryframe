# Protect 7.4.114 — Find Anything Phase 4 run record (2026-12-03)

Sanitized record of the bounded native acceptance run for basic Find Anything on
Protect `7.4.114` (UNVR-Instant). Cameras appear only as `C1`, `C2`, `C3`; no
controller addresses, object/event identifiers, thumbnails or response payloads
appear here. The detailed working record is private and not committed.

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
beige jacket") cannot separate cameras at threshold 30 — that is what the earlier
run measured (false hits at 36–46). This run therefore used **class-orthogonal
concepts**, one per camera:

| Alias | Concept | Query class | Controlled event | Wrong-camera control | Control kind |
| --- | --- | --- | --- | --- | --- |
| C1 | vehicle | vehicle phrase | passing car on the roadway | C2 | class-distinct (C2 has no vehicle rows at any time) |
| C2 | animal | animal phrase | dog pass at the camera | C1 | scope-isolation (C1 holds persons, zero animals in window) |
| C3 | animal | animal phrase | dog pass at the camera | C1 | scope-isolation (same) |

Preconditions were verified from the index before submission: C1 animal rows in
the run window = 0; C2 vehicle rows at any time = 0.

## Results

`n` = returned rows, `rank` = position of the controlled event, `sim` = top
similarity. Every returned row was inside the declared camera **and** the declared
half-open window.

| Row | C1 | C2 | C3 |
| --- | --- | --- | --- |
| T1 positive text | pass — n=2, rank 2, sim 42 | pass — n=1, rank 1, sim 40 | pass — n=1, rank 1, sim 46 |
| T2 absent text | pass — 0 | pass — 0 | pass — 0 |
| T3 wrong camera | pass — 0 | pass — 0 | pass — 0 |
| T4 disjoint date | pass — 0 | pass — 0 | pass — 0 |
| I1 positive image (70) | **fail — 0** | pass — rank 1, sim 77 | pass — rank 1, sim 87 |
| I2 synthetic negative | pass — 0 | pass — 0 | pass — 0 |
| R1 after restart | pass — n=3, rank 3, sim 42 | pass — n=1, rank 1, sim 40 | pass — n=1, rank 1, sim 46 |

**17 of 18 matrix rows pass.** The wrong-camera control — which failed for all
three cameras in the attribute-based run — is zero on all three cameras here.

`searchCondition` echoed `searchMode: hybrid` on hit rows and `vector` on miss
rows; it echoed the window bounds but no threshold and no camera. No broadening
was observed in any row.

### R1 note

C2 and C3 reproduced exactly (same count, rank and similarity). C1 returned one
extra vehicle row after the restart because a further car entered the index
between T1 and R1 — the controlled event's rank moved 2 → 3 while its similarity
stayed 36 and the top similarity stayed 42. The change is index growth from live
traffic, not a restart effect.

## Why C1's image positive failed (measured, not inferred)

The Console exposes only a fixed 360×360 scene thumbnail per event; `width`
overrides are ignored, and there is no per-object crop endpoint. The by-image
upload path has no region or crop parameter, so the whole 360 px scene is
embedded. The index row, by contrast, is a crop of the native-resolution frame.

Measured offline against the stored vector (local CLIP service, no console
submission):

| Uploaded image | cosine vs stored row |
| --- | --- |
| 360×360 scene thumbnail | **0.5624** |

0.5624 is below the frozen image threshold of 0.70, so the row cannot pass on this
build for an object that does not dominate the frame. It passes on C2 and C3
(0.77, 0.87) precisely because the animal fills the thumbnail there. This is an
interface/asset limitation of the native image path, not a model, threshold or
configuration fault.

## Configuration changes made before the run (all disclosed)

1. **Key worker media budget** — `worker.max_video_duration_ms` 120000 → 30000 on
   the Key, backed up, applied before the run. Cause: a 62.3 s controlled event
   failed intake with `HTTP response exceeds configured byte limit`; events up to
   120 s were fetched whole and a 4K export exceeded the 100 MB cap, producing
   zero index rows. After the change, 62.1 s and 56.4 s events indexed normally as
   30 s windows.
2. **C1 smart detection** — `vehicle` and `licensePlate` enabled on the camera by
   the owner; they were supported but not enabled, so no passing car could have
   produced a vehicle event (7-day census: person 58, face 38, vehicle 0).
3. **C1 detection zone** — extended by the owner onto the near roadway so a
   passing car can be classified at all. The motion zone was not changed.

## Deviations

- The UI has no image-search affordance in this build (no search-from-thumbnail
  action; drag-and-drop requires a native file drag the operator could not
  perform). Image rows were therefore originated through the Console's own
  `detection-search/by-image` endpoints with the thumbnail held in memory. Not a
  substitute path: same endpoint the UI uses, but browser rendering and
  original-event navigation remain unverified.
- A pre-run calibration attempt uploaded the 360 px scene thumbnail rather than an
  object crop and returned zero; it was retracted as a method error and is not
  counted as a matrix row. It is the measurement source for the 0.5624 figure.

## Verdict

**Text acceptance: pass, all three cameras** (positive rank ≤ 5, absent/disjoint/
wrong-camera all zero, all rows in declared scope).

**Image acceptance: pass on two of three cameras.** C1's positive image row fails
for a measured interface limitation that no threshold or configuration change on
this build can fix; it needs either a native-resolution crop source or a region-
aware by-image path.

This is a bounded, partial acceptance: Find Anything text search is usable and
scope-correct across cameras at 7.4.114; image search is usable where the object
dominates the frame.
