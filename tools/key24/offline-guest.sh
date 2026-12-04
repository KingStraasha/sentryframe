#!/usr/bin/env bash
set -Eeuo pipefail
umask 077
stage=preflight
trap 'printf "KEY24 TRIAL-FAILED %s\n" "$stage" >/dev/ttyS0; systemctl --no-block poweroff' ERR
enter() { stage=$1; printf 'KEY24 TRIAL-STAGE %s\n' "$stage" >/dev/ttyS0; }
enter preflight
phase=$(cat /sys/class/dmi/id/product_sku)
[[ $phase == before || $phase == after ]] || false
[[ $(cat /etc/key24-disposable-guest) == key24trial && $(uname -m) == x86_64 ]]
for iface in /sys/class/net/*; do [[ ! -e $iface/device ]]; done
enter engine
systemctl is-active --quiet docker
systemctl is-enabled --quiet docker
d=(docker --host=unix:///run/docker.sock)
if [[ $phase == before ]]; then
    enter initialize
    ids=$("${d[@]}" ps -aq)
    volumes=$("${d[@]}" volume ls -q)
    [[ -z $ids$volumes && ! -e state && ! -e key24-before.json ]]
    install -d -m 700 -o 10001 -g 10001 state
    "${d[@]}" run --rm --pull never --network none --cap-drop ALL --security-opt no-new-privileges \
        -i --entrypoint /bin/sh -v "$PWD/state:/state" \
        local-aikey:0.1.0 -s -- /state <tools/key24/prepare-state.sh
    enter compose
    CONSOLE_IP=127.0.0.1 "${d[@]}" compose -f compose.key24trial.yaml -p key24trial --profile search up --pull never --no-build -d
else
    [[ $phase == after && -s key24-before.json && ! -e key24-after.json ]]
fi
enter readiness
for ((i=0;i<60;i++)); do
    running=$("${d[@]}" ps --filter label=com.docker.compose.project=key24trial --format '{{.Label "com.docker.compose.service"}}' | sort)
    [[ $running != $'emulator\npostgres' ]] || break
    sleep 2
done
[[ $running == $'emulator\npostgres' ]]
enter probe
if detail=$(trap - ERR; python3 tools/key24_guest_restart.py "$phase"); then
    :
else
    case "$detail" in
        setup|containers|namespace-mode|net-key-read|net-key-missing|net-key-denied|net-pg-read|net-pg-missing|net-pg-denied|net-host-read|net-host-missing|net-host-denied|net-split|net-host-shared|namespace-enter|namespace-match|socket-sql|tls-sql|sql-match|stability|images|record) stage=probe-$detail ;;
    esac
    false
fi
python3 - "$phase" >/dev/ttyS0 <<'PY'
import json, sys
from pathlib import Path
phase = sys.argv[1]
record = json.loads(Path(f'key24-{phase}.json').read_text())
if record['nas_arch_match'] is not True:
    raise SystemExit('wrong architecture')
print('KEY24 RESULT', phase, json.dumps(record, separators=(',', ':')))
PY
sync
systemctl --no-block poweroff
