# First AI Port on Apple Container: isolated, not adopted

With a running Apple Container 1.6.1 system on Apple silicon and an already
verified **linux/arm64 AI Port** image, you can prepare a new identity and run
the actual candidate HTTPS service without a checkout, host Python, LAN
listener, Key, or Protect access. This walkthrough deliberately uses a fictional
one-slot plan and throwaway controller trust. **Never promote its state into
a deployment.** For real state use a reviewed addressed plan, the controller's
public certificate and an independently verified controller fingerprint; the
[host reconciliation](aiport-apple-reconcile.md) and
[enrollment](first-run-aiport.md#first-native-enrollment-protect-7374) procedures
are distinct, separately authorized steps.

Run the blocks in order in one fresh `/bin/bash` shell with tracing off. Set
`PORT_IMAGE` to the exact already-local AI Port reference and `PORT_DIGEST`
to its independently verified index digest (`sha256:…`). Do not retag or
replace it during the run. No pull or build is required. If verification fails,
stop. A verified local source build is not a signed release image.

```bash
set -eu -o pipefail
umask 077
: "${PORT_IMAGE:?set the verified local Port image}"
[[ ${PORT_DIGEST:?set the verified index digest} =~ ^sha256:[0-9a-f]{64}$ ]]
observed=$(container image inspect "$PORT_IMAGE" | /usr/bin/plutil -extract 0.configuration.descriptor.digest raw -o - -- -)
test "$observed" = "$PORT_DIGEST"
root=$(mktemp -d "${TMPDIR:-/tmp}/apple-first-port.XXXXXXXX")
root=$(cd "$root" && pwd -P)
name="aiport-$(uuidgen | tr '[:upper:]' '[:lower:]')"
printf 'Test guest: %s\nDisposable synthetic state: %s\n' "$name" "$root"
common=(--platform linux/arm64 --network none --user "$(id -u):$(id -g)" --read-only --cap-drop ALL --tmpfs /tmp:size=64m,mode=1777 -v "$root:/work")
offline=(container run --rm "${common[@]}")
# Create the private parent inside the guest, not at the bind mount root.
"${offline[@]}" --entrypoint /bin/sh "$PORT_IMAGE" -ec '
  umask 077
  mkdir -m 700 /work/private
  cd /work/private
  openssl req -x509 -newkey rsa:2048 -nodes -days 1 -subj /CN=fixture-only \
    -keyout /tmp/fixture.key -out fixture.pem 2>/dev/null
  printf "%s\n" "{\"schema\":\"aikey-aiport-deployment-plan/2\",\"instances\":[{\"slot\":1,\"source_kind\":\"protect\",\"camera_ids\":[\"fictional\"],\"host_ip\":\"10.77.0.2\"}]}" > plan.json'
provision() {
  "${offline[@]}" --entrypoint /bin/sh "$PORT_IMAGE" -ec '
    set -eu
    cd /work/private
    pin=$(openssl x509 -in fixture.pem -noout -fingerprint -sha256)
    pin=$(printf "%s" "${pin#*=}" | tr -d :)
    exec local-aiport-provision --plan plan.json --slot 1 --state-dir /work/private/port \
      --controller 10.77.0.1 --controller-cert-file fixture.pem --controller-pin "$pin"'
}
provision   # expect state: created
provision   # expect state: verified_existing; does not rotate the identity
```

Preparation alone is not a listening service. Start the default **Port**
entrypoint with guest loopback only. The fictional controller has no route;
a control-connection failure is expected, not a reason to attach a network.

```bash
container run --detach --name "$name" "${common[@]}" "$PORT_IMAGE" \
  --config /work/private/port/config.json --bind 127.0.0.1 --port 8443
# Only the guest uses Python (from the verified image).
container exec -i "$name" python - <<'PY'
import asyncio, socket
from pathlib import Path
import aiohttp

async def probe():
    assert {name for _, name in socket.if_nameindex()} == {"lo"}
    import hashlib, ssl
    cert = Path("/work/private/port/device.crt").read_text()
    pin = aiohttp.Fingerprint(hashlib.sha256(ssl.PEM_cert_to_DER_cert(cert)).digest())
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=2)) as client:
        for attempt in range(15):
            try:
                async with client.get("https://127.0.0.1:8443/healthz", ssl=pin,
                                      allow_redirects=False) as response:
                    assert response.status == 200
                    result = await response.json()
                break
            except aiohttp.ClientConnectorError:
                if attempt == 14:
                    raise
                await asyncio.sleep(0.5)
    assert result["service"] == "aiport-candidate"
    assert all(result[k] is False for k in ("adopted", "adoption_pending", "control_connected"))
    assert result["active_streams"] == result["streams_with_decoded_frames"] == 0
    print("Port HTTPS ready; unadopted, disconnected, zero streams")

asyncio.run(probe())
PY
```

Before startup, keep the printed test guest name and disposable state path.
If a probe fails, `set -e` can exit the setup shell. In a **fresh Bash shell**,
run the following and paste only the two values printed for this attempt:

```bash
read -r -p 'Test guest name: ' name
read -r -p 'Disposable state directory: ' root
if [[ $name =~ ^aiport-[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$ &&
      $root == /*/apple-first-port.???????? ]]; then
  container delete --force "$name" &&
    printf 'Guest removed. Discard only this synthetic state directory: %s\n' "$root"
fi
```

This targets one guest whether running or stopped. If deletion reports an
error, check `container list --all` before discarding state. Once that guest
is confirmed absent, discard only the recorded disposable directory (it
contains the private test key). Do not remove any deployment directory.

A successful probe proves a TLS listener presenting the generated certificate
and the passive runtime state reported above, not controller connectivity,
adoption, pairing, inference, or LAN reachability.

[Qualification record](evidence/apple-port-first-20261205.md).
