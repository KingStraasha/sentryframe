#!/usr/bin/env bash
# Disposable GitHub-hosted runner only. Neither images nor state leave this host.
set -euo pipefail
[[ ${GITHUB_ACTIONS:-} == true && ${RUNNER_ENVIRONMENT:-} == github-hosted ]]
src=$PWD
[[ $(git -C old-source rev-parse HEAD) == a3da9c21715dade37fbe3a25529fa85fd17dc430 ]]
work=$(mktemp -d "${RUNNER_TEMP:?}/rollback.XXXXXXXX")
cd "$work"
mkdir a b
git -C "$src/old-source" archive HEAD | tar -x -C a
git -C "$src" archive HEAD | tar -x -C b
# A private rehearsal only: never edit the checkout, tag or release metadata.
python3 - <<'PY'
from pathlib import Path
for name, prefix in [('pyproject.toml','version'), ('src/aikey/__init__.py','__version__')]:
    p = Path('b') / name
    old = f'{prefix} = "0.1.0a1"'
    lines = p.read_text().splitlines(keepends=True)
    if lines.count(old+'\n') != 1:
        raise SystemExit('unexpected base version: review the rehearsal pair')
    p.write_text(''.join(f'{prefix} = "0.1.0a2"\n' if line == old+'\n' else line for line in lines))
PY
# Extract the Ubuntu-signed package without installing or enabling a host service.
sudo apt-get update -qq
apt-get download docker-registry
dpkg-deb -x ./docker-registry_*.deb registry-bin
cat > registry.yml <<YAML
version: 0.1
storage:
  filesystem:
    rootdirectory: $work/blobs
http:
  addr: 127.0.0.1:15000
YAML
./registry-bin/usr/bin/docker-registry serve registry.yml >registry.log 2>&1 &
registry_pid=$!
trap 'kill "$registry_pid" 2>/dev/null || true' EXIT
curl -fsS --retry 10 --retry-connrefused http://127.0.0.1:15000/v2/ >/dev/null
refs=()
for phase in a b; do
    tag=127.0.0.1:15000/key:$phase
    docker build -q -t "$tag" "$phase"
    docker push "$tag"
    pin=$(docker image inspect --format '{{index .RepoDigests 0}}' "$tag")
    [[ $pin =~ ^127\.0\.0\.1:15000/key@sha256:[0-9a-f]{64}$ ]]
    refs+=("$pin")
done
python3 "$src/tools/key_rollback/qualify.py" "${refs[@]}"
