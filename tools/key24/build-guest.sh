#!/usr/bin/env bash
# Invoked by cloud-init only on the networked image-preparation boot.
set -Eeuo pipefail
umask 077
stage=preflight
trap 'printf "KEY24 BUILD-FAILED %s\n" "$stage" >/dev/ttyS0; systemctl --no-block poweroff' ERR
modprobe qemu_fw_cfg
[[ $(cat /sys/firmware/qemu_fw_cfg/by_name/opt/key24/phase/raw) == build ]]
[[ $(uname -m) == x86_64 && $(id -u) == 0 ]]
source /etc/os-release
[[ $ID == ubuntu && $VERSION_CODENAME == noble ]]
mkdir -m 700 /opt/key24
cd /opt/key24
mount -o ro /dev/disk/by-label/cidata /mnt
tar xf /mnt/project.tar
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
