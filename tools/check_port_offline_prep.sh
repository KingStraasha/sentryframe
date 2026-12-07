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
cleanup() {
  local rc=$?
  if [[ -s "$PORT_ROOT/service.cid" ]]; then
    docker rm -f "$(cat "$PORT_ROOT/service.cid")" >/dev/null || exit 1
  fi
  rm -rf -- "$PORT_ROOT" || exit 1
  exit "$rc"
}
trap cleanup EXIT
cd "$PORT_ROOT"
openssl req -x509 -newkey rsa:2048 -nodes -days 1 -subj /CN=fixture-only \
  -keyout dummy.key -out fixture.pem 2>/dev/null
pin=$(openssl x509 -in fixture.pem -noout -fingerprint -sha256 | cut -d= -f2 | tr -d :)
# Derive the plan with the installed Port CLI, not a handcrafted plan.
printf '%s\n' '{"schema":"aikey-camera-preflight/1","cameras":[{"id":"000000000000000000000001","model":"UVC G3 Test Camera","state":"CONNECTED","processing_class":"legacy_ingress_needed"}]}' > inventory.json
"$tool" local-aiport-plan --inventory "$PORT_ROOT/inventory.json" --ai-port-ip 10.77.0.2 --ai-key-ip 10.77.0.4 --camera-scope legacy-and-g3-g5 --output "$PORT_ROOT/plan.json"
jq -e '.ai_port_instances_required == 1 and .instances[0].host_ip == "10.77.0.2" and .instances[0].camera_ids == ["000000000000000000000001"]' plan.json >/dev/null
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
# Anchor TLS to the identity saved before first start, not a certificate
# obtained from the listener. Exercise the image's real default entrypoint.
device_pin=$(openssl x509 -in slot-1/device.crt -outform DER | sha256sum | cut -d' ' -f1)
docker run --detach --cidfile "$PORT_ROOT/service.cid" --pull=never --network none \
  --user "$(id -u):$(id -g)" --read-only --cap-drop ALL --security-opt no-new-privileges \
  --tmpfs /tmp:rw,nosuid,nodev,size=64m,mode=1777 \
  --mount "type=bind,src=$PORT_ROOT/slot-1,dst=/state" "$PORT_IMAGE" \
  --config /state/config.json --bind 127.0.0.1 --port 8443 >/dev/null
docker exec -i "$(cat service.cid)" python - "$device_pin" <<'PY'
import asyncio
import socket
import sys

import aiohttp


async def probe():
    assert {name for _, name in socket.if_nameindex()} == {"lo"}
    pin = aiohttp.Fingerprint(bytes.fromhex(sys.argv[1]))
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=2)) as client:
        for attempt in range(20):
            try:
                async with client.get("https://127.0.0.1:8443/healthz", ssl=pin,
                                      allow_redirects=False) as response:
                    assert response.status == 200
                    result = await response.json()
                break
            except aiohttp.ClientConnectorError:
                if attempt == 19:
                    raise
                await asyncio.sleep(0.5)
    assert result["service"] == "aiport-candidate"
    assert all(result[k] is False for k in ("adopted", "adoption_pending", "control_connected"))
    assert all(type(result[k]) is int and result[k] == 0
               for k in ("active_streams", "streams_with_decoded_frames"))


asyncio.run(probe())
PY
echo 'PASS: isolated first start, pinned HTTPS 200, unadopted, disconnected, zero streams'
