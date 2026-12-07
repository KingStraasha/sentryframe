# Protect 7.4.114 Find Anything compatibility probe — 2 December 2026

**Status: `needs_evidence` (exploratory compatibility observation only — not Issue #21 Phase-4 acceptance).**

This record preserves sanitized observations from an owner-authorized compatibility probe and read-only LXC runtime audit on a UNVR-Instant running UniFi Protect `7.4.114`. Private working records (addresses, credentials, pins, camera/event/object/upload identifiers, raw queries, timestamps, media, and response payloads) remain outside the repository.

## Probe context and environment

| Item | Observed value |
| --- | --- |
| Probe completion | 2026-12-03T03:27Z (controller timezone `America/New_York`, UTC-05:00) |
| Read-only LXC audit | 2026-12-03T03:38Z |
| Hardware / controller | UNVR-Instant running UniFi Protect `7.4.114` (`nvr.version`) |
| Source revision at probe start | `abf9036` (clean worktree) |
| Source revision at probe completion | `f11b640` (local operator-approved override adding `"7.4.114"` to `UNVERIFIED_OVERRIDE_VERSIONS` in `src/aikey/protocol.py`; **not** merged into `main`) |
| Active CLIP profile | `clip-basic-v1`, `clip-ViT-L-14`, `768` dims, `cosine`, `local-clip-onnx` |
| Preprocessing / tokenizer | `clip-rgb-shortest224-bicubic-center224-meanstd-v1`, `checkpoint-tokenizer-json-lowercase-context77-v1`, `text_policy: literal` |
| Locked encoder revision (64-hex) | `77d5c9711edb956c6b79c98d127d9c43a36fb7bc88174af12ac6892ef101bdb6` |
| Locked profile fingerprint (64-hex) | `b53d3859f2d78a92ae8843e10e5feee5023326b64ec061f63791f01312c98200` |

## Protocol-gate and runtime behavior

- **As shipped (`abf9036`)**: Adoption succeeded and search, database, and STT were not gated. `local-aikey check` reported `native_compatibility: needs_evidence`, refused `worker.continuous` without caption evidence, and emitted `WARNING aikey.device: Controller version has no compatibility evidence (unknown)`.
- **With local opt-in override (`f11b640`)**: `local-aikey check` reported `errors: {}`, `search_enabled: true`, `database_enabled: true`, and `native_compatibility: needs_evidence` with the same runtime warning. The override admits the version; it does not supply compatibility evidence.
- **LXC runtime audit**: Container image, host worktree, and `aikey-clip.service` (`127.0.0.1:8180`) all executed `f11b640` with owner-only state permissions (`600` files, `700` state directory, `umask 0022`). `aikey-clip.service` returned `768`-d L2-normalized vectors (`L2 norm = 1.0`). PostgreSQL `ramDetections.embedding` contained `2` rows, both `768`-d, with no mixed or legacy vectors.
- **Separate / inactive paths**: `embeddings` (`127.0.0.1:8081`, `intfloat/multilingual-e5-small`) had no listener (`smartDetectSessionsSearch` / `smartDetectUnitsSearch` empty, untested). One of three registered cameras reported `caption_ineligible` (`legacy_ingress_needed`).

## Observed contract behavior vs. Protect 7.3.74 (`clip-basic-v1`)

- **Preserved**: `GET detection-nls?searchText=` endpoint, top-level response envelope (`detections`, `searchCondition`, `summary`), and `768`-d `clip-ViT-L-14` `txtEmbed` from `NL_PARSE`. No automatic threshold or scope broadening was observed.
- **Material delta — integer `minSimilarity` and CLIP score range**: `minSimilarity` accepts an integer `0–100` percentage (fractional values returned HTTP 400). At `minSimilarity=50`, `GET detection-nls?searchText=` returned `detections: []`. At `minSimilarity=0`, the same query returned `2` `person` detections on the expected camera with `vectorSimilarity` scores in the `27–40` range. Thus, the frozen `7.3.74` Phase-0 threshold (`50`) filters out healthy CLIP matches on this console.
- **Material delta — search mode and detection fields**: `searchCondition.searchMode` reported `"hybrid"` (undefined in the `7.3.74` contract). Detection rows included `vectorSimilarity`, `order_idx`, `thumbnailId`, and `objectId`.
- **Material delta — image search transport**: `detection-nls` rejected multipart POST and JSON image/thumbnail/object ID bodies with HTTP 403, and `GET ?imageId=` failed schema validation. Protect's path is a search-socket `IMAGE_SEARCH` request (`imgUri` -> `.../internal/files/RECOGNIZE_IMAGE/...`, returning `{imgEmbed: 768}`). A synthetic image check at `minSimilarity=70` returned HTTP 403; end-to-end image search remains **unproven**.
- **Caption observation**: Live captions appeared as a `ramDescription` string on `smartDetectZone` events (outside the `7.3.74` caption contract).

## Probe deviations, blockers, and limitations

- **Not Phase-4 acceptance**: `7.4.114` is outside the frozen [7.4.114 contract](../planning/issue-21-find-anything-phase-0-protect-7.4.114.md) (`Protect 7.3.74 only`), `protocol.py` was locally modified mid-probe (`f11b640`), and approximately `12` console searches were run (exceeding the 2-query probe cap).
- **No `7.3.74` baseline on this hardware**: Integer-percent `minSimilarity` and `searchMode: "hybrid"` cannot be attributed exclusively to `7.4.114` without a `7.3.74` comparison on the same hardware.
- **Missing evidence before a `7.4.114` Phase-0 freeze**:
  1. Pre-agreed `7.4.114` integer `minSimilarity` threshold for text search (calibrated *before* Phase 4, paired with absent/wrong-camera/disjoint-date negative controls).
  2. UI-initiated `IMAGE_SEARCH` (`search-socket`) procedure and threshold for positive/negative image controls.
  3. Explicit scoping of `searchMode: "hybrid"`, `ramDescription`, and inactive E5 session search (`:8081`).
