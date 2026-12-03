# Upstream Merge + Local Vision Model Contribution — Plan for Review

**Status:** APPROVED 2026-12-03 — Kevin answered all five questions; execution began with Track A.
**Date:** 2026-12-03
**Repos:** `Olli0103/unifi-protect-local-ai` (maintainer upstream) · `KingStraasha/unifi-protect-local-ai` (public fork) · `KingStraasha/unifi-protect-local-ai-ops` (private operator divergences)

## Approved decisions (2026-12-03)

| # | Decision |
|---|---|
| 1 | **Merge commit** (`--no-ff`), not rebase — preserve the four local SHAs and PR ancestry |
| 2 | **Drop the local 7.4.114 override** once upstream accepts PR #360 |
| 3 | Contribution packaged as **issue → docs PR → tool PR** (three small reviews) |
| 4 | `docs/planning/issue-21-*.md` stays **operator-only**, not upstreamed |
| 5 | **Merge now**, deploy CT112 after the merge (one container restart) |


---

## The finding that shapes this plan

**Upstream `main` already implements both features.** There is no feature work to contribute:

- `src/aikey/vision_server.py` on `origin/main` serves `POST /v1/tags` (RAM++) and `POST /v1/embeddings` (e5) — lines 470/525/579-582.
- `src/aikey/search.py` on `origin/main` already answers e5 `NL_PARSE` inside the `clip-basic-v1` profile — line 688, `session_queries` counter at 702.

What upstream does **not** have is any supported way to *produce* the model artifacts. `docs/index-migration.md` step 3 says "Provision a separate target encoder yourself"; `docs/model-roles.md` says saving settings never downloads a model; `tools/` has 30+ `*_check.py` files and `src/aikey/aiport_onnx_export.py` for AI Port ONNX, and **nothing** for the AI Key's OpenVINO IR. That gap is the contribution: a reproducible exporter + the provisioning documentation + a weight BOM. Documentation and tooling, not protocol code.

That is good news for review risk: no `worker.py` / `protocol.py` edits, so the pinned `interface-sources.json` line numbers are untouched by the contribution.

---

## Measured starting state

| Fact | Value |
|---|---|
| Upstream tip | `00db9ee8` (2026-12-03 21:43 +0100) |
| Divergence `origin/main...HEAD` | **25 behind / 4 ahead** (was 0/4 before `git fetch` — the old clone was stale) |
| Merge base | `f9fa5173` |
| Local 4 commits | `748a76b1`, `1d98b220`, `f11b640a`, `abf90367` |
| Our diff vs upstream | 11 files, **+959/−63** (`protocol.py`, `search.py`, `tests/test_find_anything.py`, planning/acceptance docs) |
| Conflict probe (`git merge-tree origin/main HEAD`) | **exactly one**: `docs/legal/interface-sources.json` |
| Kevin's open upstream PRs | **#360** override opt-in (5 files, +292/−2) · **#361** 7.4.114 evidence (2 files, +460) · **#362** adaptive media window (5 files, +516/−72) |
| Local deploy tree | clean (`git status --porcelain` empty) |

Note: `docs/legal/interface-sources.json` conflicts because upstream refreshed source locations ("Refresh source locations shifted by the worker retry guard"). `tools/interface_sources_check.py` has **no `--write` flag** — only `--inventory`, so the file must be refreshed by hand from the inventory output.

---

## Track A — merge upstream into the deploy branch

**A1. Safety net before any git mutation** (~2 min)

```sh
# on CT112 (repo owned by aikey; always pass safe.directory)
cd /srv/aikey/src
git -c safe.directory=/srv/aikey/src branch backup/deploy-74114-pre-merge
git bundle create /tmp/deploy-74114-pre-merge.bundle --all
# copy the bundle to Hermes so it survives a container rebuild
```

Verify: `git branch --list 'backup/*'` shows the branch; bundle size > 0.

**A2. Merge (not rebase)** (~3 min)

```sh
git -c safe.directory=/srv/aikey/src merge --no-ff origin/main -m "Merge origin/main into deploy/74114"
```

Rationale: a merge commit preserves the four commit SHAs that PR #360/#361 branches descend from, matches upstream's own merge-heavy style, and keeps the running deployment's ancestry intact. Rebase would rewrite the branch and detach it from the PR heads — rejected unless you prefer it.

**A3. Resolve the single conflict** (~15 min)

Strategy: start from upstream's file (it carries the refreshed pin base), then re-apply only *our* added facts, refreshing each `line` from the inventory:

```sh
git -c safe.directory=/srv/aikey/src checkout --theirs docs/legal/interface-sources.json
git -c safe.directory=/srv/aikey/src checkout HEAD -- docs/legal/interface-sources.json   # compare ours first
git -c safe.directory=/srv/aikey/src show HEAD:docs/legal/interface-sources.json > /tmp/ours.json
git -c safe.directory=/srv/aikey/src show origin/main:docs/legal/interface-sources.json > /tmp/theirs.json
diff <(python3 -m json.tool /tmp/ours.json) <(python3 -m json.tool /tmp/theirs.json) | head -40
```

Then take `theirs`, re-add our facts with lines read from:

```sh
python tools/interface_sources_check.py --inventory > /tmp/inventory.json
python tools/interface_sources_check.py            # expect {"errors": [], "needs_observation": N}
```

Constraint (from project rules): **only line numbers may change** — never restructure code to preserve counts, never widen the inventory regex to make a mismatch disappear.

**A4. Test the merged tree** (~15 min)

```sh
cd /srv/aikey/src && umask 022
.venv/bin/python -m pytest -q tests/test_search.py tests/test_find_anything.py tests/test_index_native.py tests/test_continuous_scope_gates.py
.venv/bin/python -m pytest -q          # full suite, ~9 min
```

`umask 022` is mandatory — `0002` produces ~63 phantom failures in `test_index_*` / `test_local_faces` from the owner-control guards.

**A5. Verify nothing regressed operationally** — the branch builds the image; re-run `local-aikey check --config /state/key5/config.json` on a **copy** of state before any container recreate. Live recreate happens in Track D, not here.

---

## Track B — reconcile the three open PRs (do this before or alongside A)

Upstream moved 25 commits since each branch was cut, and the new commits touch worker replay/timeout paths — plausible overlap with #360 (`protocol.py`) and #362 (media window).

**B1.** For each of `#360 feat/protect-7-4-114-opt-in`, `#361 docs/protect-7-4-114-field-results`, `#362 fix/adaptive-media-window`:

```sh
git fetch origin && git checkout <branch> && git rebase origin/main
# resolve; then, fork only:
git push --force-with-lease origin <branch>
```

**B2.** Confirm mergeability with the API, not the push output:

```sh
gh pr view <n> -R Olli0103/unifi-protect-local-ai --json mergeable,mergeStateStatus,commits
```

**B3. Decide the override's future.** Once #360 merges upstream, the local commits `f11b640a` + `748a76b1` become redundant. Recommendation: after the merge lands, rebuild `deploy/<newver>` as upstream `main` + *nothing*, and keep the override only as a rollback branch. This permanently shrinks operator divergence — which is the whole point of upstreaming it.

---

## Track C — the upstream contribution

**C0. Preflight** (~20 min, read-only)

1. License audit of the weights, because the doc will tell people where to get them:
   - RAM++ (`xinyu1205/recognize-anything` code and `recognize-anything-plus-model` weights) — confirm the actual license file/terms, do not assume Apache-2.0.
   - `intfloat/multilingual-e5-small` — confirm MIT.
   - Record: source URL, exact revision, redistribution permitted yes/no. If RAM++ weights are **not** redistributable, the tool must download-and-convert client-side and the doc must say so (upstream already takes that stance: "Operator-supplied weights remain outside source packages and Docker build contexts").
2. Read `CONTRIBUTING.md` + `.github/PULL_REQUEST_TEMPLATE.md` and mirror their evidence requirements exactly.
3. Confirm no open issue covers this. Current open issues: #362, #361, #360, #356, #45, #29, #28, #27, #24, #21, #20, #1 — none about model provisioning. No duplicate.

**C1. Open a proposal issue before writing code** (~10 min, text drafted for your review first)

Title: `Provide a supported way to produce the local OpenVINO vision artifacts (RAM++ tags, e5 embeddings)`

Body: the gap (no provisioning path), what the artifacts are, the contract each must satisfy, what the tool would and would not do (no bundled weights, no network at runtime unless downloading), and an explicit question: *docs-only PR, or docs + `tools/` exporter?* Getting the maintainer's preference before a 600-line PR is cheap insurance.

**C2. Branch off upstream** (~2 min)

```sh
git fetch origin && git switch -c feat/vision-model-export origin/main
```

**C3. `tools/vision_model_export.py`** (~2 h, the substantive artifact)

Interface:

```
vision_model_export.py --role tags|embeddings|all --out DIR [--cache DIR] [--verify] [--force]
```

Behaviour:
- `tags`: build RAM++ swin-L 14M, wrap `generate_tag` (encoder → image_proj → label reweight → wordvec_proj → tagging head → fc → sigmoid), export IR fp16, emit `tags.json` from `ram_tag_list.txt` + `ram_tag_list_threshold.txt` (4585 entries, order checked), refuse on length mismatch.
- `embeddings`: export e5 with masked-mean + L2 baked in, two int64 inputs in `(input_ids, attention_mask)` order, dynamic length, single `[1,384]` output; emit `tokenizer.json`.
- `--verify`: re-implements the contract assertions my scratch scripts already run — input count/order/dtype/shape, output dim, unit norm, fp16-vs-fp32 cosine ≥ 0.9999 for e5, max-abs drift ≤ 1e-3 for tags, and `artifact_revision()`-identical digest over `(e5.xml, e5.bin, tokenizer.json)`.
- Emits `manifest.json`: tool version, source revisions, artifact sha256s, revision digest, drift figures, licenses.
- Refuses to overwrite without `--force`; never writes outside `--out`; never bundles weights into the repo.

Porting notes from the scratch build (these cost most of the debugging, so land them in the PR rather than rediscovering them):
- vendor `ram/` code is transformers-4.x; keep the compat layer **inside the tool** (monkeypatch at import), never patch the vendored files;
- `init_tokenizer` must be replaced with a head-width-only stand-in (`len == 30524`);
- `torch.jit.trace` → `ov.convert_model`, then `reshape({0: [1, DYNAMIC], 1: [1, DYNAMIC]})` or the 512 bucket fails;
- replace `RAM_plus.generate_tag`'s per-batch loop with `(w.unsqueeze(-1) * reshaped.unsqueeze(0)).sum(dim=2)` — numerical equivalent, traceable;
- pin `torch==2.14.0+cpu` / `torchvision==0.29.2+cpu` (2.15 has no matching torchvision → `torchvision::nms` import error through timm).

**C4. `docs/vision-models.md`** (~1 h) — the missing doc: role→artifact matrix, exact preprocessing/tokenisation contracts (`e5-prefix512-masked-mean-l2-v1`, `clip-rgb-shortest224-…`), how to run the tool, how to verify, how to pin `embeddings.revision`, which changes force an index migration, and the licensing statement.

**C5. `docs/legal/model-weights.md`** (~30 min) — weight BOM: checkpoint, source+revision, license, redistributable?, produced-artifact sha256, conversion tool version. Cross-link from `third-party-distribution.md`'s "Operator checkpoints" row.

**C6. `tests/test_vision_model_export.py`** (~1 h) — **weightless** tests only, so CI stays fast: CLI arg validation, refusal-to-overwrite, `tags.json` order/length rules on a synthetic fixture, revision-digest determinism on two fake files, manifest schema. Weight-dependent paths behind `AIKEY_VISION_WEIGHTS=1` + `skipif`.

**C7. Verify before opening** (~30 min)

```sh
umask 022 && .venv/bin/python -m pytest -q tests/test_vision_model_export.py
.venv/bin/python tools/vision_model_export.py --role all --out /tmp/art --verify
PYTHONPATH=src .venv/bin/python -m aikey.vision_server --tags /tmp/art/tags --embeddings /tmp/art/text --device CPU --port 8099
curl -s localhost:8099/healthz | python3 -m json.tool
curl -sF image=@frame.jpg localhost:8099/v1/tags
curl -s -X POST localhost:8099/v1/embeddings -H 'content-type: application/json' -d '{"input":["query: person at the door"]}'
python tools/interface_sources_check.py       # must still be errors: []
```

**C8. Draft PR** — `KingStraasha:feat/vision-model-export` → `Olli0103:main`. Body: the gap, the contract table, the verification numbers (drift 2.9e-4 / cosine 0.9999999), the license position, and what it deliberately does *not* do (no weights in-tree, no service management, no config edits). **Opened as draft and left as draft for your review before marking ready.**

---

## Track D — deploy on CT112 (unchanged, now sequenced after A)

Order after the merge lands: stage artifacts → install/start `aikey-vision.service` → smoke-test `/v1/tags` + `/v1/embeddings` → memory 4→6 GB + CT restart → config edit (`find_anything.tag_server`, `embeddings.revision`) → `local-aikey check` → `compose up -d --force-recreate` → verify `ram_tagging` counters on the next detection.

Doing A first means one container recreate instead of two.

---

## Risks and mitigations

| Risk | Mitigation |
|---|---|
| `interface-sources.json` hand-merge drifts from upstream's base | Start from upstream's file, change only `line` values, gate on `interface_sources_check.py` returning `errors: []` |
| Upstream's 25 commits changed search/worker semantics (replay fencing, uncertain receipts) | A4 runs the find-anything + index tests specifically, not just the full suite |
| #360 / #362 conflict with new upstream commits | Rebase immediately (B1) before starting C, so the fork's branches aren't stale by the time C lands |
| RAM++ weights turn out non-redistributable | Tool downloads and converts locally; no artifact in-repo; doc states terms plainly |
| Maintainer wants docs-only, not a tool | C1 asks first; the doc is independently useful if the tool is declined |
| fp16 drift thresholds too tight for future OpenVINO versions | `--verify` prints the numbers; thresholds are documented constants, not silent asserts |
| ~60 s Protect AI outage during the CT restart | Scheduled, after the service-level smoke test passes |

## Open questions for you

1. **Merge commit or rebase** the deploy branch onto `origin/main`? (Recommend merge commit — preserves SHAs and PR ancestry.)
2. **After #360 merges, drop the local override commits entirely?** (Recommend yes; that's the payoff of upstreaming it.)
3. **Contribution order:** proposal issue → docs PR → tool PR (recommended, three small reviews), or issue → one combined docs+tool PR (one bigger review)?
4. **Do the find-anything planning/acceptance docs** in our 4 commits (`docs/planning/issue-21-*`, +453 lines) belong upstream as their own PR, or stay operator-only?
5. **Timing:** merge + deploy this week, or hold the deploy until the contribution PRs are open so only one image build cycle is needed?

## Out of scope

- reid / rerank / GFPGAN / YuNet / YOLOX artifacts (deferred; same tool can grow those roles later)
- GPU passthrough (measured as unnecessary: ≤10% end-to-end)
- any change to `worker.py`, `protocol.py`, or `device.py` — the contribution deliberately touches none of the pinned-line files
