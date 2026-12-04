#!/bin/sh
# Disposable offline guest only; no controller, provider, or production trust.
set -eu
umask 077
state=${1:?private fixture directory required}
cfg="$state/config.json"
local-aikey init --config "$cfg" --state-dir "$state" --controller 127.0.0.1 >/dev/null
cp "$state/device.crt" "$state/controller-ca.pem"
local-aikey provider openai-compatible --config "$cfg" --model offline-fixture \
    --base-url http://127.0.0.1:11434/v1 >/dev/null
local-aikey check --config "$cfg" >/dev/null
