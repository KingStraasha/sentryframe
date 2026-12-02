# Issue #21 Phase-0 acceptance contract

**Status: frozen for the next bounded owner acceptance run.** This public
contract records the maintainer-requested scope freeze on 2 December 2026. It
is a test plan, not native acceptance evidence. The camera, event, object and
query mappings remain in the owner's private working record and are never
committed.

## Fixed compatibility contract

| Item | Frozen value |
| --- | --- |
| Native acceptance target | Protect 7.3.74 only |
| Basic search profile | `clip-basic-v1` |
| Paired text/image model | `clip-ViT-L-14` |
| Vector contract | 768 finite, L2-normalized values; cosine similarity |
| Preprocessing | `clip-rgb-shortest224-bicubic-center224-meanstd-v1` |
| Tokenizer / text policy | Freeze the active installed `search-profile.json` policy before Phase 4: either `native-short-photo` (`checkpoint-tokenizer-json-native-short-photo-lowercase-context77-v1`, as deployed in the [5 Nov 2026 cutover](../evidence/clip-native-short-query-20261105.md)) or `literal` (`checkpoint-tokenizer-json-lowercase-context77-v1`, the code default). No mid-run policy change; no vendor-equivalence claim. |
| Encoder identity | Installed 64-hex `revision`, `preprocessing`, `tokenizer`, and profile `fingerprint` from `search-profile.json` must be locked before the run and remain unchanged through reload/restart. |
| Fixed text threshold | `minSimilarity=50` |
| Fixed image threshold | `minSimilarity=70` |
| Camera matrix | Three independently enrolled index-camera aliases: `C1`, `C2`, `C3` |
| Provider boundary | Text, object crops and image-search bytes use only the configured local CLIP service; no provider fallback is permitted. |

The selected version and thresholds derive from the existing bounded contract
records; they are not claims that other versions or thresholds are accepted or
relevant. Any change requires a new Phase-0 contract before a result is used
as acceptance evidence.

## Private matrix required before Phase 4

For each alias `C1`–`C3`, the owner must predeclare privately:

- one controlled positive event/object reference and bounded half-open date
  window;
- one positive text query and one known-absent negative text query;
- one disjoint-date control and one wrong-camera control;
- the expected positive object rank (at most five) and image rank (one);
- a harmless synthetic image with no camera or personal content;
- the approved request/upload budget and recovery contact.

The mapping between aliases and actual cameras, queries, event/object IDs,
timestamps, media, upload URLs, results, credentials and browser data is
private. A public record may contain only the aliases, outcome categories,
rank/count buckets and declared version/profile identity.

## Frozen test matrix

Each camera has one attempt for every row unless a safety stop is reached:

| Control | Scope | Required result |
| --- | --- | --- |
| Positive text | Correct camera and date | Predeclared object is in the top five at 50. |
| Absent text | Same camera and date | Zero results at 50 in both the fixed native request and actual UI behavior. |
| Wrong camera | Positive text, different enrolled camera | Zero results at 50. |
| Disjoint date | Positive text, non-overlapping date range | Zero results at 50. |
| Positive image | Correct camera/date, event thumbnail | Same object is rank one at 70 and navigates to the original event. |
| Synthetic image negative | Correct camera/date | Zero results at 70. |
| Reload/restart | Repeat positive text after an approved normal reload/restart | Same profile identity and top-five result. |

The maximum planned direct activity is seven search submissions and two image
uploads per camera, excluding only controller-initiated automatic requests.
Those automatic requests are still recorded and count toward the evidence
narrative. Stop the run rather than extending the matrix if a safety, budget,
provider-boundary, profile-identity or controller-health precondition fails.

## Non-negotiable interpretation rules

- Do not mix CLIP with E5 or any other vector space, pad/coerce vectors, or
  silently mutate the index.
- Do not add a query-specific blacklist/filter, alter labels, or lower a
  threshold after seeing a result.
- Treat UI automatic threshold/scope broadening as a failed or inconclusive
  negative control, never as a passing zero-result search.
- Do not remove wrong-camera/wrong-date rows before judging scope behavior.
- Retain the documented broad `train` false-positive outcome as a quality
  failure. A model-quality result is not a source defect unless a reproducible
  identity, association or scope error is demonstrated.
- A capability flag, callback acknowledgement, counter or HTTP success is not
  native persistence, relevance or original-event-navigation acceptance.

## Phase gates

Phase 3 is source-complete only after its full regression suite passes. Phase 4
requires the owner's explicit authorization and the private matrix above; it
must follow the [owner acceptance procedure](../acceptance/issue-21-find-anything.md).
Phase 5 publishes a new dated, sanitized evidence record and preserves every
pass, fail, error and inconclusive outcome. It must not rewrite historical
failures or mark general retrieval quality/hardware parity complete.
