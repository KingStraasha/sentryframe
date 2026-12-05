#!/usr/bin/env bash
# Disposable Linux CI; no deployment, published port or controller connection.
set -euo pipefail
umask 077
tool="$PWD/tools/install/port-tool"
image="local-aikey-install:${INSTALL_NONCE:?}-aiport"
test "$(docker image inspect -f '{{ index .Config.Labels "org.opencontainers.image.revision" }}' "$image")" = "${SOURCE_REVISION:?}"
export PORT_IMAGE="$(docker image inspect -f '{{.Id}}' "$image")"
[[ "$PORT_IMAGE" =~ ^sha256:[a-f0-9]{64}$ ]]
PORT_ROOT=$(mktemp -d "${RUNNER_TEMP:?}/port-prep.XXXXXXXX"); export PORT_ROOT
trap 'rm -rf -- "$PORT_ROOT"' EXIT
cd "$PORT_ROOT"
openssl req -x509 -newkey rsa:2048 -nodes -days 1 -subj /CN=fixture-only \
  -keyout dummy.key -out fixture.pem 2>/dev/null
pin=$(openssl x509 -in fixture.pem -noout -fingerprint -sha256 | cut -d= -f2 | tr -d :)
echo '{"schema":"aikey-aiport-deployment-plan/2","ai_key":{"host_ip":"10.77.0.4"},"instances":[{"slot":1,"management_tcp":443,"source_kind":"protect","camera_ids":["fictional"],"host_ip":"10.77.0.2"}]}' > plan.json
provision() {
  "$tool" local-aiport-provision --plan "$PORT_ROOT/plan.json" --slot 1 --state-dir "$PORT_ROOT/slot-1" \
    --controller 10.77.0.1 --controller-cert-file "$PORT_ROOT/fixture.pem" --controller-pin "$pin"
}
provision > first.json
snapshot() { find slot-1 -type f -print0 | LC_ALL=C sort -z | xargs -0 sha256sum; }
snapshot > original.sha256
provision > second.json
snapshot > second.sha256
cmp original.sha256 second.sha256
# A synthetic registry pin for rendering only; no fetch or activation.
ref="ghcr.io/olli0103/fixture@sha256:$(printf '%064d' 0)"
"$tool" local-aiport-nas-compose --plan "$PORT_ROOT/plan.json" --slot-state "1=$PORT_ROOT/slot-1" \
  --controller-ip 10.77.0.1 --controller-pin "$pin" --nas-ip 10.77.0.3 --subnet 10.77.0.0/24 \
  --gateway 10.77.0.254 --parent eth0 --image "$ref" --uid "$(id -u)" --gid "$(id -g)" --output "$PORT_ROOT/compose.json"
snapshot > rendered.sha256
cmp original.sha256 rendered.sha256
docker compose -f compose.json config --format json > resolved.json
jq -e '.state == "created"' first.json >/dev/null
jq -e '.state == "verified_existing"' second.json >/dev/null
jq -e --arg path "$PORT_ROOT/slot-1" 'any(.services.aiport_slot_1.volumes[]; .type=="bind" and .source==$path and .target=="/state" and .bind.create_host_path==false)' compose.json >/dev/null
jq -e --arg path "$PORT_ROOT/slot-1" --arg image "$ref" \
  '(.services|length)==1 and (.services.aiport_slot_1 | .image==$image and (has("build")|not) and any(.volumes[]; .type=="bind" and .source==$path and .target=="/state"))' resolved.json >/dev/null
echo 'PASS: offline preparation, unchanged identity and host bind in resolved Compose'
