# Protect 7.4.119 ReID interface observation (20 Dec 2026)

Read-only observation of this site's own Protect 7.4.119 console and its
installed web bundles on the owner's hardware. No AI Key or AI Port firmware
was read, and no inference was triggered for this record.

Source bundles (local copies retained only during analysis, not committed):

- Protect app service bundle `service.js` (12,233,209 bytes),
  sha256 `8ceb28fc57c5d9f2bde4f042c37c60eb6f3abd100ee2d792a1ce4dcad1718e35`.
- Protect player UI bundle `swai-7.4.48.js` (11,651,566 bytes),
  sha256 `c5dd1687b184edd275e8c91c6789b7189f1fbe80f132dcdfa5c8757518c4b72e`.

## Findings

- **Player ReID target.** The app service `requestAi` target map names the
  external processor target for `fetchSegments` as `:7445/segment-video`.
  Its request payload keys are `cameraId`, `timestamp`, `videoUrl` and
  `includeReidEmbedding` (true). The callback is supplied by
  `api.getDeviceUploadPath` (the generic `/internal/camera-upload/<token>`
  upload route), default timeout 15 s.
- **Video export.** Each `segment-video` request carries a `videoUrl` at
  `/internal/aiprocessors/video/export` with `camera`, `channel`, `type=rotating`,
  `start` (timestamp − 5000 ms), `end` (timestamp + 5000 ms), `mute=true`,
  `format=ubv` and `createEvent=false`. The same route accepts the MP4 rewrite
  already used by on-demand caption exports on this installation.
- **Response contract.** `fetchSegmentsResponseSchema` requires
  `{results: [{embedding: number[], bbox: number[], contour: number[][],
  objectType: OBJECT_TYPES}]}` with optional `contours`, `reidEmbedding` and
  `reidModel`. The UI player draws each contour in a viewBox of
  `1000 * aspectRatio` by `1000` after multiplying x coordinates by the aspect
  ratio, i.e. points are 0..1000 per-mille of frame width and height.
- **Legacy search storage.** With `deepUnderstandingSettings.enabled` false,
  `reidentifySearch` caches the frame result and searches the last 24 hours of
  `ramDetections.reidEmbedding` (PostgreSQL `vector(1024)`) using cosine
  distance with similarity limits derived from sensitivity (0.75–0.80).
  The search-host schema also shows `smartDetectObjectGroupReidEmbeddings`
  and `smartDetectSessionObjects.reidEmbedding` as `vector(1280)`.
- **Legacy index storage.** Protect's `saveEventTagging` attaches
  `ramDetections.reidEmbedding` only from `thumbnailTags[].reidEmbed`; the
  `keyMomentsTags`/`searchSnapshots` schema has no `reidEmbed` field. A
  read-only count on this host showed 464 `ramDetections` rows with 768-d
  image embeddings and 0 rows with a ReID embedding, and an empty
  `smartDetectObjectGroupReidEmbeddings` table.
- **Capability.** Protect's external-processor path is used whenever the
  connected AI processor is not built in; the player renders the ReID option
  from camera smart-detect availability and processor connection, not from
  `supportPersonReId`. The AI Key's own `supportPersonReId` flag remains the
  truthful advertised capability once a ReID service is configured.
