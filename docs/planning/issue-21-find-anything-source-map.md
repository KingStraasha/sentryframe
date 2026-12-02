# Issue #21 Find Anything source map

This map describes the current public-source paths for basic Find Anything
(`clip-basic-v1`) and native image search. It is a review aid for issue #21,
not a native compatibility claim or a replacement for the owner acceptance
procedure in [the issue-21 acceptance checklist](../acceptance/issue-21-find-anything.md).

The map intentionally names modules, state and fixed boundaries but does not
contain controller addresses, credentials, object IDs, camera names, media,
embeddings or result payloads. Read the dated records in
[Find Anything contract evidence](../evidence/find-anything-contract.md) and
[native search observations](../evidence/native-search-alarm-20261030.md) for
the separately qualified, limited native observations.

## Scope and invariants

Issue #21's implemented basic profile is `clip-basic-v1`:

- `clip-ViT-L-14` text and image encoders return exactly 768 finite,
  L2-normalized values;
- one declared paired image/text encoder identity supplies both the query and
  indexed object vectors;
- cosine is the declared distance metric;
- the profile, model source, revision and preprocessing/tokenizer policy are
  persisted before the service accepts work;
- a different model, revision, dimensions, modality, preprocessing policy or
  vector space is refused rather than padded, relabelled or mixed into the
  existing index;
- query text, frames and search-by-image bytes go only to the configured local
  CLIP service. They are not a vision-provider fallback and are not retained
  by these paths.

The service has a separate `e5-session-v1` path for deep session search. That
path is not an implementation of basic Find Anything and does not make a
384-value E5 vector compatible with the 768-value CLIP index.

## Configuration, startup and capability ownership

| Responsibility | Current source owner | Boundary enforced |
| --- | --- | --- |
| Validate `search.profile` and `find_anything` | `src/aikey/config.py`, `src/aikey/clip.py:validate_find_anything_config` | Only `clip-basic-v1` enables this profile. The CLIP endpoint must be local/private HTTP, camera IDs are bounded, and index/retroactive/reverification options have strict types. |
| Construct services | `src/aikey/runtime.py:Application.__init__` | The search query channel receives the search TLS context; image retrieval receives the controller/control TLS context. |
| Establish startup ordering | `src/aikey/runtime.py:Application.start` | `IndexAuthority` is acquired before configuration validation, listeners, controller connection or worker work. |
| Advertise only served features | `src/aikey/device.py:DeviceService._served_capabilities` | `supportImageSearch` requires enabled `clip-basic-v1`; `supportRecognizeAnything` additionally requires indexed cameras; retroactive processing remains an explicit opt-in. |
| Persist and check profile identity | `src/aikey/embedding_profile.py`, `src/aikey/search.py:SearchService._check_profile` | `search-profile.json` is created or verified without silently replacing a different profile. Only explicitly upgradable historical fields may be added once. |
| Pin encoder revision | `src/aikey/search.py:SearchService.pin_revision`, `src/aikey/clip.py:ClipClient.revision` | A reported CLIP revision is pinned before the query socket is used. Later responses from different weights are refused. |
| Exclude runtime and migrations | `src/aikey/index_authority.py` | A stable, owner-private lock and runtime marker prevent a migration from treating an unavailable runtime as stopped. |

`SearchService.status` and the CLIP server health response expose counters and
fixed failure categories. They do not establish a native result, a stored
object, model quality or provider charges.

## Basic text search flow

1. Protect sends a UCP4 `NL_PARSE` request over the query WebSocket.
2. `src/aikey/search.py:SearchService._run` maintains the verified/pinned
   `wss` channel and passes a binary request to
   `SearchService.handle_message`.
3. For an enabled `clip-basic-v1` profile,
   `SearchService.handle_message` accepts only `NL_PARSE` with the declared
   CLIP model. It rejects other actions/models with an error response and no
   fabricated embedding.
4. `SearchService` calls `ClipClient.embed_text` in `src/aikey/clip.py`.
   `ClipClient` uses a local HTTP client with disabled environment proxy and
   cookies, no redirect following, a response-size bound, and validation of
   model, dimensions, revision, declared encoding and output count.
5. `src/aikey/clip_server.py` receives `POST /v1/text`. It bounds request
   count and text length, applies the declared text policy exactly once, runs
   the paired local ONNX encoder, validates/normalizes every vector, and
   returns model, dimensions, encoding, optional revision and vectors.
6. `SearchService` parses only the documented object/time expressions using
   the controller timezone (`parse_query_filters`) and returns `txtEmbed`
   together with the declared model, dimensions, tags and filters.
7. Protect owns the native vector query and result rendering. The emulator's
   text-query response is not proof that Protect stored an object, applied a
   requested camera/date filter, or rendered a relevant result.

`src/aikey/index_native.py:NativeIndexSession.search` is a separate
read-only verification client. It sends a bounded fixed-threshold
`detection-nls` request, preserves explicit camera/date scope, and does not
post-filter wrong-camera or wrong-time results to turn a failed native filter
into a pass.

## Object indexing flow

There are two current indexing entry paths.

### Live key-moment tasks

1. A bounded Protect `recognizeKeyFrames` task reaches
   `src/aikey/worker.py:JobProcessor`.
2. A configured index camera receives `_index_targets`. It selects eligible
   object regions by tracker and exact detection time, excludes regions outside
   the exported interval, and applies the configured object bound.
3. `JobProcessor._execute` calls `_index_objects` for the selected targets.
4. `_index_objects` obtains the permitted video frame, calls
   `ClipClient.embed_regions`, and builds:
   - `thumbnailTags` for existing smart-detect objects, or
   - `keyMomentsTags` plus `searchSnapshots` for object snapshots Protect must
     create before attaching an embedding.
5. The normal legacy-tagging callback carries the tagged result and any
   generated snapshot images. The local job journal records only safe summary
   counts, not embeddings, image bytes or descriptions.
6. Protect maps the tracker and exact detection timestamp to its own object,
   then owns persistence in its native search/index storage. An HTTP callback
   acknowledgement alone is not evidence of that mapping or persistence.

### Single-event retroactive object crops

1. An explicit, enabled retroactive run can send `multipleImages` tasks.
2. `JobProcessor._normalize_multiple_images` validates one event's bounded
   crop entries, deduplicates by tracker/moment, selects the highest-confidence
   entry, and admits only configured Find Anything index cameras.
3. The job fetches only the controller's approved crop route, sends selected
   crops to local CLIP, and returns `thumbnailTags` keyed by the original
   tracker and moment.
4. `src/aikey/retroactive_intake.py` writes only a bounded private
   observation record of selected/refused/duplicate work. Its status is
   diagnostic; the record is not a native persistence receipt.

Retroactive processing is not a default test mechanism. It can have broad
controller-side effects, so native use requires the integration owner's
explicit approval and the acceptance checklist's single-event limits.

## Image-search flow

1. Protect's own UI uploads an image and sends an `IMAGE_SEARCH` UCP4 request
   to a device advertising `supportImageSearch`.
2. `SearchService.handle_message` routes this request to
   `SearchService._image_embedding`.
3. `_image_embedding` accepts only the configured controller's HTTPS
   media-port URL below `/internal/files/`. It refuses credentials,
   query/fragment components, percent-decoded traversal or control
   characters, percent-encoded path separators, a wrong host or port,
   malformed URLs, redirects and non-200 responses.
4. A distinct verified/pinned controller-media client fetches at most the
   defined image bound, without proxy-environment or cookie-state inheritance.
   JPEG is accepted; PNG is decoded and converted locally; all other content
   fails with a fixed image failure category.
5. The whole image is submitted as one `[0, 0, 1, 1]` region to the same local
   `ClipClient.embed_regions` path used for indexed objects.
6. The response contains `imgEmbed` only after successful validation.
   Failure replies carry no invented vector, and status retains only a fixed
   category such as URI, fetch, format, size, HTTP class or encoder failure.
7. Protect owns the native by-image vector query, result ranking, temporary
   upload lifecycle and result display. The current source does not claim that
   clearing a query deletes the controller-side temporary upload.

The source has no broad native image-readback client equivalent to the
text-only fixed-scope methods in `NativeIndexSession`. Image acceptance is
therefore verified through the authorized native workflow and its sanitized
record, not through a synthetic HTTP response.

## Persistence and data boundaries

| Data or state | Owner/path | What the source does not claim |
| --- | --- | --- |
| CLIP profile identity | `search-profile.json`, guarded by `embedding_profile.py` | The profile does not attest that the named model files are truthful unless a pinned revision is checked. |
| Runtime/migration authority | `.search-index.lock` and `search-index-authority.json` | A lock is not evidence that a migration completed or that native results survived. |
| Temporary text/image request data | RAM in `SearchService` and `clip_server` | These paths do not retain query text, vectors, frame/crop bytes or uploaded image bytes. |
| Last-query status | `src/aikey/search_status.py` | It is a bounded outcome/failure category, not a query log or relevance metric. |
| Worker work record | Worker journal/archive and retroactive intake record | These records are not an index, native event, controller result or media store. |
| Native result/index rows | Protect and its configured search database | The emulator does not treat an HTTP 200, a worker counter or a capability flag as proof that such a row exists. |

For a controlled source export or migration, `src/aikey/index_sources.py`
requires a private, input-hashed archive and checks each object/event/camera
association. That privileged operator path does not obtain permissions,
fabricate joins, or make exported crop bytes suitable for repository fixtures.

## Read-only native verification path

`src/aikey/index_native.py` provides a single-use, authenticated, pinned-TLS
native session for the approved read-only operations:

- bootstrap/version guard;
- exact event reads;
- original thumbnail reads;
- fixed-threshold basic text searches with optional camera/date scope;
- logout acknowledgement.

`src/aikey/index_readback.py` validates a frozen plan before accepting a
readback result. It rejects malformed responses, threshold violations,
out-of-scope camera/date rows, duplicate IDs and failed exact-event reloads.
It never discards a bad sibling row or widens a negative query. The native
result remains limited to the predeclared observations in the plan.

## Test ownership map

| Test module | Principal behavior covered |
| --- | --- |
| `tests/test_search.py` | Query request/reply framing, profile selection, filters, query failures and image-search status behavior. |
| `tests/test_clip_client.py` | Local CLIP response bounds, model/dimension/revision/encoding checks and vector normalization. |
| `tests/test_clip_server_boundary.py` | CLIP server request, multipart, response and local-only boundary handling. |
| `tests/test_clip_native_text_policy.py` | Declared text policy, profile fingerprinting, migration and rollback separation. |
| `tests/test_find_anything.py` | Worker target selection, tracker/timestamp association, callbacks, crop indexing and retroactive admission. |
| `tests/test_index_native.py` | Read-only pinned native-client request bounds, scope preservation and cleanup. |
| `tests/test_index_readback.py` | Frozen text-readback plan validation, ranking/scope checks and exact-event reload requirements. |
| `tests/test_index_rebuild.py` and `tests/test_index_migration_e2e.py` | Staged index identity, rebuild, cutover and rollback boundaries. |

All of these tests use synthetic inputs. Passing them proves source behavior
only. It does not demonstrate native ranking, event association, controller
retention, UI filtering or field retrieval quality.

## Phase-2 synthetic contract coverage

Phase 2 adds or preserves source-level checks, without changing encoder or
threshold policy:

1. Unsupported models/actions and invalid basic `NL_PARSE` text fail with no
   vector or CLIP request.
2. Unsafe, encoded or malformed image URLs fail before a media fetch; redirects
   and size-bound failures stop before local image encoding.
3. The isolated media client has neither proxy-environment nor cookie-state
   inheritance.
4. Invalid fixed-native text, threshold, camera and date scopes do not reach
   the controller endpoint.
5. The existing focused CLIP and worker tests continue to require matching
   model/revision/preprocessing identity and valid tracker, timestamp, crop
   and snapshot associations.
6. The existing profile/text-policy/rebuild tests continue to require staged
   index migration rather than reuse of old vectors.

## Phase-4 native acceptance gate

The owner-operated [issue-21 acceptance procedure](../acceptance/issue-21-find-anything.md)
uses fixed positive/negative queries, camera/date scope, image-search controls
and a restart readback. It records only sanitized aggregates and treats native
automatic broadening, escaped filters, a wrong result or a failed negative as a
failure rather than adjusting the threshold or hiding rows. It requires
authorized hardware and is not run by the source repository or its synthetic
test suite.

Do not answer the native relevance question by changing a similarity threshold,
adding a query-specific exclusion, or replacing a failed vector. The retained
native false-positive observations remain failures until an independently
qualified model/index migration and native readback demonstrate an improvement.
