# #24: two-boot Docker and Key-namespace SQL trial

Opt-in, offline acceptance instrument, not a result. Use a newly created, disposable systemd Linux VM **with no NIC, shared Docker socket, NAS mounts, other workloads, or automation starting containers**. Use its console. Require a private persisted root disk, systemd-enabled local rootful Docker Engine + Compose v2, nsenter (util-linux), psql 14+, python3, and both locally built project images under the tags in compose.yaml. Do not fetch missing dependencies. Record the source revision and expected image IDs independently. No production config, state, or credentials.

Stage the builder's independent image ID record as `key24-expected-images.json` in the guest checkout before boot testing: a JSON object mapping `emulator` and `postgres` to their full Docker image IDs (sha256: plus 64 lowercase hex characters), not registry manifest digests. Never derive this record from the running trial containers. The observer checks it at both boots.

Record the guest architecture (`uname -m`) and the OS/architecture and image ID of both loaded images (`docker image inspect`) before starting. The documented NAS uses Linux AMD64 (`docs/evidence/live-protect-7.3.70.md`); use an AMD64 guest and matching images for a NAS-architecture comparison. An ARM64 guest tests Docker restart and namespace semantics on ARM64 only. Neither substitutes for native Protect acceptance.

Stage this checkout in the VM with a writable private copy of synthetic Key lab state under `./state` (owned by 10001, including config.json with /state paths, device.crt, device.key, database-password). Use the standalone runner’s preparation step on the first offline boot: it runs tools/key24/prepare-state.sh as the Key image user with the empty private state directory mounted at /state. Plain init generates credentials but not a runnable config. The fixture uses an absent loopback controller, the disposable device public certificate as its only controller trust, and a named loopback provider without a server. Never copy live credentials or trust into the guest. The SQL test needs no live controller or model. Use compose.key24trial.yaml, not compose.yaml: the Key owns an isolated loopback namespace and PostgreSQL joins it via service:emulator. This models namespace ownership, not the NAS external interface. There is no reverse startup dependency. Do not run these commands on a development machine, shared VM or hosted CI worker.

The observer distinguishes namespace checks. `namespace-mode` checks Docker configuration: [Compose v2.40.3](https://github.com/docker/compose/blob/v2.40.3/pkg/compose/convergence.go#L306-L314) resolves the service name to the dependency container ID; [Moby](https://github.com/moby/moby/blob/v28.2.2/daemon/daemon_unix.go#L393-L420) also normalizes resolvable shared-namespace references to IDs. A matching name alone is not the expected evidence. The former `namespace-proc` stage now distinguishes missing or inaccessible Key, PostgreSQL and host links from `net-split` and `net-host-shared`. It compares the two running PIDs’ network namespace links and excludes PID 1's host namespace. `namespace-enter` executes readlink inside the Key network namespace: [nsenter](https://github.com/util-linux/util-linux/blob/v2.39.3/sys-utils/nsenter.c) executes the requested program; it does not itself print a namespace identifier. A command error is distinct from `namespace-match`, where successful output differs from the original, shared private namespace. Re-reading the target to establish a new expected value here would lose that binding. The older aggregate marker cannot distinguish these failures.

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

When an offline observation fails, the host may report a fixed `probe-*` stage.
`socket-sql` covers the container-local reference query; `tls-sql` covers the
guest credential and verified loopback connection; `sql-match` means the rows
were returned but did not satisfy the identity/TLS checks. A stage identifies
the failed check group, not a root cause. Do not publish console or SQL logs.

## Standalone AMD64 trial (opt-in)

On an isolated, unprivileged Linux build host with Bash, Git, GNU coreutils,
genisoimage, gpgv, Python 3, qemu-img and qemu-system-x86_64, use a clean
reviewed commit. No host Docker daemon, SSH credentials, sudo, paid runner,
cloud worker, or production state is needed. Allow at least 28 GiB free scratch
and 4 GiB guest RAM plus host overhead. Prefer AMD64 with accessible KVM;
without KVM the runner uses TCG under the same deadlines.

Obtain **noble-server-cloudimg-amd64.img**, **SHA256SUMS** and **SHA256SUMS.gpg**
together from one dated [Ubuntu Noble cloud image build](https://cloud-images.ubuntu.com/noble/).
Use a local public binary keyring containing the [Ubuntu cloud image signing
key](https://ubuntu.com/docs/public-images/public-images-how-to/verify-image-checksum/).
The runner checks the signed manifest's signer fingerprint and the copied image
bytes before QEMU uses them. Do not substitute an unsigned checksum or supply
a different cloud image. Use a fresh private (0700) scratch directory outside
the checkout, on a dedicated local filesystem.

```bash
tools/key24/run.sh --run-isolated /path/to/dated-noble-build /path/to/public-cloud-keyring.gpg /path/to/private-scratch
```

Preparation has outbound user-mode NAT for Ubuntu archive, base-image and pip
fetches, no port forwards. Use a build network with no access to production.
Only a read-only seed CD with the committed build inputs is attached. Inside
that guest the runner builds both project Dockerfiles and records their IDs;
it does not import images or credentials from the host. A dated cloud image
pins the OS input, **not** mutable apt repositories or the pgvector base tag;
the procedure is repeatable, rebuilds are not promised byte-identical.

After preparation shuts down, the same private disk is booted twice with
`-nic none`, no seed CD, shared filesystems, socket passthrough, SSH, or monitor.
Only the first offline boot generates private synthetic Key state and calls
Compose. The second observes Engine restart without starting services via
Compose. Both reject non-AMD64 observations. Guest output travels by serial;
private disk, seed, and unfiltered serial logs are discarded on shell exit.
If the host is forcibly killed, discard the entire private scratch run.
QEMU is limited to 70 minutes for preparation and 10 minutes per offline boot.
Only a successful exit **and both reports** in the printed directory constitute
a completed trial. A before-only report, syntax check, or preparation boot is
not reboot evidence. The optional **Disposable Key two-boot trial** workflow invokes this same
script inside a standard public-repository Ubuntu 24.04 runner (the Docker
commands run only inside QEMU). It is owner-dispatched on main, never automatic,
and publishes no guest files or receipt contents. It uses a fixed dated image,
the public key from Canonical’s keyserver, and the same signer check as a local
trial. The job fails before downloading the image if less than 29 GiB is
available; standard runners do not guarantee that capacity. Use a disposable
local Linux host meeting the unchanged 28 GiB scratch requirement if necessary,
not a paid runner. If Canonical retires the dated build, review a replacement
before changing the URL. A skipped job is not a successful trial.
