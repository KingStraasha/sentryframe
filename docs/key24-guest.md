# #24: two-boot Docker and Key-namespace SQL trial

Manual, offline acceptance instrument, not a result or CI job. Use a newly created, disposable systemd Linux VM **with no NIC, shared Docker socket, NAS mounts, other workloads, or automation starting containers**. Use its console. Require a private persisted root disk, systemd-enabled local rootful Docker Engine + Compose v2, nsenter (util-linux), psql 14+, python3, and both locally built project images under the tags in compose.yaml. Do not fetch missing dependencies. Record the source revision and expected image IDs independently. No production config, state, or credentials.

Stage the builder's independent image ID record as `key24-expected-images.json` in the guest checkout before boot testing: a JSON object mapping `emulator` and `postgres` to their full Docker image IDs (sha256: plus 64 lowercase hex characters), not registry manifest digests. Never derive this record from the running trial containers. The observer checks it at both boots.

Record the guest architecture (`uname -m`) and the OS/architecture and image ID of both loaded images (`docker image inspect`) before starting. The documented NAS uses Linux AMD64 (`docs/evidence/live-protect-7.3.70.md`); use an AMD64 guest and matching images for a NAS-architecture comparison. An ARM64 guest tests Docker restart and namespace semantics on ARM64 only. Neither substitutes for native Protect acceptance.

Stage this checkout in the VM with a writable private copy of synthetic Key lab state under `./state` (owned by 10001, including config.json with /state paths, device.crt, device.key, database-password). Example input: the earlier private synthetic `key24-linux-oci.WvNDA6/wire/device` contents; never mount the original. The SQL test needs no live controller or model. Use compose.key24trial.yaml, not compose.yaml: the Key owns an isolated loopback namespace and PostgreSQL joins it via service:emulator. This models namespace ownership, not the NAS external interface. There is no reverse startup dependency. Do not run these commands on a development machine, shared VM or hosted CI worker.

Inside the VM as root, from the checkout, run this Bash block only after confirming isolation. It deliberately refuses pre-existing containers or volumes:

```bash
set -eu
umask 077
unset DOCKER_CONTEXT DOCKER_HOST DOCKER_TLS_VERIFY DOCKER_CERT_PATH
systemd-detect-virt --vm
systemctl is-enabled --quiet docker.service
d=(docker --host=unix:///run/docker.sock)
containers=$("${d[@]}" ps -aq)
volumes=$("${d[@]}" volume ls -q)
test -z "$containers$volumes"
test -s state/config.json
test -s state/database-password
test -s state/device.crt
test -s state/device.key
printf 'key24trial\n' >/etc/key24-disposable-guest
CONSOLE_IP=127.0.0.1 "${d[@]}" compose -f compose.key24trial.yaml -p key24trial --profile search up --pull never --no-build -d
python3 tools/key24_guest_restart.py before
```

Only once key24-before.json exists and the command succeeded, reboot **that VM only** from its hypervisor. After the new boot do not start/restart containers, launch Compose, or run a recovery service. At the guest console, in the same checkout as root with Docker overrides unset:

```bash
python3 tools/key24_guest_restart.py after
```

Keep both JSON observations privately plus the operator's reboot record; discard the entire VM. No cleanup or restart is issued by the observer. It compares boot IDs, Engine/machine identity, retained container/image IDs and new start times under unless-stopped. Before and after it joins the running Key PID's netns, checks its inode, and queries PostgreSQL **over verified TLS/TCP** on guest loopback, matching role/database/pgvector/cluster ID to a separate local database-container reference. It requires two stable samples 11 seconds apart. This proves eventual reachability under the measured boot, not launch order, automatic app-level reconnection, serving real Protect traffic, inference, or production search. A missing observation, credential/TLS failure or changed cluster is not a pass.
