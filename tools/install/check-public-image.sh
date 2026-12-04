#!/usr/bin/env bash
# Release QA: never runs an image, logs in, or reads a production state volume.
set -euo pipefail
export LC_ALL=C
if [[ $# != 2 || ! $1 =~ ^ghcr\.io/olli0103/[a-z0-9][a-z0-9._-]*@sha256:[0-9a-f]{64}$ || ! $2 =~ ^(amd64|arm64)$ ]]; then
  echo 'Usage: check-public-image.sh VERIFIED_GHCR_DIGEST amd64|arm64' >&2
  exit 2
fi
command -v skopeo >/dev/null || { echo 'Install skopeo on the QA host first.' >&2; exit 2; }
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
# Fresh destination per check: a cached host image is not public delivery proof.
skopeo --override-os linux --override-arch "$2" copy --src-no-creds \
  "docker://$1" "dir:$tmp/image"
echo "Anonymous image download completed: linux/$2 $1"
