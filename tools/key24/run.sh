#!/usr/bin/env bash
# Standalone Ubuntu Noble AMD64 cloud-image rehearsal. No host Docker calls.
set -Eeuo pipefail
umask 077
die() { echo "key24: $*" >&2; exit 1; }
[[ $# == 4 && $1 == --run-isolated ]] || die 'usage: run.sh --run-isolated IMAGE-DIRECTORY PUBLIC-KEYRING EXISTING-PRIVATE-SCRATCH'
[[ $(uname -s) == Linux && $(id -u) != 0 ]] || die 'requires unprivileged Linux host'
export LC_ALL=C
root=$(git -C "$(dirname "$0")" rev-parse --show-toplevel)
inputs=$(realpath "$2"); keys=$(realpath "$3"); scratch=$(realpath "$4")
[[ -d $scratch && -O $scratch && $(stat -c %a "$scratch") == 700 ]] || die 'scratch must be owned mode 0700'
[[ $scratch != "$root" && $scratch != "$root/"* && $scratch != *,* ]] || die 'use a separate scratch filesystem/path without commas'
status=$(git -C "$root" status --porcelain --untracked-files=normal)
[[ -z $status ]] || die 'commit reviewed scripts before running'
for bin in git genisoimage gpgv qemu-img qemu-system-x86_64 timeout python3; do
    command -v "$bin" >/dev/null || die "missing $bin"
done
free=$(df -Pk "$scratch" | awk 'END{print $4}')
((free >= 28*1024*1024)) || die 'need 28 GiB free scratch'
run=$(mktemp -d "$scratch/key24.XXXXXXXX")
cd "$run"
mkdir private
trap 'rm -rf -- "$run/private"' EXIT
cd private
name=noble-server-cloudimg-amd64.img
cp -- "$inputs/SHA256SUMS" "$inputs/SHA256SUMS.gpg" .
fingerprint=D2EB44626FDDC30B513D5BB71A5D6C4C7DB87C81
gpgv --keyring "$keys" --status-fd 1 SHA256SUMS.gpg SHA256SUMS >signature
awk -v fp="$fingerprint" '$2=="VALIDSIG" && ($3==fp || $NF==fp){ok=1} END{exit !ok}' signature || die 'wrong image signer'
hash=$(awk -v n="$name" '$2==n || $2=="*"n {print $1}' SHA256SUMS)
[[ $hash =~ ^[0-9a-f]{64}$ ]] || die 'missing/ambiguous signed checksum'
[[ $(stat -c %s "$inputs/$name") -le 2147483648 ]] || die 'oversized input'
cp -- "$inputs/$name" disk.qcow2
printf '%s  disk.qcow2\n' "$hash" | sha256sum --check --status || die 'image hash mismatch'
qemu-img resize -f qcow2 disk.qcow2 22G
rev=$(git -C "$root" rev-parse HEAD)
git -C "$root" archive "$rev" Dockerfile .dockerignore pyproject.toml LICENSE THIRD_PARTY_NOTICES.txt \
    requirements-build.lock requirements-runtime.lock src deployment/postgres docs/legal/image-sources-template.md \
    tools/render_image_sources.py tools/key24 tools/key24_guest_restart.py compose.key24trial.yaml >project.tar
git -C "$root" show "$rev:tools/key24/build-guest.sh" >build.sh
cat >user-data <<'CLOUD'
#!/bin/bash
set -Eeuo pipefail
trap 'echo "KEY24 BUILD-FAILED seed" >/dev/ttyS0; systemctl --no-block poweroff' ERR
mkdir -p /run/key24-seed
mount -o ro /dev/disk/by-label/cidata /run/key24-seed
cp /run/key24-seed/build.sh /run/key24-build
umount /run/key24-seed
exec bash /run/key24-build >/var/log/key24-private-build 2>&1
CLOUD
printf 'instance-id: key24trial\nlocal-hostname: key24trial\n' >meta-data
genisoimage -quiet -output seed.iso -volid cidata -joliet -rock user-data meta-data project.tar build.sh
accel=tcg; cpu=max
if [[ $(uname -m) == x86_64 && -r /dev/kvm && -w /dev/kvm ]]; then accel=kvm; cpu=host; fi
args=(-nodefaults -no-reboot -machine pc -accel "$accel" -cpu "$cpu" -m 4096 -smp 2 -monitor none -display none
      -drive file=disk.qcow2,if=virtio,format=qcow2 -boot c)
boot() {
    local phase=$1 limit=$2; shift 2
    timeout --kill-after=10s "$limit" qemu-system-x86_64 \
        "${args[@]}" -serial "file:$phase.serial" -smbios "type=1,sku=$phase" "$@"
}
diagnose() {
    # Never stream an unfiltered serial console (cloud-init may print key material).
    local msg reason
    case $2 in
        receipt) reason='guest exited without expected receipt' ;;
        124) reason='host boot timeout' ;;
        137) reason='QEMU killed (possibly timeout escalation)' ;;
        *) reason="QEMU/timeout exit $2" ;;
    esac
    msg=$(tr -d '\r' <"$1.serial" | grep -aEx 'KEY24 (BUILD-FAILED (seed|fwread|fwphase|arch|uid|osread|osmatch|workmkdir|workcd|seedmount|seedextract|seedumount|packages|images|service)|TRIAL-(FAILED|STAGE) (preflight|engine|initialize|compose|readiness|probe|probe-(setup|containers|namespace-mode|net-key-read|net-key-missing|net-key-denied|net-pg-read|net-pg-missing|net-pg-denied|net-host-read|net-host-missing|net-host-denied|net-split|net-host-shared|namespace-enter|namespace-match|socket-sql|tls-sql|sql-match|stability|images|record)))' | tail -1) || msg='no sanitized stage marker'
    die "$1: $reason; $msg"
}
boot build 70m -nic user,model=virtio-net-pci -drive file=seed.iso,media=cdrom,readonly=on,format=raw || diagnose build "$?"
grep -qx 'KEY24 BUILD-OK' <(tr -d '\r' <build.serial) || diagnose build receipt
printf 'source=%s\ncloud_image_sha256=%s\n' "$rev" "$hash" >../inputs.txt
for phase in before after; do
    boot "$phase" 10m -nic none || diagnose "$phase" "$?"
    grep -q "^KEY24 RESULT $phase " "$phase.serial" || diagnose "$phase" receipt
    python3 - "$phase" <<'PY'
import json, sys
from pathlib import Path
phase = sys.argv[1]
prefix = ('KEY24 RESULT ' + phase + ' ').encode()
with Path(phase+'.serial').open('rb') as f:
    rows = [json.loads(line[len(prefix):]) for line in f if line.startswith(prefix)]
if len(rows) != 1 or rows[0]['nas_arch_match'] is not True:
    sys.exit('missing or invalid offline observation: '+phase)
Path('../'+phase+'.json').write_text(json.dumps(rows[0], indent=2)+'\n')
PY
done
# Cross-check the records actually received by the host, not just the guest's verdict.
python3 - "$root/tools" <<'PYHOST'
import json
import sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from key24_guest_restart import compare
before, after = (json.loads(Path("../" + phase + ".json").read_text())
                 for phase in ("before", "after"))
compare(before, after)
PYHOST
printf 'Two offline observations recorded: %s\n' "$run"
