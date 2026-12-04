#!/bin/bash
# macOS-only integration test. Inputs: KEY_IMAGE and independent KEY_DIGEST.
set -eu -o pipefail
umask 077
doc="$(cd "$(dirname "$0")/../docs" && pwd)/apple-key-management-first.md"
dir=$(mktemp -d)
cd "$dir"
# Run the operator's literal recipe, including shutdown, with no repo mounts.
awk '/^```bash$/{inside=1; next} /^```$/{inside=0} inside' "$doc" > recipe
if ! /bin/bash recipe; then
  echo "FAILED: private attempt retained at $dir; inspect before cleanup." >&2
  exit 1
fi
root="$dir/apple-first-key"
test -s "$root/key/key/config.json"
test -s "$root/admin/private/admin-password-record"
name=$(cat "$root/resource-name")
containers=$(container ls -a)
networks=$(container network ls)
if grep -Fq "$name" <<< "$containers$networks"; then exit 1; fi
# Replaying the same recipe must stop at mkdir, before any resource allocation.
snapshot() {
  (cd "$root" && find key admin -type f -exec shasum -a 256 {} + | LC_ALL=C sort)
}
snapshot > before
if LC_ALL=C /bin/bash recipe >replay.log 2>&1; then exit 1; fi
grep -Fxq "mkdir: $root: File exists" replay.log
snapshot > after
cmp -s before after
cd /
rm -rf -- "$dir"
echo 'PASS: fresh Apple Key management, protected route, cleanup and replay refusal'
