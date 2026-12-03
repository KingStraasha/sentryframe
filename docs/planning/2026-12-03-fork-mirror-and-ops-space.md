# Fork-as-Mirror + Dedicated Ops Space — Plan for Approval

**Goal:** Make `KingStraasha/unifi-protect-local-ai` a strict mirror of `Olli0103/unifi-protect-local-ai`, so every durable change is a contribution to the upstream effort, while all operator-only material (planning, acceptance evidence, deploy tooling, model-export scripts) lives in one dedicated, clearly-separated space in the same repo.

**Status:** PLAN ONLY — nothing below has been executed. Written 2026-12-03 16:49 ET.

---

## 1. Intent, restated

1. **The fork does not diverge.** `main` is a copy of upstream `main`, never a place where local commits accumulate.
2. **Durable work is contributed.** Any code or docs change that the upstream project should have is developed on a topic branch cut from `upstream/main` and offered as a PR to `Olli0103`. The fork is the staging area, not the destination.
3. **Testing/planning material gets a permanent, separate home** inside the same repo — not on `main`, not on topic branches that later get deleted.
4. **Deployment follows upstream.** The Key runs a pinned upstream commit; operator config and models live outside git. No private code fork on the appliance.
5. **Syncing is boring and one-directional:** upstream → fork, always fast-forward/force-with-lease, never a merge commit on `main`.

---

## 2. Current state (verified, not assumed)

| Ref | SHA | Relationship to `upstream/main` (`00db9ee`) |
|---|---|---|
| `upstream/main` | `00db9ee` | — (merge of PR #368) |
| fork `main` | — | **1 ahead** (`abf9036 Harden Find Anything search acceptance`) / **42 behind** |
| `feat/protect-7-4-114-opt-in` | rebased | contains upstream ✅ (PR #360) |
| `docs/protect-7-4-114-field-results` | rebased | contains upstream ✅ |
| `fix/adaptive-media-window` | `a55e7b1` remote / `c972cfa` local | 1 ahead / 25 behind — local rebase **not pushed**, awaiting diff review |
| `docs/issue-21-phase4-acceptance` | — | 11 ahead — operator evidence docs |
| `feat/74110-opt-in` | — | 2 ahead — superseded by the 7.4.114 opt-in |
| `feat/aiport-compatibility-manifest` | — | 2 ahead — needs upstream check |
| `fix/gpt-transcribe-support` | `4906080` | 1 ahead — possible live contribution |
| `ops/74112-local` | — | 4 ahead / **117 behind** — superseded local override mirrors |
| landscape `/srv/workspaces/unifi-protect-local-ai` | `00db9ee` | ✅ `main` == upstream exactly; 6 operator commits parked on `ops/docs-find-anything` (`4e6a8cb`), **not pushed** |
| CT112 `/srv/aikey/src` | `157f54f0` | merge of upstream into `deploy/74114`; **local only**; running image predates the merge |

Key fact: the stray commit on fork `main` (`abf9036`) already exists on `ops/docs-find-anything`, so mirroring `main` loses nothing.

---

## 3. Target structure

```
Olli0103/main ──────────────►  KingStraasha/main          (mirror, force-with-lease, no local commits)
      │                              │
      ├── fix/*, feat/*, docs/*  ────┘  topic branches → PR to Olli0103 → delete after merge
      │
      └── ops/hermes                 (long-lived, operator-only, never PR'd, never merged into main)
              docs/planning/**       operator plans and phase notes
              docs/acceptance/**     Find Anything / 7.4.114 acceptance records
              docs/evidence/**       captured run evidence
              ops/deploy/**          compose/config templates, systemd unit, smoke + health scripts
              ops/tools/**           export_ram.py, export_e5.py, tf_compat.py, watchers
```

Rule of thumb applied throughout: **could upstream legitimately want this file?** Yes → topic branch + PR. No (site-specific, credential-adjacent, internal planning) → `ops/hermes`.

---

## 4. Tasks

### Task 1 — Safety net before any rewrite (no behaviour change)

Push backup refs for every ref that will move or be deleted.

```bash
cd ~/.hermes/cache/scratch/aikey/fork
git push origin origin/main:refs/heads/backup/fork-main-20261203
git push origin a55e7b1:refs/heads/backup/adaptive-media-prerebase-20261203
git push origin origin/ops/74112-local:refs/heads/backup/ops-74112-local-20261203
git push origin origin/docs/issue-21-phase4-acceptance:refs/heads/backup/issue21-acceptance-20261203
```

**Validation:** `git ls-remote origin 'refs/heads/backup/*'` lists four refs.

### Task 2 — Build `ops/hermes` (operator-only space)

Branch from upstream, then fold in the operator branches as merges so history stays auditable.

```bash
git checkout -b ops/hermes upstream/main
git merge --no-ff origin/docs/issue-21-phase4-acceptance -m "ops: fold Find Anything phase-4 acceptance records"
git merge --no-ff origin/ops/74112-local -m "ops: fold 7.4.112 local override records and config notes"
# add the artifacts that currently live only on Hermes/CT112:
#   ops/tools/{export_ram.py,export_e5.py,tf_compat.py,smoke_vision.py,health_report.py,hz_one.py,watch_tags.py}
#   ops/deploy/{aikey-vision.service,compose.delta.md,config.keys.md}
#   docs/planning/2026-12-03-upstream-merge-and-vision-model-contribution.md
git add ops docs && git commit -m "ops: add vision-stack tooling, deploy notes and the merge plan"
```

**Constraint:** `ops/hermes` must contain **no `src/` changes**. Anything touching `src/` belongs to a PR branch.

**Validation:**
```bash
git diff --stat upstream/main..ops/hermes -- src/ | tail -1     # must be empty
git log --oneline upstream/main..ops/hermes | wc -l             # expect ~20+ commits
git ls-tree -r --name-only upstream/main..ops/hermes | grep -v '^docs/\|^ops/' | head  # expect nothing
```

### Task 3 — Mirror `main`

```bash
git push --force-with-lease origin upstream/main:main
```

**Validation:**
```bash
git ls-remote origin refs/heads/main          # == 00db9ee…
git merge-base --is-ancestor upstream/main origin/main && echo MIRROR_OK
```

### Task 4 — Push the ops space

```bash
git push -u origin ops/hermes
```
**Validation:** `git ls-remote origin refs/heads/ops/hermes` returns the Task 2 tip.

### Task 5 — Triage the six stale branches (one decision each)

| Branch | Action | Why |
|---|---|---|
| `fix/adaptive-media-window` | force-push the rebased `c972cfa` **after you review `pr362-rebased.patch`**, keep as PR branch | live contribution |
| `fix/gpt-transcribe-support` (`4906080`) | **delete** — already upstream as `6c80640` (PR #352); `git cherry` reports the patch as applied | nothing left to contribute |
| `feat/aiport-compatibility-manifest` | **delete** — already upstream as `f85056c` (PR #351); manifest and matrix diffs against upstream are empty, tests and fixture present | nothing left to contribute |
| `docs/issue-21-phase4-acceptance` | already folded into `ops/hermes` → delete branch | operator docs |
| `ops/74112-local` | already folded into `ops/hermes` → delete branch | superseded override |
| `feat/74110-opt-in` | superseded by the 7.4.114 opt-in (#360) → delete | dead end |

**Validation:** `for b in $(git ls-remote --heads origin | awk '{print $2}'); do …` prints each remaining branch with its ahead/behind count, and only the intended ones remain (`main`, `feat/protect-7-4-114-opt-in`, `docs/protect-7-4-114-field-results`, `ops/hermes`, any live PR branches, `backup/*`).

### Task 6 — Make the appliance run upstream code

Currently CT112 carries a local merge commit and an image built before it.

1. Reset the deploy checkout to a pure upstream commit and tag the image with that SHA:
   ```bash
   pct exec 112 -- git -C /srv/aikey/src fetch origin   # origin = fork (now a mirror)
   pct exec 112 -- git -C /srv/aikey/src checkout -B deploy/74114 origin/main
   pct exec 112 -- docker build -t local-aikey:0.1.0-<shortsha> /srv/aikey/src
   ```
2. Update `deploy/compose.yaml` image tag, `docker compose up -d --force-recreate`.
3. Keep all operator config where it already is: `/srv/aikey/deploy/state/key5/config.json` + `/srv/aikey/private/` (outside git).

**Validation:** `pct exec 112 -- git -C /srv/aikey/src rev-parse HEAD` == `upstream/main`; `/healthz` shows `adopted=True connected=True`, `search profile=clip-basic-v1`, `ram_tagging` counters present, session encoder `72cf7600…`; suite result matches baseline (8111 passed / 2 known env failures).

### Task 7 — Make the policy durable

- Add `ops/README.md` with the five rules from §1 and the branch table.
- Add a read-only check (cron or on-demand) that reports when `upstream/main` advances, so the mirror is refreshed deliberately rather than drifting.
- Record the same rules in the `unifi-protect-ai-key-deployment` skill so future sessions follow them.

**Validation:** the checker prints `MIRROR_OK` or the number of commits behind, and never mutates anything.

### Task 8 — Final verification gate

```bash
git merge-base --is-ancestor upstream/main origin/main && echo "fork main is a mirror"
git rev-parse origin/main upstream/main                  # identical SHAs
git ls-remote origin 'refs/heads/*' | wc -l              # only intended branches
ssh johnson@LANDSCAPE_HOST 'git -C /srv/workspaces/unifi-protect-local-ai rev-parse HEAD'  # == upstream
```
All four must pass before this plan is called done.

---

## 5. Files likely to change

- Fork refs: `main` (force), `ops/hermes` (new), four `backup/*` (new), up to five stale branches (delete), `fix/adaptive-media-window` (force after review).
- New on `ops/hermes`: `ops/README.md`, `ops/tools/*`, `ops/deploy/*`, `docs/planning/*`, folded `docs/acceptance/*` and `docs/evidence/*`.
- CT112: `/srv/aikey/src` (checkout reset), `deploy/compose.yaml` (image tag). No change to `/srv/aikey/deploy/state/` beyond what is already live.

## 6. Risks and mitigations

| Risk | Mitigation |
|---|---|
| Force-push to fork `main` breaks a clone | landscape is already reset to upstream; backup ref pushed first; only landscape and this scratch clone track fork main |
| Deleting stale branches loses unique work | every branch is merged into `ops/hermes` or backed up as `backup/*` before deletion |
| `ops/hermes` slowly becomes a second fork | explicit rule: no `src/` in `ops/hermes`; validator command in Task 2 |
| Image rebuild changes runtime behaviour | rebuild from a commit whose suite result is already known (8111/2, both proven environmental), then re-verify `/healthz` and the smoke test |
| Upstream rejects a PR | branch simply stays on the fork until reworked; it never blocks the mirror |

## 7. Decisions received (2026-12-03)

1. **One ops branch, `ops/hermes`, built by merging the existing branches** — history preserved, no squash.
2. **Mirroring `main` may discard the stray `abf9036` ref** — acceptable; the commit lives on in `ops/hermes`.
3. **Mirror sync is manual** — no cron. Task 7 drops the scheduled checker and keeps only the documented command.
4. **No contribution candidates remain at triage time** (see Task 5). `fix/gpt-transcribe-support` landed as PR #352 / `6c80640`; `feat/aiport-compatibility-manifest` landed as PR #351 / `f85056c`, with manifest, matrix, fixture and both test files already in upstream and byte-identical where comparable. The only live contribution is `fix/adaptive-media-window` (PR #362), which still awaits your review of `pr362-rebased.patch`.

### Task 7 (revised)

- Add `ops/README.md` with the five rules from §1 and the branch table.
- Document the manual sync command in that README:
  ```bash
  git fetch upstream && git push --force-with-lease origin upstream/main:main
  ```
- **No cron.** Mirror freshness is the operator's manual call.
- Record the same rules in the `unifi-protect-ai-key-deployment` skill so future sessions follow them.

**Validation:** README exists on `ops/hermes` and the documented command is the one used in Task 3.
