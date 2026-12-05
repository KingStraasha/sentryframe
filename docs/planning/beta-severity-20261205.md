# Beta severity and ownership record (proposal)

**Status:** proposal for the maintainer's decision. Classifications below are proposed, not assigned;
the accountable owner for each row and the release treatment are the maintainer's calls
([maintainer policy](../../MAINTAINERS.md)). Nothing here regrades a closed finding or changes a
compatibility claim.

This record exists because the [27-community acceptance record](../acceptance/issue-27-community.md)
states that beta triage still needs a public severity assessment and, per severe defect, an accountable
owner and a linked release decision. The findings themselves are already public; what is missing is a
single place where each one carries a class and a proposed treatment.

## Classes

| Class | Criterion | Effect on a beta claim |
|---|---|---|
| **Blocking** | Data loss or corruption, identity or credential mishandling, a privacy exposure, or a silent failure that makes a stored result look absent (or an absent one look stored). | Must be fixed, or explicitly removed from the beta scope, before any beta claim. |
| **Disclosed** | A measured quality gap, an unsupported combination, or a documented environment requirement. The project can ship only with the limit stated wherever the feature is described. | Ships with the limitation written next to the feature. |
| **Deferred** | Tracked work outside the beta scope, or a capability this project cannot evidence today. | No beta claim either way; must stay listed, not disappear. |

A class is not a probability or a severity score. It answers one question: can the beta claim survive
this finding unchanged?

## Findings

| Finding | Evidence | Proposed class | Proposed treatment | Owner | Evidence state |
|---|---|---|---|---|---|
| Face matching false-matches unknown people: 48 of 300 unknown probes matched, all 50 known probes matched | [Face matching diagnostic](https://github.com/Olli0103/unifi-protect-local-ai/issues/20#issuecomment-6673889685) | **Blocking** for any claim that includes face recognition | Keep face enrollment outside the beta claim, as it already is outside the `v0.1.0a1` qualification; publish the false-match rate with the feature if it is ever claimed | unassigned | native-observed, single site |
| Native text search does not return a known target in the first five results; a negative query broadened to 11 hits; an unrelated image query returned the object | [Native search](../evidence/find-anything-contract.md), [acceptance record](../acceptance/issue-27-community.md) | **Disclosed** | Ship search as experimental with an explicit "no relevance-quality claim"; state that the displayed similarity percentage is not a confidence and that time ordering is not similarity ordering | unassigned | native-observed, 7.4.112 |
| Search semantics are easy to misread: similarity is affine in cosine, results are time-ordered, and the query text filters object classes before scoring | [Find Anything contract](../evidence/find-anything-contract.md) | **Disclosed** | Document in the search contract (partly done); any UI wording that implies relevance ranking needs the same caveat | unassigned | native-observed |
| Python 3.13 cannot complete the device-service TLS handshake against a controller leaf without CA basic constraints; the failure is reported only as a redacted connection error | [Controller TLS condition](../../README.md), [clean-room trial](https://github.com/Olli0103/unifi-protect-local-ai/issues/398) | **Disclosed** | Beta requires Python 3.12.x; the runtime condition is stated in the requirements section of the deployment guide and in the README | unassigned | native-observed, reproduced synthetically by the maintainer |
| Profiles created before the first-run default change store `worker.request_mp4_exports` as false, so every video caption job stops at media decode | [Worker contract](../worker-contract.md), [clean-room trial](https://github.com/Olli0103/unifi-protect-local-ai/issues/398) | **Disclosed** | New flows request MP4 by default; existing profiles need a stated migration note rather than a silent behaviour change | unassigned | native-observed, fixed for new profiles |
| Caption reranking is wired but cannot be measured: the session index is empty, so `rerank()` is never called | [Hybrid search notes](https://github.com/Olli0103/unifi-protect-local-ai/issues/21#issuecomment-7344193677) | **Deferred** | No quality claim for reranking until a site has a populated session index; keep the "wired" evidence separate from "improves ranking" | unassigned | needs_evidence |
| Reasoning caption models return empty content at the default completion budget; the strict parser rejects the reply | [Acceptance record](../acceptance/issue-27-community.md) | **Disclosed** | Document a non-reasoning vision model or a larger budget in provider guidance; no behaviour change implied | unassigned | native-observed |
| AI Port profile and instance reconciliation are outside this site's evidence | [AI Port compatibility](../evidence/aiport-compatibility-matrix.md) | **Deferred** | No beta claim based on this site; Port rows stay with their own evidence and owners | unassigned | fixture-tested only here |

## What this proposal does not do

- It does not pick the beta feature set. Face recognition outside the claim is a scope decision, not a
  technical one.
- It does not assign owners or due dates. A proposed class with no owner is still an open decision, and
  it stays visible as such.
- It does not re-open closed findings or convert a documented limit into a defect.
- It does not claim that any row is fixed. The MP4 entry describes a default change for new profiles
  only; existing installations are unaffected until their configuration is migrated.

## Decisions requested

1. Assign an accountable owner per row, or record that a row has none.
2. For each **Blocking** row, record the release treatment: fix, remove from scope, or accept with a
   stated residual risk.
3. Confirm whether this file is the public record, or whether the table belongs inside
   `docs/acceptance/issue-27-community.md` instead.
