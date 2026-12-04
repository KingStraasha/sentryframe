# Native Find Anything acceptance — 3 December 2026

Bounded native acceptance on one isolated AI Key test host, for the branch that
adds model-based NL query parsing, hybrid-rerank status and image-search
instrumentation to the basic search path (`634ffde`, `45405a7`, `6946fcf` over
`00db9ee`). This record is limited to the queries, counts and windows listed
below. It is not search-quality, retrieval-relevance, endurance or
hardware-equivalence acceptance, and it does not cover AI Port.

## Environment and bounds

- Protect 7.4.114 on the controller. The Key admits that version only when the
  operator opt-in override is applied; the override is **not part of this
  change** and was added to the test build on top of this branch so the Key
  could run at all. This record makes no compatibility claim for 7.4.114.
- The Key ran the branch build in its normal container profile, adopted and
  connected throughout, with three eligible cameras.
- Native calls were the controller's own authenticated `detection-nls` search
  and one interactive image search from the Protect web UI. No controller
  configuration, camera grant, footage export or database schema was changed
  for the test.
- The optional NL parser was enabled for the run; the phrase tables remained the
  fallback and were never bypassed.
- The controller caches its NL parse per query text, so a repeated phrase does
  not reach the Key again. Every phrase below was therefore used once.

## A1 — NL query parsing: native-verified

`search.nl_parser_queries` and `search.time_filters` advanced exactly once per
phrase, `search.nl_parser_fallbacks` stayed `{}` and `search.query_failures`
stayed `0`. Each window below is the value reported by
`search.last_parsed_window`, resolved in the controller's IANA timezone.

| Query phrase (paraphrased to keep the operator's wording private) | Window produced | Expected |
| --- | --- | --- |
| parcel left by the garage **yesterday afternoon** | previous day 12:00 → 18:00 | same |
| recycling bin wheeled out **yesterday evening** | previous day 18:00 → 24:00 | same |
| sedan arriving **around 8 in the evening** | 19:30 → 20:30 | same |
| person crossing the lawn **right before midnight** | 23:30 → 24:00 | same |
| landscaper unloading tools **at midday** | 11:00 → 13:00 | same |
| cyclist passing the driveway **this morning** | 00:00 → 12:00 | same |
| truck idling out front **this afternoon** | 12:00 → 18:00 | same |
| animal browsing the garden **after dark** | 18:00 → 24:00 | same |
| visitor ringing the bell **yesterday morning** | previous day 00:00 → 12:00 | same |

Nine of nine phrases produced a window with the expected bounds; the ten-query
determinism pass that preceded this run produced a parse and a window for every
unique query. An earlier version of this run recorded apparent instability; it
was the controller's per-text parse cache, not parser variance, and this record
replaces that conclusion.

Query text is not stored by the Key, so no phrase, description, footage,
detection identifier or camera identity from this run is published here.

## A2 — image search: native-verified

One interactive search-by-image from the Protect UI (upload, not drag-and-drop)
moved `search.image_queries` from 0 to 1 and left `search.image_failures` empty;
`search.last_query` reported `{"kind": "image", "outcome": "succeeded"}`. The
request followed the documented `IMAGE_SEARCH` path: the controller sent an
`imgUri` on its HTTPS media port, the Key fetched it over the pinned connection
and answered with an `imgEmbed`. The operator's image is not included.

## A4 — restart identity: native-verified

A container restart with an unchanged configuration reproduced the same
identity: identical encoder revision and profile fingerprint for the session and
persisted profile (`clip-basic-v1`), with the Key adopted and connected and the
same eligible camera count afterwards. No re-index or adoption step was needed.

## A3 — hybrid rerank: needs_evidence

The search host was given `pg_tokenizer` and `vchord_bm25` and an E5
`tokenizer.json`; the controller then provisioned `descBm25`, its BM25 index and
the `rerank()` function that posts to the Key's loopback relay. The relay, a
local CPU cross-encoder and the status surface were verified: `search.rerank`
reported `{"enabled": true, "reason": "ready"}` with the configured server and
model, and the scorer answered a four-document request in about 31 ms with a
correctly ordered score spread.

**No ranking result is claimed.** Five native text searches left the relay
counters at `requests 0 / documents 0`: the provisioned `rerank()` runs only
inside the controller's hybrid session query, and this site's session and unit
search tables hold no rows. A relevance comparison needs a site with a populated
session index; the wiring, the scorer and the status surface can be verified
without one, and were.

## A5 — wrong-width image embedding: needs_evidence

The `image_width` failure category is covered by fixtures and cannot be produced
natively: the controller does not send an embedding of the wrong width. No
native observation exists for this category.

## What this record does not establish

- Retrieval quality, ranking quality or human relevance for any query.
- That the controller applies a text-derived time window to its own result set;
  this record verifies the parse and the window, not the controller's use of it.
- Any AI Port behaviour.
- Release readiness. A green test run is not approval; compatibility and legal
  review remain separate.
