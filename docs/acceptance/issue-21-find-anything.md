# Owner acceptance: 21-find-anything

This is the Phase-4, owner-operated native acceptance procedure for basic Find
Anything and image search. It is not an authorization for an unattended test,
retroactive reindex, controller change or camera/media export. Run it only on
an authorized installation with a recovery path. Source and loopback tests do
not satisfy this procedure.

Use it only with the frozen Phase-0 acceptance contract for the Protect version under
test: [7.3.74](../planning/issue-21-find-anything-phase-0.md) or
[7.4.114](../planning/issue-21-find-anything-phase-0-protect-7.4.114.md), as selected
by the version-scoped thresholds below.

## Version-scoped thresholds

Every threshold in this procedure is the frozen value of the Phase-0 contract
selected for the tested version. Nothing below hard-codes a version.

| Version contract | Text threshold | Image threshold | Gate |
| --- | --- | --- | --- |
| [Protect `7.3.74`](../planning/issue-21-find-anything-phase-0.md) | `minSimilarity=50` | `minSimilarity=70` | frozen, committed |
| [Protect `7.4.114`](../planning/issue-21-find-anything-phase-0-protect-7.4.114.md) | `minSimilarity=30` | `minSimilarity=70` | frozen, explicit operator opt-in |

The `7.4.114` values exist because healthy text-to-crop scores on that console sit
in the `27–47` band, so `50` returns nothing. A run under that contract also
requires concept-level wrong-camera controls and the UI crop step for image rows;
both rules are stated in the contract and are not optional refinements of this
procedure.

Keep controller addresses, credentials, certificate pins, browser sessions,
camera/event/object/upload IDs, media, embeddings and raw result payloads out
of this repository and any public report. Keep the private working record only
for as long as the installation's retention policy permits.

## Preconditions

1. Select one enrolled, explicitly configured Find Anything index camera and
   one controlled, distinctive object event. Do not broaden camera scope,
   change the encoder, index, provider, threshold, alarm, zone or model during
   this procedure.
2. Before starting, record privately: Protect version and its Phase-0 contract, source revision,
   enabled `clip-basic-v1` profile, `clip-ViT-L-14` model, 64-hex `revision`,
   768 dimensions, `preprocessing` (`clip-rgb-shortest224-bicubic-center224-meanstd-v1`),
   frozen `text_policy`/`tokenizer`, profile `fingerprint`, controller timezone/offset,
   selected camera, and the frozen fixed thresholds of the selected version contract
   (see Version-scoped thresholds). Confirm the active profile is compatible with
   the indexed generation.
3. Confirm normal worker health, an empty or understood queue, current
   enrolment and a verified recovery/rollback path. Do not start, resume or
   replace a retroactive run for this check.
4. Predeclare one positive text query, one known-absent negative text query,
   one wrong-camera control (different enrolled camera), one disjoint-date
   control (non-overlapping half-open date range on the target camera), and
   the expected positive text rank (at most five) and positive image rank (one).
   The negative must not be a query-specific special case in the application.
   Record the intended positive object reference only in the private working record.
5. Prepare one harmless synthetic negative image with no camera or personal
   content for the mandatory image-search negative control. Its upload is still
   controller-side processing and must be approved by the installation owner.
6. Respect the per-camera direct-activity cap: at most seven direct search
   submissions and two image uploads per camera, excluding only
   controller-initiated automatic requests (which must still be recorded). Stop
   the run rather than extending the matrix if a safety, budget,
   provider-boundary, profile-identity, or controller-health precondition fails.

## Procedure

1. Create the controlled event and record its exact private tracker/moment
   association. Wait for the normal selected job path; do not manually fetch a
   crop or fabricate a callback.
2. Read the worker and intake outcome for that exact event. A queued,
   duplicate, refused or failed job is an observation, not a reason to retry
   with a different event or configuration.
3. In Protect, apply the predeclared camera and date filter. Submit the
   positive text query once at the frozen text threshold. Record the actual submitted
   threshold and scope, returned count, rank of the expected object (top five
   required), and whether the rendered results remain in scope.
4. Without changing the frozen text threshold, scope, model, or query policy, submit
   the negative text query once. Record all resulting requests. If Protect
   automatically broadens the threshold or scope, retain that behavior and
   mark the negative control failed or inconclusive; do not treat a later
   widened response as a passing zero-result search.
5. Wrong-camera control: without changing the frozen text threshold, submit the
   positive text query once scoped to the predeclared different enrolled
   camera and date window. Record whether it returns zero results.
6. Disjoint-date control: without changing the frozen text threshold, submit the
   positive text query once scoped to the target camera and the predeclared
   non-overlapping date range. Record whether it returns zero results.
7. Start image search from the controlled event's Protect thumbnail at
   the frozen image threshold. Record whether the same native object is rank one,
   whether selecting it navigates to the original event, and whether the
   active Key records one successful image query with no image failure. Do not
   export the thumbnail or publish upload/object references.
8. Submit the approved synthetic negative image once under the same fixed
   camera/date scope and the frozen image threshold. Record whether it returns zero
   results. Clear the UI query afterwards, but do not claim that this deletes
   the controller-side temporary upload.
9. Reload the relevant Protect view, then perform the installation's approved
   controlled Key restart. Recheck the pinned profile/revision/tokenizer/preprocessing
   identity and repeat only the predeclared positive text readback at the frozen text threshold (top-five result required). A callback HTTP 200,
   capability flag or counter alone is not persistence/restart evidence.
10. Repeat the complete procedure independently for two other enrolled cameras,
    each with its own event, scope, and private record, stopping immediately if
    a safety or budget bound is reached. Do not aggregate a result from one
    camera into a claim about another.

## Pass/fail decisions

| Observation | Decision |
| --- | --- |
| Exact event was refused, never observed, queued then failed or indexed but missing | Fail that camera's acceptance. Preserve the outcome; investigate before another planned run. |
| Positive text query does not return the predeclared object in the top five at the frozen text threshold and scope | Fail. Do not lower the threshold or substitute another query/event. |
| Negative text query has any result at the frozen text threshold, or Protect broadens its threshold/scope | Fail the negative control. A UI fallback must remain recorded, not hidden by post-filtering. |
| Wrong-camera control returns any result at the frozen text threshold, or Protect broadens its threshold/scope | Fail the wrong-camera scope control. Do not remove the row before judging scope behavior. |
| Disjoint-date control returns any result at the frozen text threshold, or Protect broadens its threshold/scope | Fail the disjoint-date scope control. Do not remove the row before judging scope behavior. |
| A returned row escapes the predeclared camera or half-open date scope | Fail the native filter check; do not discard the row and call the remainder a pass. |
| Image positive does not return the same controlled object at rank one (at the frozen image threshold) or fails to navigate to the original event | Fail image-search acceptance. |
| Synthetic image negative returns any result at the frozen image threshold, is broadened, or image encoding fails | Fail the image negative control. |
| Reload/restart changes the pinned profile, loses the expected result or leaves an unexplained failure | Fail persistence/restart acceptance. |
| All required checks pass independently for all three cameras | Record only a bounded native acceptance for the tested versions, profile, camera scope and conditions. |

## Sanitized result record

Publish or attach only an aggregate record containing:

- procedure date/timezone, Protect version and source revision;
- profile/model/revision/dimensions/preprocessing identity;
- the frozen thresholds of the selected version contract and whether any automatic broadening occurred;
- per-camera pass/fail/inconclusive status and direct search/upload counts (plus any controller-initiated automatic requests);
- positive rank bucket (for example `1`, `2-5`, or `not_found`), negative
  result-count bucket, wrong-camera result-count bucket, disjoint-date
  result-count bucket, image-positive rank bucket and original-event navigation
  outcome, and image-negative result-count bucket;
- reload/restart outcome, fixed failure categories and stated limitations.

Do not publish raw queries when they reveal private context, identifiers,
timestamps precise enough to locate an event, media, embeddings, result cards,
upload URLs, response payloads, secrets, headers or browser exports. A
sanitized count does not prove relevance, quality, retention or deletion.

## What this does not prove

This procedure does not establish general retrieval quality, complete library
coverage, controller temporary-upload deletion, every Protect version, every
camera type, Deep/E5 session search, alarms, or hardware equivalence. It is a
bounded native observation. Retain failures and unresolved conditions in the
sanitized record; do not change similarity thresholds, query-specific rules or
vector spaces to convert them into a pass.
