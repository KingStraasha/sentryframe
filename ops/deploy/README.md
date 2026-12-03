# Deployment notes (this installation)

## Image pinning

`compose.yaml` pins `local-aikey:<tag>` by tag, not digest. Record the base commit for every tag
in service, because a tag can encode an operator patch.

| Tag | Base | Delta |
|---|---|---|
| `local-aikey:0.1.0-74114-20261203` | upstream `157f54f0` (merge of `origin/main` on 2026-12-03) | carries the Protect **7.4.114** operator override (PR #360, `e547ea73`) |

## Why the appliance is not yet on the mirrored commit

`local-aikey:0.1.0-00db9ee` was built from the mirrored upstream commit and **refuses to start** with
this Key's config:

```
ERROR aikey: worker.continuous requires a Protect version with caption evidence,
callbacks and MP4 exports
```

Protect 7.4.114 is not in upstream's accepted/unverified version set; that support is PR #360.
Until #360 merges, the appliance must run an image that contains the override, so the image tag —
not the git checkout — is the authoritative pin. After #360 merges:

```sh
pct exec 112 -- git -C /srv/aikey/src fetch origin
pct exec 112 -- git -C /srv/aikey/src checkout -B deploy/74114 origin/main
pct exec 112 -- docker build -t local-aikey:0.1.0-<newsha> /srv/aikey/src
# update the image: line in compose.yaml, then:
pct exec 112 -- docker compose -f /srv/aikey/deploy/compose.yaml up -d --force-recreate
```

Images built from `/srv/aikey/src` do **not** record their commit: the build's `git rev-parse`
fails on the aikey/root ownership split, so the image ends up with no revision label. Always pass it
explicitly, otherwise a tag is the only provenance you have:

```sh
SHA=$(pct exec 112 -- git -c safe.directory=/srv/aikey/src -C /srv/aikey/src rev-parse --short HEAD)
pct exec 112 -- docker build --network=host \
  --label org.opencontainers.image.revision="$SHA" \
  --label org.opencontainers.image.source=https://github.com/Olli0103/unifi-protect-local-ai \
  -t local-aikey:0.1.0-$SHA /srv/aikey/src
```

Verify immediately afterwards: `/healthz` → `device.adopted`, `device.connected`, `search.connected`,
and a `worker.ram_tagging` block. A start that loops on a version error is the signature of a
missing override.

## State that must never enter git

- `/srv/aikey/private/` — provider keys, console pin material (read-only mount)
- `/srv/aikey/deploy/state/key5/` — Key state, passwords, `session-search/search-profile.json`
- `/srv/aikey/vision/models/` — operator-supplied OpenVINO weights (~880 MB)
