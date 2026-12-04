#!/usr/bin/env bash
# Run only on a disposable Linux CI runner, after the exact-commit Key image build.
set -euo pipefail
umask 077
root="$(pwd)"
image="local-aikey-install:${INSTALL_NONCE:?}-aikey"
test "$(docker image inspect -f '{{ index .Config.Labels "org.opencontainers.image.revision" }}' "$image")" = "${SOURCE_REVISION:?}"
dir="$(mktemp -d "${RUNNER_TEMP:?}/management.XXXXXXXX")"
cd "$dir"
base=(docker compose --project-name "management-${INSTALL_NONCE}" --profile management -f compose.yaml)
compose=("${base[@]}" -f fixture.json)
cleanup() {
  result=$?
  if [[ -s fixture.json ]]; then "${compose[@]}" down --timeout 3 || result=1; fi
  rm -rf -- "$dir"
  exit "$result"
}
trap cleanup EXIT
mkdir -m 700 first-run-state first-run-admin
export AIKEY_UID="$(id -u)" AIKEY_GID="$(id -g)"
# Resolve the real generator's mounts, command and entrypoint. Override only
# the unpublishable PR image reference and append the documented TLS options.
ref="ghcr.io/olli0103/fixture@sha256:$(printf '%064d' 0)"
python "$root/tools/install/render-key-project.py" --management "$ref" > compose.yaml
"${base[@]}" config --format json > resolved.json
python - "$image" <<'PY'
import json, sys
from pathlib import Path
args = json.loads(Path("resolved.json").read_text())["services"]["management"]["command"]
tls = ["--origin", "https://127.0.0.1:8765", "--tls-certificate", "/admin/test.pem",
       "--tls-private-key", "/admin/test.key"]
Path("fixture.json").write_text(json.dumps({"services": {
    "emulator": {"image": sys.argv[1]}, "management": {"image": sys.argv[1], "command": args + tls}}}))
PY
openssl req -x509 -newkey rsa:2048 -nodes -days 1 -subj '/CN=management-fixture' \
  -addext 'subjectAltName=IP:127.0.0.1' -keyout first-run-admin/test.key \
  -out first-run-admin/test.pem >/dev/null 2>&1
chmod 600 first-run-admin/test.{pem,key}
run=(run --rm -T --pull never --no-deps)
# Exercise the release-directory operator's offline preparation command, not
# low-level init. These documentation addresses are never contacted by setup.
"${compose[@]}" "${run[@]}" emulator setup --directory /state/key \
  --controller 192.0.2.1 --device-ip 192.0.2.110 --protect-version 7.3.74 \
  --provider ollama --model fixture-vision
"${compose[@]}" "${run[@]}" management init --state-dir /admin --generate
"${compose[@]}" up --no-deps --pull never -d management
origin=https://127.0.0.1:8765
client=(curl --disable --noproxy '*' --cacert first-run-admin/test.pem --silent --show-error --max-time 4)
observed="$("${client[@]}" --retry 10 --retry-connrefused --retry-max-time 25 --retry-delay 1 \
  -o /dev/null -w '%{http_code} %{redirect_url}' "$origin/")"
test "$observed" = "303 $origin/login"
# Keep the throwaway bootstrap password and session out of argv and CI logs.
observed="$(tr -d '\n' < first-run-admin/admin-bootstrap-password | "${client[@]}" \
  --data-urlencode 'password@-' -H "Origin: $origin" -c cookies -o /dev/null \
  -w '%{http_code} %{redirect_url}' "$origin/login")"
test "$observed" = "303 $origin/"
test "$("${client[@]}" -b cookies -o page -w '%{http_code}' "$origin/")" = 200
grep -Fq 'No AI Port configuration is attached' page
test "$("${client[@]}" -b cookies -o fleet -w '%{http_code}' "$origin/management")" = 200
grep -Fq '<h1>Fleet overview</h1>' fleet
grep -Fq "href='/management/models'" fleet
echo 'PASS: verified TLS, anonymous login redirect, authenticated Key-only management page'
