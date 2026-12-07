# Preparing and verifying an experimental release

The project is an independent experimental local AI processor compatible with
UniFi Protect. A signed package is **not** native feature parity, a quality
approval, an independent-installation result or a sustained-operation result.
The first signed experimental [alpha 0.1.0a1](alpha-release.md) was published
on 16 November 2026. Its source/packages are public; its signed container images
remain private. The dated alpha record names the exact delivered subjects and
successful workflow; this procedure does not imply a stable/support guarantee.

## Versions, compatibility and support

Changes are recorded in [the changelog](../CHANGELOG.md). A package version
is not evidence of a published/supportable binary release. Use increasing
`N.N.NaN` alphas or `N.N.NrcN` release candidates with matching public tags
`vN.N.NaN` / `vN.N.NrcN`; the counter is a positive integer without leading zeros.
Both kinds are published as GitHub prereleases. A final `vN.N.N` tag requires
the matching final project version and actual maintainer release decision.
Alpha spelling does not bypass any source, rights, signing or publication gate.
The first alpha's scope is described in [the alpha delivery scope](alpha-release.md).
Version spelling never upgrades experimental behavior into parity.

| Surface | Present qualification | Support boundary |
| --- | --- | --- |
| Python source/package | Python 3.12+ declared; exact CI/test interpreter recorded in each run | No promise for every interpreter/platform combination |
| Linux AMD64 / ARM64 | Native clean installation of both default images; source/version/license, negative controls and state reopening | Container isolation checks, not native Protect/end-user acceptance |
| Apple-container host | Source requires supported Apple Silicon macOS/container runtime; guarded host-actor fixtures | Actual Apple runtime, host networking, adoption and recovery require separate native evidence |
| NAS host | Linux AMD64 image path and source upgrade contracts | No universal NAS OS, reboot, storage or restore guarantee |
| Protect | Bounded evidence is version-specific (including 7.3.60), recorded in individual native reports | Not all firmware/controllers; test the exact target before deployment |
| ONVIF | Local metadata references only | No implemented ingest/PTZ/recording acceptance |
| Models/providers | Explicit operator configuration; no bundled weights | Quality, model rights and all-camera endurance remain separate |

There is **no prior supported public release or LTS window yet**. Future candidate
support is limited to its published compatibility record and reported known
limitations; do not infer a stable API/migration guarantee from `0.1.x`. Before
calling a version supported, the maintainer must record its upgrade/migration,
rollback and platform acceptance and identify the retained predecessor artifact.
Source-predecessor fixtures do not supply that missing public baseline. Review
dependency/model changes on a new release snapshot, retaining lock versions,
actual inventories, original failures and refreshed legal/quality evidence.

## Maintainer decisions, not generated approvals

The [community release gate](legal/release-readiness.md) applies before **any**
package/image upload or signing, including candidate packages in CI artifacts.
Its non-audit check, the reviewed source fingerprint and every required evidence
entry for the selected artifact profile must pass. Package mode does not require
image or model-rights approval for dependencies/weights that it does not ship.
Employer/license-selection statements alone do not establish origin,
redistribution, controller, dependency, model or legal facts. The later retained
owner decisions for the exact alpha snapshot are described in the dated
[alpha distribution status](legal/alpha-distribution-0.1.0a1.md); they are not
engineering-generated rights attestations or model/firmware permissions.

The `publication` object in [release-evidence.json](legal/release-evidence.json)
was pending before the 2026-11-13 owner decisions. It records `verified`
private-staging authorization for the named alpha snapshot, not the later final
publication decision. On 16 November the owner separately approved `release`
for run 43920818331, which published original release 444049704 successfully.
Public image visibility remains reserved. The old evidence field is not edited
to retroactively grant approval to a new source tree.
Only the maintainer may record a substantiated decision covering:

- Exact existing public tag, matching `pyproject.toml` and the dispatched main
  commit. Supported spelling is `vN.N.N`, `vN.N.NaN` or `vN.N.NrcN` (for example,
  `v0.1.0a1` requires project version `0.1.0a1`). No helper creates or moves tags.
- Explicit package destination `github-release`. With workflow `profile: package`,
  wheel and sdist are published without images. `profile: image` additionally
  requires two approved image destinations and the image-specific evidence gate.
  This source path does not implement PyPI publication.
- Signing method `github_oidc_sigstore`, reviewer `Olli0103`, and a content-free
  reference to the actual retained decision. Automation cannot establish its truth.
- Existing protected GitHub environments `release-stage` and `release`, each
  requiring the actual owner account as reviewer. The gate checks account ID as
  well as login; a name that would silently create an unprotected environment is
  not sufficient. No helper creates environments or changes repository/package
  permissions, visibility, reviewers or protection rules.

Keep private permissions and agreements outside Git. Any tracked release-input
change invalidates the reviewed fingerprint (the evidence record itself is
excluded to avoid self-reference). This includes documentation-only changes:
the retained fingerprint approves the original alpha tree, not the tree containing
these corrections. Do not rebind evidence or move an existing tag to absorb them.
For a new release source, complete the actual review on the final tree, then
create its matching public tag and wait for the main-push CI runs.
Eight actual jobs must succeed: six security/quality jobs (including
`control-tls-python313`) and two native container-install jobs. A bot status is
not an additional workflow job or independent
review. The current main commit and tag must agree: building an older tag while
attesting a newer workflow commit is refused.

## Image source delivery

Image mode additionally requires the owner-pinned upstream source artifact and
[the same-release source delivery chain](source-bundle-delivery.md). Registry
destinations are version-bound. The original layout proposed separate
`local-aikey-0.1.0a1` and `local-aiport-0.1.0a1` packages; the delivered alpha's
[bounded recovery](legal/private-registry-recovery.md) instead uses the existing
private `ghcr.io/olli0103/local-aikey-0.1.0a1` package for both profiles, with
separate profile/architecture/index tags and immutable digests. Use the actual
signed manifest, not an inferred second package. Protocol identities do not
change. A missing bundle or nonzero exact-revision source-inventory result blocks upload. The
source index and ordered archive parts ship alongside the other assets in the
same GitHub release and are hash-bound by the signed release manifest.

## Published alpha (2026-11-16)

[Run 43920818331](https://github.com/Olli0103/unifi-protect-local-ai/actions/runs/43920818331)
completed successfully with source `a3da9c21715dade37fbe3a25529fa85fd17dc430`
and policy `18f0ebd695ceccae861daed8c02aff1eba1aed9c`. The native AMD64/ARM64
checks, cleanup, signature chain and actual final candidate consumer passed.
After the owner's final approval, the same original draft `444049704` became
[public prerelease v0.1.0a1](https://github.com/Olli0103/unifi-protect-local-ai/releases/tag/v0.1.0a1)
at 18:29:24 UTC with all 25 asset states, sizes and provider digests verified.
See [the alpha record](alpha-release.md) for the manifest hash and image subjects.
Images remain private; no anonymous-pull success or hardware acceptance follows.
Earlier failures below are historical, not the current release state.

## Original alpha attempt (2026-11-13; historical)

Tag `v0.1.0a1` points to `a3da9c21715dade37fbe3a25529fa85fd17dc430`.
Its seven prerequisite main-CI jobs passed, and a current internal source bundle
was verified. The owner authorized private staging and approved `release-stage`
for [run 43402688428](https://github.com/Olli0103/unifi-protect-local-ai/actions/runs/43402688428).
That run **failed in reservation** after creating private draft `444049704`.
All downstream source/package/image/assembly/publication jobs were skipped:
there is no signed candidate, no registry push by this run and no uploaded
release assets (GitHub's automatic source-archive links are not such assets).
The exact reservation refusal was not retained; its root cause is undetermined.
These statements describe that failed run, not the successful 16 November recovery.

Preserve the original release/run identity and tag; do not redispatch, rerun
attempt 2, delete/recreate the release or move the tag as a workaround. Recovery
requires review of the retained failure and any changed release source. The
final `release` approval was a separate owner gate, completed only for the
successful recovery; public image visibility remains a separate decision. See
the
[alpha distribution record](legal/alpha-distribution-0.1.0a1.md) for evidence
references and the distinction between prepared and delivered sources.

## Controlled recovery of the original empty draft

A failed reservation may be reconciled with explicit `recovery_run` and
`recovery_release_id` inputs on the same owner-only workflow. This is a new,
reviewed execution, not an attempt-2 rerun or permission to create another draft.
The original tag and artifact source remain unchanged. Policy and source use
separate clean checkouts; both require their own exact-head eight-job CI.
Normal mode still requires source and dispatched policy revisions to agree.

Recovery accepts only an owner-dispatched original run that failed in reservation,
with successful qualification and all downstream jobs skipped. Complete dispatch
history must exclude an intervening attempt. The exact original ID, source, tag,
ownership marker and empty asset list are positively checked; reservation adopts
that draft with **no write**. Unknown history, existing assets or earlier image
activity require separate reconciliation, not an automatic retry.

For `v0.1.0b3`, the reviewed package-only recovery binds the original
[run 47662932798](https://github.com/Olli0103/unifi-protect-local-ai/actions/runs/47662932798),
draft 471305401 and its unchanged tagged source. Qualification succeeded,
reservation failed, and every downstream job was skipped. The draft's original
marker and empty assets must be checked again by the staging job before adoption.
Do not pass a recovery preflight run or select the image profile for this draft.
Do not dispatch a separate `publish: false` run: it would count as an
intervening attempt and block this recovery.

The candidate's schema-2 manifest binds the unchanged source to the repaired
workflow digest, new execution ID and original reservation ID/run. Standard
GitHub/Sigstore verification pins the actual executing policy digest, not the
older artifact-source digest; source-package bytes and every shipped module are
independently compared with that tagged source. This does not transfer source
approval to the policy checkout or ship changed policy files in the alpha.
Final `release` approval and public image visibility remain separate owner gates.
Refusal JSON is logged with fixed codes and retained even after reservation fails.
An implemented recovery path alone is not evidence of an actually signed
candidate. The successful run above supplies that evidence for this alpha only.

## Concrete workflow

The following is the reusable workflow contract. The dated alpha record identifies
which execution completed; the original failed run did not complete these steps.

[Owner-gated signed release](../.github/workflows/publish-release.yml) has only a
manual `workflow_dispatch` trigger, restricted again in the gate to the owner,
GitHub-hosted Linux, main, this repository and run attempt 1. It has no push/tag
publication trigger, static registry key, model download or controller action.

1. Select the artifact `profile` (`package` by default; `image` additionally needs
   image-license clearance) and exact tag with `publish: false` for a read-only readiness
   check. Missing evidence is a failure, not an approval flag that can be bypassed.
2. For an approved request, `publish: true` first waits at `release-stage`.
   Approving this deployment authorizes the dispatch's staging operations:
   draft reservation, candidate CI package uploads, attempt-specific registry
   pushes and OIDC signing. Every stage still rechecks the source/legal/tag/CI
   and environment policy; a JSON handoff is not reusable authorization.
3. The workflow reserves one draft, then makes two clean package builds and
   compares their normalized bytes. The package includes its runtime CycloneDX
   inventory. AMD64 and ARM64 images are built and exercised on native runners
   through the [same clean-install path](container-clean-install.md). All eight
   installed-source/state/negative-control cases per architecture must complete.
   Pinned Syft inventories retain unknown licenses; no legal gate is advanced.
   Their complete package/OS version and raw license declaration catalogs must
   match the digest-checked inventory artifact from the exact qualifying main
   run before any image push. New/different declarations fail closed. This is
   not byte-identical image rebuilding or a license interpretation; configuration,
   layer/location IDs and fresh timestamps differ between builds. Expired or
   missing qualification artifacts must be refreshed before publication.
4. Before registry writes, create-only intents are retained as CI metadata.
   Owner-authenticated GHCR metadata must show every destination already exists,
   is positively private and is associated with this repository. Namespace lists
   may omit a readable private package: the bounded alpha recovery validates its
   fixed direct object plus the complete version catalogue. Failed/empty reads
   never establish privacy or authorize package creation. No bootstrap or
   private-after-push fallback is allowed; each push is followed by a positive
   private/repository read-back. A public destination is refused.
   The check is not atomic with owner UI changes: do not change visibility during
   staging or before the public source-release read-back.
   Registry tags include version, architecture/index and GitHub run ID, never
   `latest` or a reusable version-only tag. Registry read-back must identify the
   tested configuration bytes. Standard GitHub/Sigstore actions attest package,
   image and multiarchitecture subjects; no home-made signing scheme is used.
5. The assembly job checks upstream bundles, shipped package source, exact
   image/configuration digests and cleanup proofs, creates two dual-native
   indices, and retains the **complete** candidate before release upload.
   Its exact asset set comes from `release.json`, not a fixed file-count guess.
   The delivered image alpha contains 25 files, including two distributions,
   package and four image SBOMs, signature bundles, corresponding source, notices,
   `source-bundle.json`, `SHA256SUMS`, and `release.json`.
   The workflow summary exposes hashes, including the manifest's own hash.
   The manifest binds every normal asset; the root provenance covers both the
   manifest and checksum file without circular hashing. Verified SBOM predicates
   must equal the distributed SBOM files, not merely carry the right subject.
   If required by the actual distribution review, add reviewed, nonempty tracked
   `THIRD_PARTY_NOTICES.txt` and/or `CORRESPONDING_SOURCE.json` at the source root.
   They are fingerprinted, included in the signed asset set and checksums, and
   never replaced by generated empty placeholders. Source-delivery sufficiency
   remains the reviewer's responsibility, not an assumed generic upstream link.
6. Only then does the final `release` environment request approval. Inspect the
   concrete candidate, signed immutable image references in `release.json`,
   source-bundle parts/hashes and workflow identity. **Keep every versioned GHCR
   destination private.** For this alpha both profiles share one package. The
   workflow never changes registry visibility.
7. The final job downloads that same run's digest-checked candidate, takes a
   private byte snapshot, re-verifies signatures/source/private image status and
   uploads create-only assets. Provider IDs, uploaded states, byte sizes and
   server-side SHA-256 digests must all match. Only the same original draft can
   become public. Notes and prerelease status are positively read back afterward.
   The success receipt means sources/packages are public, **not** images.
8. Only after that positive public release read-back does the owner verify the
   source assets are accessible and separately decide whether to make the exact
   versioned GHCR destination(s) public. This has **not** occurred for the alpha.
   Visibility is package-wide: its shared package includes both profiles and the
   retained incident version, so the decision must cover that complete catalogue,
   not just one image tag. Use signed digest references, never move them into an
   unversioned namespace. Verify anonymous pulls separately. Once a versioned
   package is public, this pipeline refuses further staging into it;
   use a newly reviewed version rather than weakening the private gate.

The workflow uses short-lived GitHub credentials, pinned maintained actions and
GitHub OIDC Sigstore. Final publication has no OIDC signing permission: the signed
candidate already exists for review. OCI image archives, native scan intermediates,
fixture configuration, keys, environment/history and model weights are never CI
artifacts. Metadata/candidates have 14-day CI retention; successful public release
assets remain attached to the release. Ephemeral runner teardown is separate from
an observed application cleanup result.

## Verify before installation

Obtain the public tag's full commit and `release.json` from the completed release.
Do not trust a tag spelling, an unsigned checksum file or a green workflow alone.
For a normal release the executing policy and artifact source are the same
approved commit. For the recovered 0.1.0a1 alpha they differ: use policy
`18f0ebd695ceccae861daed8c02aff1eba1aed9c` for **both** `--source-digest` and
`--signer-digest` below, and independently check artifact source
`a3da9c21715dade37fbe3a25529fa85fd17dc430` through the signed manifest's recovery
binding and shipped source. Do not substitute the older artifact-source SHA for
the executing policy's attestation identity.

For the recovered [0.1.0b3 Python beta](https://github.com/Olli0103/sentryframe/releases/tag/v0.1.0b3),
use `20587ac0cd80615c5bb34e2e360f6cefe4b7c2ec` for both digest flags.
The [signing run](https://github.com/Olli0103/unifi-protect-local-ai/actions/runs/47688494269)
executed from that `main` commit; the tag and artifact source instead point to
`ca499149d376c5c8381e5eaa45ecf795ba870e39`. Check that source through the
verified manifest and its recovery binding. This beta has no container images
or container source bundle to verify.

Set `ACTUAL_FULL_COMMIT` to the applicable signing-policy commit:

```sh
gh attestation verify release.json \
  --bundle release-provenance.sigstore.json \
  --repo Olli0103/unifi-protect-local-ai \
  --source-digest ACTUAL_FULL_COMMIT --signer-digest ACTUAL_FULL_COMMIT \
  --source-ref refs/heads/main \
  --signer-workflow Olli0103/unifi-protect-local-ai/.github/workflows/publish-release.yml \
  --cert-oidc-issuer https://token.actions.githubusercontent.com \
  --deny-self-hosted-runners
```

Apply the same policy to `SHA256SUMS`, both distributions, image indices and their
immutable architecture digests, using each bundle named by `release.json`.
SBOM verification additionally uses `--predicate-type https://cyclonedx.org/bom`;
check that the verified predicate is the distributed file. The repository's
`release_publication.py` consumer implements these complete checks, but its write
commands are for the owner workflow, **not** an installation command. SHA-256
asset hashes and OCI configuration IDs are different identities: an image SBOM
identifies the configuration ID, while provenance subjects use registry manifest
or index digests. Never substitute one for the other.

### Install the verified Python beta

Download the wheel, source distribution and verification assets from the
[0.1.0b3 release](https://github.com/Olli0103/sentryframe/releases/tag/v0.1.0b3).
Complete the checks above for both distribution files and verify their hashes
against the verified `SHA256SUMS`. Do not substitute files from the default
branch. Run the following in a fresh directory with the two verified
distributions, using Python 3.12 or newer:

```sh
tar -xzf local_aikey-0.1.0b3.tar.gz local_aikey-0.1.0b3/requirements-runtime.lock
python3 -m venv .venv
.venv/bin/python -m pip install --no-deps -r local_aikey-0.1.0b3/requirements-runtime.lock
.venv/bin/python -m pip install --no-deps ./local_aikey-0.1.0b3-py3-none-any.whl
.venv/bin/python -m pip check
.venv/bin/python -m pip show local-aikey
```

The version should be `0.1.0b3`. The source distribution supplies the matching
runtime lock; the wheel is the installed artifact. Continue with the host
[deployment requirements](deployment.md#requirements) and
[step 2: prepare a fresh AI Key](deployment.md#2-prepare-a-fresh-ai-key) in
the same directory, without repeating the source-checkout installation step.

## Interrupted attempts and support boundaries

No publisher deletes public state, overwrites assets, repeats an uncertain push
or automatically retries an interrupted workflow. Run attempt 2 is refused.
A positive exact provider read-back can reconcile a lost acknowledgement without
a second write; incomplete/ambiguous effects remain failed. Preserve the existing
draft, run ID, intent artifacts and any observed registry digests. Do not delete
and recreate them to make a retry look clean. Review the exact stored payload and
owned resources before a deliberate maintainer recovery or a new version/tag.
An existing complete matching upload is read back without another upload;
partial/mismatched assets are refused. Changing file bytes, source, identity,
version, tag, destination or release ID requires a new review, not edited receipts.

Current upgrade/recovery source contracts are described in
[Apple upgrade recovery](apple-upgrade-recovery.md) and
[uninstall/restore](uninstall-restore.md). Source-predecessor fixtures are not a
prior publicly supported release or proof of native Mac/NAS power-loss recovery.
The exact-snapshot rights/source preparation decisions recorded above are no
longer blanket missing-evidence items. Actual signed-candidate qualification and
the final public-release decision completed for run 43920818331; public container
visibility, anonymous pulls and broader acceptance remain separate. Those
decisions do not
establish a legal guarantee, new firmware/model permissions, general native
pairing, quality or long-running/independent-installation acceptance. Report
failures through the project's existing issue tracker with sanitized metadata,
not private keys, model weights or camera data.
