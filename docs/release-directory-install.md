# Initialize a fresh Key and management site from a verified image

Use a **native Linux Docker Engine**, Docker Compose v2, Bash and an ordinary
non-root operator account with Docker access. This bind-mount recipe assumes
container IDs map directly to host IDs; do not use it as-is with rootless Docker
or user-namespace remapping. No Git, Python, source build or host package install.
Use a trusted private parent directory on local storage. Both new state trees
must remain on that host. Do not mount an existing installation or copy its keys.

Obtain the **Key** index (not the AI Port index) from a separately
[verified release](releasing.md#verify-before-installation). Use a version
that includes the management commands you need. The published alpha images
are private: you need authorized pull access or the exact verified image
already available on the engine. A digest check is not signature verification.
No new release or registry access is implied by these instructions.

Set these inputs in Bash first, replacing all example values:

```bash
VERIFIED_KEY_INDEX='paste-full-verified-ghcr.io/olli0103/KEY@sha256:digest'
CONTROLLER='192.0.2.1'
DEVICE_IP='192.0.2.110'
PROTECT_VERSION='7.3.74'
VISION_MODEL='your-installed-ollama-model'
```

From the trusted parent, copy the **whole block**. It refuses to reuse
`key-release-install`, including a partial installation. It pins the digest
in the Compose file, saves the numeric service account in a private `.env`,
and initializes offline; it starts neither server. If any step fails, stop
and inspect the retained directory, not an existing installation.

```bash
(
  set -eu
  umask 077
  [[ $(id -u) != 0 && $(id -g) != 0 ]] || { echo 'Use a non-root account and group' >&2; exit 1; }
  [[ ${VERIFIED_KEY_INDEX:-} =~ ^ghcr\.io/olli0103/[a-z0-9][a-z0-9._-]*@sha256:[0-9a-f]{64}$ ]] ||
    { echo 'Expected the verified immutable Key image reference' >&2; exit 1; }
  : "${CONTROLLER:?}" "${DEVICE_IP:?}" "${PROTECT_VERSION:?}" "${VISION_MODEL:?}"
  mkdir -m 700 key-release-install
  cd ./key-release-install
  mkdir -m 700 first-run-state first-run-admin
  printf 'AIKEY_UID=%s\nAIKEY_GID=%s\n' "$(id -u)" "$(id -g)" > .env
  sed "s|VERIFIED_KEY_INDEX|$VERIFIED_KEY_INDEX|" > compose.yaml <<'COMPOSE'
# Fresh Key only. Do not use with an existing adopted state directory.
name: local-aikey-first-run
services:
  emulator:
    image: "VERIFIED_KEY_INDEX"
    user: "${AIKEY_UID:-10001}:${AIKEY_GID:-10001}"
    init: true
    network_mode: host
    read_only: true
    cap_drop: [ALL]
    security_opt: ["no-new-privileges:true"]
    tmpfs:
      - /tmp:rw,nosuid,noexec,size=256m
    volumes:
      - type: bind
        source: ./first-run-state
        target: /state
        bind:
          create_host_path: false
    command: ["run", "--config", "/state/key/config.json"]
    restart: "no"

  management:
    extends:
      service: emulator
    profiles: ["management"]
    entrypoint: ["local-aikey-control"]
    command: ["run", "--state-dir", "/admin", "--aikey-config", "/state/key/config.json",
              "--aikey-state-dir", "/state/key/state", "--bind", "127.0.0.1", "--port", "8765"]
    volumes:
      - type: bind
        source: ./first-run-admin
        target: /admin
        bind:
          create_host_path: false
COMPOSE
  dc() { docker compose -p key-release-install -f compose.yaml "$@"; }
  dc --profile management config --quiet
  dc run --rm --no-deps emulator setup --directory /state/key \
    --controller "$CONTROLLER" --device-ip "$DEVICE_IP" --protect-version "$PROTECT_VERSION" \
    --provider ollama --model "$VISION_MODEL"
  dc run --rm --no-deps management init --state-dir /admin --generate
)
```

Use a clean shell without Compose or AIKEY environment overrides, and reserve
the project name `key-release-install` for this installation. The setup example
prepares the default control profile with discovery off. For other control
profiles, provider choices or enrollment options consult [first-run settings](first-run.md)
**before** preparation. The generated bootstrap password is only in
`first-run-admin/admin-bootstrap-password` (mode 0600); retrieve it privately,
save it in your password manager and remove the bootstrap file after sign-in.
Do not delete the signing key or password record.

To inspect the prepared Key, start **only management**:

```sh
cd ./key-release-install &&
  docker compose -p key-release-install -f compose.yaml up -d --no-deps management
```

Open `http://127.0.0.1:8765/` on the Docker host; for remote access use an
authenticated SSH local forward, not a public port. Stop just this service with
`docker compose -p key-release-install -f compose.yaml stop management`.
Preparation and a successful login do not import controller trust, start a
Key, adopt it, contact a model or verify a native result. Follow the
[separate deployment steps](nas-first-run.md#trust-start-and-obtain-the-native-result)
using this project name and Compose file, not the source-build file.
