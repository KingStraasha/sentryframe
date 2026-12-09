# NL_PARSE vehicle colour/type atoms — installed backend review, 9 December 2026

**Status: `needs_evidence` for any colour/type *feature*; the protocol question below is answered from the installed controller and is not an execution or quality claim.**

This record closes the open question carried by the Find Anything follow-up: whether a natural-language parse can express a **vehicle colour** or a **vehicle type** as a wire atom Protect actually consumes. The answer is recorded from the installed controller only — no request, search, adoption, restart or setting write was performed.

## Review context

| Item | Observed value |
| --- | --- |
| Review date | 2026-12-09 |
| Controller | UNVR-Instant, UniFi Protect **7.4.114** (`unifi-protect` package `7.4.114`, `ds` `7.4.13`) |
| Installed backend | `/usr/share/unifi-protect/app/service.js`, **12,189,372 bytes**, SHA-256 `f2e5d3adc9e3dcb5e432992674ebd0fdd0de3b44b684c7738d9d6cc701d06fd1`, installed 2026-12-01 09:47 |
| Tag catalogue | `/usr/share/unifi-protect/app/fixtures/ram_tags.csv`, 7,341 rows, SHA-256 `8ed35fa0fc0fecdf977f114b8c8557e850f97cefaffc4da04cf415399cf7d7ea` |
| Method | Owner-authorized read-only inspection: static offset review of the installed bundle plus one owner-run observation script on the review host (Node 26.12.1). The vendor program was parsed, never executed. |
| Prior record superseded as baseline | `interface-installed-backend-20261112.md` (7.4.96, 11,893,109 bytes) — the installed backend has since changed |

The controller version, byte count and digest differ from the 12 November baseline. Any earlier statement keyed to the 7.4.96 digest must be re-read against this record before it is reused.

## Findings

| Inventory key | Observed interface use |
| --- | --- |
| `wire_atom:NL_PARSE` | The installed controller sends `NL_PARSE` to a connected AI processor and validates the reply against a schema that carries **exactly** these members: `keyTags[]` (each `{matchedWord, tags[]}`), `startTime`, `endTime`, `timeTag`, `objectTypes[]`, `txtEmbed[]`, `model`, `dim`, `exact_match`. No colour member, no vehicle-type member, and no free-form attribute container exists in the reply schema. |
| `wire_field:keyTags` | Consumed as the **only** tag-bearing filter input: every `tags[]` entry is resolved by exact name against the installed tag catalogue and converted to an integer ram-tag id; names that do not resolve (or resolve twice) are warned and dropped, never approximated. |
| `wire_field:objectTypes` | Consumed as a closed enum of **six** members only — `person`, `vehicle`, `package`, `licensePlate`, `face`, `animal` — and mapped to `smartDetectType:<value>` label ids. No colour or vehicle-class member exists in the enum. |
| `wire_field:timeTag` | Consumed alongside `startTime`/`endTime` as the temporal filter input; it is not a text-attribute channel. |
| `wire_field:exact_match` | Boolean, default `false`; consumed as a comparison mode flag, not as an attribute selector. |
| `wire_field:txtEmbed` | Consumed as the vector half of the query against the detection embedding column, with a similarity-to-distance conversion; it carries no categorical attributes. |
| `wire_field:ramTagIds` | **New in this record.** The consumer's tag filter is an array-overlap test against the per-detection ram-tag id column. This is the mechanism by which any word-shaped filter — including a colour or vehicle-class word — reaches the query, and it is reachable only through `keyTags`. |
| `wire_atom:buildVectorSearchFilters` | **New in this record.** The NL search filter builder composes only: camera set, start/end bounds, the ram-tag id overlap, the `smartDetectType:<value>` label overlap, an embedding distance bound derived from the requested minimum/maximum similarity, an ordering choice, and a candidate-list bound. It selects no colour, name, or vehicle-class column. |

**Catalogue vocabulary (measured, not inferred).** The installed tag catalogue holds 7,341 unique names with a per-tag boolean flag (5,375 `true`, 1,966 `false`); the flag's semantics were not established and are not claimed. Colour names are present (e.g. `red`, `blue`, `silver`, `white`, `black`, `yellow`, `orange`, `brown`, `tan`, `beige`, `gold`, `navy`, `purple`, `teal`) and vehicle-class names are present (e.g. `car`, `truck`, `van`, `sedan`, `suv`, `coupe`, `minivan`, `convertible`, `wagon`, `bus`, `motorcycle`, `trailer`, `tractor`, `garbage truck`, `police car`, `fire truck`).

**A separate attribute vocabulary exists, and it is a different path.** An object-attribute enumeration in the installed controller does carry `VEHICLE_TYPE` and `COLOR` (beside `matchedName`, `matchedId`, `faceMask`, `ppeViolation`, `zone`, `line`, `loiter`), and those attributes are consumed by the **named/grouped object search** path over grouped smart-detection objects. That path is not the `NL_PARSE` reply schema and not the NL filter builder; nothing in this review shows a natural-language parse populating it.

## Conclusion

1. **No dedicated wire atom exists** for vehicle colour or vehicle type in the NL parse contract. Neither the reply schema nor the filter builder has such a field, and the object-type enum cannot express them.
2. **They are expressible only as catalogue tag names** carried in `keyTags`, and only if the exact catalogue spelling is emitted and the queried detection row already carries that tag id. The mechanism is generic: a colour word is not special-cased anywhere in the filter path.
3. **The semantics are scene-tag semantics, not vehicle attributes.** A filter for `truck` matches rows whose tag evidence includes the `truck` tag; it does not assert that the recognised vehicle's body style is a truck. The same holds for `red`. Inference quality remains the deciding factor, and no quality claim is made here.
4. **Scope consequence.** Colour/type support needs no protocol change and no new capability flag. If it is wanted, it belongs in the parser's keyword-to-catalogue-name mapping and in the tagger's own vocabulary, and it must carry the scene-tag limitation above. If it is not wanted, this record closes the question for the installed version and the feature stays out of scope on evidence rather than on assumption.

## Limits

- The input was the installed 7.4.114 backend on this console, not a released AI Key or AI Port package, an old research tree, or a downloaded vendor bundle.
- Static use proves the stated schema members, enumerations and construction only. It is not an execution, not a native acceptance result, and not a claim that every optional field is required or honoured.
- The tag catalogue is the console's installed fixture. Names absent from it cannot be filtered at all on this version; names present in it do not establish that a model emits them reliably.
- No colour/type parse, search request, image request, adoption, pairing, inference or setting write was performed. No quality, ranking or relevance measurement is claimed.
- Manufacturer expressions, functions and source excerpts are not reproduced. Byte offsets identify independently projected context only.

## Public references

None. This record cites only the installed controller on the owner's console.
