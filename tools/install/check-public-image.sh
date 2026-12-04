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
# A private user registries.conf takes precedence over both system routing
# files and their drop-ins. Its empty sibling drop-in directory is ours too.
# Keep the host proxy, TLS verification, and signature policy in force.
export HOME="$tmp/home"
export XDG_CONFIG_HOME="$HOME/.config"
mkdir -p "$XDG_CONFIG_HOME/containers/registries.conf.d"
printf '%s\n' 'unqualified-search-registries = []' > "$XDG_CONFIG_HOME/containers/registries.conf"
# Fresh destination per check: a cached host image is not public delivery proof.
skopeo --override-os linux --override-arch "$2" copy --src-no-creds \
  "docker://$1" "dir:$tmp/image"
# Check the actual downloaded config; a requested platform alone is not evidence.
skopeo inspect --config "dir:$tmp/image" > "$tmp/config.json"
python3 - "$tmp/config.json" "$2" <<'PYCONFIG'
import json
import sys
with open(sys.argv[1], encoding="utf-8") as file:
    config = json.load(file)
if (config.get("os"), config.get("architecture")) != ("linux", sys.argv[2]):
    sys.exit("Downloaded image does not match the requested platform")
PYCONFIG
echo "Anonymous image download completed: linux/$2 $1"
