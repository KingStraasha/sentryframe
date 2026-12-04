# First AI Key management login on Apple silicon, from the image alone

Prerequisites: a running Apple `container` system, a **verified linux/arm64 AI Key
image** with both entrypoints, and macOS shell utilities. Set `KEY_IMAGE` to the
immutable AI Key reference from your verified release manifest and obtain that
exact image first. [The published alpha images are private](alpha-release.md#exact-published-subjects):
without authorized access or a separately verified local image, **stop here**.
Set `KEY_DIGEST` to the independently verified index digest (including `sha256:`),
not a digest copied from an unverified tag. Do not retag or replace the image
while using it. A local build test is not a public release or anonymous install.

Start **/bin/bash** in a private local working directory, with shell tracing off.
Run the blocks in order in that shell. The port below is inside a fresh guest, not on the host. This creates a *new* Key identity and separate admin credentials,
not an upgrade. It never starts the Key device service. The loopback controller
is a placeholder, not a deployment choice.

```bash
set -eu -o pipefail
umask 077
: "${KEY_IMAGE:?set the verified immutable AI Key image first}"
[[ ${KEY_DIGEST:?set the verified Key index digest} =~ ^sha256:[0-9a-f]{64}$ ]]
observed=$(container image inspect "$KEY_IMAGE" | /usr/bin/plutil -extract 0.configuration.descriptor.digest raw -o - -- -)
test "$observed" = "$KEY_DIGEST"
port=8765
root="$PWD/apple-first-key"
mkdir -m 700 "$root"                 # must not already exist
mkdir -m 700 "$root/key" "$root/admin"
uidgid="$(id -u):$(id -g)"
common=(--platform linux/arm64 --user "$uidgid" --read-only --cap-drop ALL --tmpfs /tmp:size=64m,mode=1777)
offline=(container run --rm --network none "${common[@]}")
"${offline[@]}" -v "$root/key:/state" "$KEY_IMAGE" init \
  --state-dir /state/key/state --config /state/key/config.json --controller 127.0.0.1
"${offline[@]}" -v "$root/admin:/admin" --entrypoint local-aikey-control "$KEY_IMAGE" \
  init --state-dir /admin/private --generate
"${offline[@]}" -v "$root/admin:/admin" --entrypoint /bin/sh "$KEY_IMAGE" -ec '
  umask 077
  openssl req -x509 -newkey rsa:2048 -nodes -days 7 -subj /CN=localhost \
    -addext subjectAltName=IP:127.0.0.1 -keyout /admin/private/local.key -out /admin/private/local.pem
  chmod 600 /admin/private/local.key /admin/private/local.pem'
```

The private admin state is a guest-created subdirectory: on Apple Container the
bind mount root itself can appear guest-root-owned, which the admin ownership
guard correctly rejects. Do not relax permissions or run the listener as root.

The management listener refuses wildcard binds. Use one fresh, internal
(host-only) network, its single assigned guest IPv4 address, and connect directly from the Mac to that guest. Do not publish any ports.
The TLS name and HTTP origin remain loopback; curl selects the guest transport
address explicitly. No controller/provider traffic or device port is needed.

```bash
name="aikey-$(uuidgen | tr '[:upper:]' '[:lower:]')"
printf '%s\n' "$name" > "$root/resource-name"
container network create --internal "$name"
container run --detach --name "$name" --network "$name" "${common[@]}" \
  -v "$root/key:/state" -v "$root/admin:/admin" \
  --entrypoint /bin/sh "$KEY_IMAGE" -ec '
    set -- $(hostname -I) "$1"
    test "$#" -eq 2
    exec local-aikey-control run --state-dir /admin/private --aikey-config /state/key/config.json \
      --aikey-state-dir /state/key/state --bind "$1" --port "$2" \
      --origin "https://127.0.0.1:$2" --tls-certificate /admin/private/local.pem \
      --tls-private-key /admin/private/local.key' sh "$port"
```

Authenticate without printing the bootstrap password or putting it in argv.
Trust just the locally generated certificate for these requests; no system
trust import or TLS warning bypass. A successful anonymous redirect alone
does not qualify the protected page.

```bash
origin="https://127.0.0.1:$port"
guest=$(container exec "$name" hostname -I | awk 'NF == 1 {print $1}')
test -n "$guest"
client=(/usr/bin/curl --disable --noproxy '*' --connect-to "127.0.0.1:$port:$guest:$port" --cacert "$root/admin/private/local.pem" --silent --show-error --max-time 4)
tmp=$(mktemp -d)
trap 'rm -f "$tmp/cookies" "$tmp/fleet"; rmdir "$tmp"' EXIT
code=$("${client[@]}" --retry 10 --retry-connrefused --retry-max-time 25 --retry-delay 1 \
  -o /dev/null -w '%{http_code} %{redirect_url}' "$origin/management")
test "$code" = "303 $origin/login"
code=$(tr -d '\n' < "$root/admin/private/admin-bootstrap-password" | "${client[@]}" \
  --data-urlencode 'password@-' -H "Origin: $origin" -c "$tmp/cookies" \
  -o /dev/null -w '%{http_code} %{redirect_url}' "$origin/login")
test "$code" = "303 $origin/"
code=$("${client[@]}" -b "$tmp/cookies" -o "$tmp/fleet" -w '%{http_code}' "$origin/management")
test "$code" = 200
grep -Fq '<h1>Fleet overview</h1>' "$tmp/fleet"
echo 'Verified authenticated management'
rm -f "$tmp/cookies" "$tmp/fleet"; rmdir "$tmp"; trap - EXIT
```

This tests HTTPS management via curl, not browser trust, adoption, or inference.
For normal browser access use a certificate already trusted by that browser
with the correct origin/SAN, not a trust-store change or an exception.
The seven-day local certificate is for this first-login check, not ongoing
certificate management. Treat both state trees as private. On failure, stop and
inspect the retained attempt; never replay initialization against it. To stop
and remove only this management guest/network, retain both state trees and run
the following (recover `name` from the private `resource-name` if necessary):

```bash
running=$(container list -q)
if grep -Fxq -- "$name" <<< "$running"; then container stop "$name"; fi
all=$(container list -aq)
if grep -Fxq -- "$name" <<< "$all"; then container delete "$name"; fi
all=$(container list -aq)
if grep -Fxq -- "$name" <<< "$all"; then echo "Guest still present" >&2; exit 1; fi
nets=$(container network list -q)
if grep -Fxq -- "$name" <<< "$nets"; then container network delete "$name"; fi
```

## Local acceptance, 5 December 2026

On arm64 macOS 27.0.1 with Apple Container 1.6.1, the [regression
runner](../tools/check_apple_key_management.sh) executed these literal blocks
outside the checkout with the existing **local** Key QA image, index
`sha256:3380f2c49481c0080a12e0c61399099be843b49f966004db602dbba84945a6d0`.
Anonymous management returned 303 to login; generated administrator login
returned 303 to the canonical root; the authenticated management request returned
200 with the fleet heading. Cleanup removed the test container and internal
network, and replay refused the existing state root. No registry pull,
public image availability, signed-image execution, browser session, independent
operator or real controller/provider acceptance is inferred from this run.
