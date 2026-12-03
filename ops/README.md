# `ops/` — operator-only space

This branch is **not** part of the upstream project and is **never** offered as a pull request.
It exists so testing, planning and deployment material has a permanent home that does not
contaminate `main`.

## The five rules

1. **`main` is a mirror.** It is a byte-for-byte copy of `Olli0103/unifi-protect-local-ai:main`.
   Nothing is ever committed on `main`.
2. **Durable work is contributed.** Any change the upstream project should have is developed on a
   topic branch cut from `upstream/main` and offered as a PR. The fork is staging, not the
   destination.
3. **Operator material lives here**, on `ops/hermes`: planning notes, acceptance/evidence records
   that are site-specific, deployment units, model-export tooling and local probes.
4. **`ops/hermes` carries no code.** `src/`, `tests/` and `docs/legal/interface-sources.json` are
   reset to upstream before every commit. Anything touching `src/` belongs in a PR branch.
5. **Syncing is one-directional and manual:**
   ```bash
   git fetch upstream && git push --force-with-lease origin upstream/main:main
   ```

## Branch map

| Branch | Purpose | Lifetime |
|---|---|---|
| `main` | mirror of upstream | permanent |
| `ops/hermes` | operator-only material (this branch) | permanent |
| `fix/*`, `feat/*`, `docs/*` | proposed contributions | until merged/closed upstream |
| `backup/*` | frozen pre-rewrite snapshots | retain as audit trail |

## Contents

```
docs/planning/      operator plans, phase notes
docs/acceptance/    site-specific acceptance records
docs/evidence/      captured run evidence
ops/deploy/         systemd unit and deployment notes
ops/tools/          model export, probes, watchers
```

## Site-specific tooling caveat

Scripts under `ops/tools/` address this installation (`192.168.60.0/24` Key network,
Proxmox node, landscape host). Host addresses and the camera identifier are placeholders and must
be adapted before reuse elsewhere. Nothing here contains credentials: provider keys live under
`/srv/aikey/private/` on the appliance and are read at runtime, never copied into the repo.

`ops/tools/export_ram.py`, `export_e5.py` and `tf_compat.py` reproduce the OpenVINO artifacts served
by `aikey.vision_server`; `smoke_vision.py` and `health_report.py` are read-only probes.
