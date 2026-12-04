#!/usr/bin/env bash
# Invoked by cloud-init only on the networked image-preparation boot.
set -Eeuo pipefail
umask 077
stage=fwmodule
trap 'printf "KEY24 BUILD-FAILED %s\n" "$stage" >/dev/ttyS0; systemctl --no-block poweroff; exit 1' ERR
modprobe qemu_fw_cfg
stage=fwread
phase=$(< /sys/firmware/qemu_fw_cfg/by_name/opt/key24/phase/raw)
stage=fwphase
[[ $phase == build ]] || false
stage=arch
[[ $(uname -m) == x86_64 ]] || false
stage=uid
[[ $(id -u) == 0 ]] || false
stage=osread
[[ -r /etc/os-release ]] || false
source /etc/os-release
stage=osmatch
[[ ${ID:-} == ubuntu && ${VERSION_CODENAME:-} == noble ]] || false
stage=workmkdir
mkdir -m 700 /opt/key24
stage=workcd
cd /opt/key24
stage=seedmount
mount -o ro /dev/disk/by-label/cidata /mnt
stage=seedextract
tar xf /mnt/project.tar
stage=seedumount
umount /mnt
stage=packages
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -qy docker.io docker-compose-v2 postgresql-client util-linux
systemctl enable --now docker
docker compose version
stage=images
docker build --platform linux/amd64 --iidfile emulator.id -t local-aikey:0.1.0 .
docker build --platform linux/amd64 --iidfile postgres.id -t local-aikey-postgres:0.1.0 deployment/postgres
python3 - <<'PY'
import json
from pathlib import Path
Path('key24-expected-images.json').write_text(json.dumps({
    role: Path(role+'.id').read_text().strip() for role in ('emulator','postgres')}))
PY
stage=service
printf 'key24trial\n' >/etc/key24-disposable-guest
touch /etc/cloud/cloud-init.disabled
install -m 644 tools/key24/trial.service /etc/systemd/system/key24trial.service
systemctl enable key24trial.service
sync
echo 'KEY24 BUILD-OK' >/dev/ttyS0
systemctl --no-block poweroff
