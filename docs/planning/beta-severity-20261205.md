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
| **Blocking** | Data loss or corruption, identity or credential mishandling, a privacy exposure, or a silent failure that makes a stored result look absent (or an absent one look stored). | Must be fixed, explicitly removed from the beta scope, or accepted with a stated residual risk before any beta claim. |
| **Disclosed** | A measured quality gap, an unsupported combination, or a documented environment requirement. The project can ship only with the limit stated wherever the feature is described. | Ships with the limitation written next to the feature. |
| **Deferred** | Tracked work outside the beta scope, or a capability this project cannot evidence today. | No beta claim either way; must stay listed, not disappear. |

A class is not a probability or a severity score. It answers one question: can the beta claim survive
this finding unchanged?

**Blocking treatment rule.** Those three treatments are equally valid ways to close a Blocking row;
accepting with a stated residual risk is not a lesser option, but the risk statement must be written in
this file and accepted by the maintainer. A row with no recorded treatment remains an open
[#27](https://github.com/Olli0103/unifi-protect-local-ai/issues/27) triage item.

**Triage state.** This file is a proposal, not a completed triage. #27 stays open until every row carries
an accountable owner and a recorded treatment; a pending owner or a pending decision is a proposal state,
not triage completion.

## Findings

| Finding | Evidence | Proposed class | Proposed treatment | Owner | Evidence state |
|---|---|---|---|---|---|
| Laboratory face-matching diagnostic on a previously observed corpus (50 enrolled identities, 50 known and 300 unknown probes, schema-validated RAM-only FaceStore): 48 of 300 unknown probes matched, all 50 known probes matched | [Face matching diagnostic](https://github.com/Olli0103/unifi-protect-local-ai/issues/20#issuecomment-6673889685) | **Blocking** for any claim that includes face recognition | Keep face enrollment outside the beta claim, as it already is outside the `v0.1.0a1` qualification; if face matching is ever claimed, publish the diagnostic with its method and the 50-identity supported capacity — not as a field false-match rate — and do not pick a default policy from the 48/300 versus 2/300 result | unassigned | offline laboratory diagnostic on a previously observed corpus; not native evidence, not a field rate |
| Native text search does not return a known target in the first five results; a negative query broadened to 11 hits; an unrelated image query returned the object | [Native search](../evidence/find-anything-contract.md), [acceptance record](../acceptance/issue-27-community.md) | **Disclosed** | Ship search as experimental with an explicit "no relevance-quality claim"; state that the displayed similarity percentage is not a confidence and that time ordering is not similarity ordering | unassigned | native-observed, 7.4.112 |
| Search semantics are easy to misread: similarity is affine in cosine, ordering depends on the query mode (the [Basic image-query readback](../evidence/nas-source-upgrade-20261029.md) was monotonic in neither event time nor similarity), and the query text filters object classes before scoring | [Find Anything contract](../evidence/find-anything-contract.md) | **Disclosed** | Document in the search contract (partly done); any UI wording that implies relevance ranking needs the same caveat | unassigned | native-observed |
| On one Protect 7.4.114 controller presenting an X.509 v1 leaf without Basic Constraints, CPython 3.13.5/OpenSSL 3.5.6 rejects the device-service TLS handshake before any HTTP request (`ControllerTLSInvalidCA`) where CPython 3.12.16/OpenSSL 3.0.22 connects, and the alpha reports it only as a redacted connection error; an extension-free v3 leaf succeeded under direct trust with a matching pin | [Controller TLS compatibility](../../README.md), [field retest and loopback follow-up](https://github.com/Olli0103/unifi-protect-local-ai/issues/398), [tested runtime pairs](https://github.com/Olli0103/unifi-protect-local-ai/pull/415) | **Disclosed** | Keep the two observed runtime pairs as the documented condition, as the README now does, instead of a Python version ceiling; the deployment guide does not yet document these pairs; a supported-runtime list is the maintainer's decision, and any 3.13 change must keep certificate, hostname and pin verification | unassigned | controlled retest on one controller with matching pin, plus synthetic v1/v3 loopback fixtures; not evidence of a general 3.13 defect |
| Before #401, new profiles defaulted to false unless MP4 was selected at setup. In the reported installation the caption job stopped at media decode with MP4 disabled; enabling it allowed the next job to complete. Existing profiles keep their saved setting | [Worker contract](../worker-contract.md), [field retest](https://github.com/Olli0103/unifi-protect-local-ai/issues/398) | **Disclosed** | New profiles request MP4 by default (#401, merged); document a migration note for existing profiles that names the reported job rather than implying every caption job fails, and do not rewrite stored configuration silently | unassigned | reported job on one installation; a fresh profile now stores `true`; not evidenced for every older profile or every caption job |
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
  only; existing profiles keep their stored value until migrated, and only the reported job is evidenced.

## Decisions requested

1. Assign an accountable owner per row, or record that a row has none.
2. For each **Blocking** row, record one release treatment: fix, remove from scope, or accept with a
   stated residual risk, per the Blocking treatment rule above.
3. Confirm whether this file is the public record, or whether the table belongs inside
   `docs/acceptance/issue-27-community.md` instead.
