# Search profiles and E5 interface

Search is disabled until `search.enabled` is explicitly true. The implementation
has two distinct profiles; their vectors are not interchangeable:

| Profile | Query contract | Boundary |
| --- | --- | --- |
| `e5-session-v1` | Explicit `NL_PARSE` for `multilingual-e5-small`, 384 values | Session-description space; no CLIP image/text fallback. |
| `clip-basic-v1` | Basic `NL_PARSE` for `clip-ViT-L-14`, 768 values; `IMAGE_SEARCH` returns `imgEmbed` | Requires the configured CLIP service and pinned model revision. The CLIP basic branch defaults a missing model to CLIP; this does not apply to E5-only mode. |

The E5-only path rejects a missing/wrong model and `IMAGE_SEARCH`. No zero,
random, padded or fabricated vector is used as a fallback. With the CLIP profile,
an explicit E5 session query can also be served when a real E5 backend is
configured; this does not turn a CLIP index into an E5 index or prove native
Deep retrieval.

The E5 contract was initially observed in Protect 7.2.105. Later bounded native
**basic** search/image-upload observations on Protect 7.3.74 are recorded in
[the dated native evidence](evidence/native-search-alarm-20261030.md). They
establish the exercised transport/UI path, not complete retrieval quality,
negative UI behavior, Deep acceptance or hardware equivalence. The remainder
of the adapter/backend interface below describes **E5** unless stated otherwise.

## Python interface

```python
from aikey.search import EmbeddingService, SearchService

encoder = EmbeddingService(config["embeddings"])
documents = await encoder.encode_documents(["A red car exits the driveway."])
queries = await encoder.encode_queries(["red car leaving"])
await encoder.close()

search = SearchService(config, state_dir, ssl_context=verified_device_context)
await search.start()
print(search.status)
await search.stop()
```

`encode_documents` and `encode_queries` accept 1 to 32 nonempty strings, each at most 8192 characters, and return one normalized 384-dimensional vector per string. `embed(text, kind="query")` is a convenience method; document kinds are `document` or `passage`. Errors raise `EmbeddingError`.

The document and query backend configuration must be identical. The worker enables description embeddings separately with `worker.description_embeddings: true`. Enabling query search alone does not add embeddings to old descriptions.

## Backends

The HTTP backend calls an explicitly configured local OpenAI-compatible embeddings service:

```json
{
  "embeddings": {
    "backend": "http",
    "base_url": "http://127.0.0.1:8081/v1",
    "model": "intfloat/multilingual-e5-small",
    "timeout_seconds": 8,
    "revision": "operator-recorded-checkpoint-revision"
  }
}
```

It posts to `/embeddings` when the base ends in `/v1`, otherwise `/v1/embeddings`. An optional `endpoint` overrides the full path. `bearer_token_file` reads a secret from a file. Credentials, query strings, fragments, ambiguous escaped paths and redirects are rejected. The client does not inherit proxy settings from the environment.

Loopback is the default boundary. A non-loopback endpoint requires `embeddings.allow_remote: true`. Plain HTTP outside loopback also requires `embeddings.allow_insecure_http: true`. These opt-ins permit the exact configured endpoint; they do not add fallback providers.

Responses must contain indexed vectors in an OpenAI-style `data` array. A supplied incompatible response model, wrong dimensions, nonfinite values or a zero norm fails the request.

The local backend uses a checkpoint that the operator has already placed on disk:

```json
{
  "embeddings": {
    "backend": "sentence-transformers",
    "model": "intfloat/multilingual-e5-small",
    "model_path": "/models/multilingual-e5-small",
    "device": "cpu",
    "revision": "operator-recorded-checkpoint-revision"
  }
}
```

Install the project's optional `models` dependency in its virtual environment or container. The service loads the model lazily in a worker thread, requires local files, and disables remote model code. It does not download weights. The first query may exceed Protect's timeout while the model loads, so warm the configured backend before a controller trial.

Both adapters prepend `query: ` for queries and `passage: ` for descriptions, then enforce L2 normalization. The local encoder uses a 512-token limit. These choices follow the [upstream E5 model card](https://huggingface.co/intfloat/multilingual-e5-small#usage) and [Sentence Transformers API](https://www.sbert.net/docs/package_reference/sentence_transformer/model.html). They are this project's explicit profile. The vendor's exact document preprocessing was not recovered, so compatibility with existing vendor-generated vectors is not claimed. Do not mix those indexes.

`search-profile.json` records the selected source, model, revision and prefix rules. Startup refuses a changed identity to prevent silently mixing search spaces. This guard cannot detect weights replaced behind an unchanged path or API URL. Record a revision and use a new isolated index when changing the model.

## Transport and indexing

The service connects to `wss://{controller.host}:{controller.search_port}/wss/nl-search/v1`, default port 7443, using the supplied device SSL context and the normalized MAC in `x-ident`. It uses `VerifiedConnector`, including the optional controller fingerprint check before sending HTTP headers. TLS certificate verification stays required. Startup sends the observed UCP4 echo registration.

Only explicit `NL_PARSE` requests for `multilingual-e5-small` receive E5 results. The response preserves the request ID, returns `txtEmbed`, model and dimension, and empty tag/object-type arrays with `exact_match: false`. The E5-only branch does not parse temporal/tag filters or serve legacy image search. Backend errors return a nonzero error code without embedding data.

The CLIP basic branch additionally parses supported object/time expressions using
the controller timezone and returns its tag/filter fields with `exact_match:
false`. Those fields are not a strict-filter or human-relevance guarantee.
For example, `un coche azul ayer` adds the `vehicle` object type and bounds the
search to the previous calendar day in the controller's timezone. Other Spanish
expressions include `anoche`, `esta mañana`, `hoy por la tarde` and `la semana
pasada`. The CLIP encoder still receives the original query sentence.

`IMAGE_SEARCH` accepts only the configured controller's HTTPS media-port
`/internal/files/` route, without credentials, query/fragment, traversal or
redirects. It uses verified/pinned TLS, a bounded response and timeout, JPEG/PNG
validation and the existing CLIP region encoder. Failures have fixed private
status categories; no vector is fabricated to hide a failed image query.
`search.image_queries` counts handled attempts, and an embedding whose width does
not match the pinned profile increments `search.image_failures["image_width"]` —
a fixed category of its own, not `clip`, so a wrong-width vector is never
reported as an encoder failure. An accepted image query answers with `imgEmbed`;
no dense vector is invented when the request cannot be honoured.

## Optional model-based NL parsing

The phrase tables above stay the default. An operator can have the query
understood by a separate model instead:

```json
{
  "search": {
    "nl_parser": {
      "provider": "openai-compatible",
      "model": "operator-selected-model",
      "base_url": "https://provider.example/v1",
      "api_key_file": "/private/nl-parser-key",
      "timeout_seconds": 10
    }
  }
}
```

The block is absent by default and registers the `nl_parse` model role. The
reply is restricted to atoms that already exist in the search contract: an
`objectTypes` subset of `person`, `vehicle`, `animal`, `package`, `face`,
`licensePlate`, a `keyTags` subset of `person`, `vehicle`, `animal`, `package`,
and an optional time expression. No new wire field is created, and the reply
schema seen by the controller is unchanged.

The model does not compute epoch milliseconds. It returns the **matched time
rule**, and the service resolves the bounds deterministically from the
controller's IANA timezone, so the same phrase always yields the same window:
`this morning` 00:00–12:00, `this afternoon` 12:00–18:00, `this evening`
18:00–24:00, `last night` previous day 20:00 → 06:00, a bare day name the whole
calendar day, a day plus a part (`yesterday afternoon`) the **intersection**,
`midnight` 23:30–24:00, `noon`/`midday` 11:00–13:00, `dawn`/`sunrise`
05:00–07:00, `dusk`/`sunset`/`after dark` the evening bucket, and "N in the
evening" that clock hour ± 30 minutes. An explicit clock time always wins over
a part-of-day word. Inverted or over-long windows are rejected as invalid
schema before they reach the controller.

Every adapter uses temperature 0. Any failure — unreachable, timeout, HTTP
error, invalid JSON, invalid schema or an unknown atom — falls back to the
phrase tables and increments `search.nl_parser_fallbacks[reason]`; a query never
fails because the optional parser did. `search.nl_parser_queries` counts parses
attempted and `search.last_parsed_window` reports `{start, end}` in epoch
milliseconds, or `null` when the query produced no window. Neither records query
text, footage or camera identity. Loopback is the default boundary, with the
same `allow_remote` and `allow_insecure_http` opt-ins as embeddings, and a
supplied API key is read from a file and never echoed.

## Hybrid retrieval and reranking

The minimal PostgreSQL image above installs no hybrid BM25 extensions and no
reranking service; a controller mode requiring them can return no results even
when the dense index exists. A search host that provides `pg_tokenizer` and
`vchord_bm25`, plus an E5 `tokenizer.json` on the shared library path, makes the
controller provision the rest itself: a `descBm25` column, its BM25 index, and a
`rerank()` function that posts `{"query", "documents"}` to the Key's loopback
relay on port 8123. Do not infer that provisioned stack from this repository's
minimal image.

The relay forwards the same body to the configured server and requires exactly
one finite score per document, in order:

```json
{
  "deep_understanding": {
    "rerank_server": "http://127.0.0.1:8124",
    "rerank_enabled": true,
    "rerank_model": "operator-selected-scorer"
  }
}
```

`rerank_server` may be configured without `reid_server`: reranking is a search
concern and person re-identification is a separate one. A rerank-only block is
valid, the Re-ID role then reports itself unconfigured, and a re-identification
request fails with a fixed `reid_not_configured` reason instead of raising. When
`rerank_model` is set, a reply naming a different model is refused rather than
silently substituted, and an unavailable server fails closed.

`search.rerank` reports `{enabled, reason, server, model}` with a closed reason
set — `not_configured`, `disabled`, `extensions_missing`, `database_unavailable`
or `ready` — while the top-level `/healthz` `rerank` object keeps its
`{enabled, requests, documents, rejected, failed}` shape.

Configuring this does not by itself change ranking. The provisioned `rerank()`
runs only inside the controller's hybrid **session** query, so on a site whose
session index holds no rows the controller makes no rerank calls at all and the
relay counters stay at zero. Native ranking quality therefore needs a site with
a populated index; the local relay, the scorer and the status surface can be
verified without one.

The PostgreSQL container profile is documented in
[deployment/postgres](../deployment/postgres/README.md). A matching controller
must create its task ledger and session, dispatch the description job, accept
the callback and migrate/index the remote database. In the inspected controller,
HTTP 200 acknowledges the callback before persistence, unknown task IDs are
dropped, and both dense and BM25 retrieval exclude a null description embedding.
Local adapter tests cover framing, verified TLS exchange, validation and shell
configuration using named synthetic fixtures. Those tests alone do not prove
model quality, native migration/UI behavior or NAS deployment; dated
native/runtime observations have their own narrower evidence and limits.
