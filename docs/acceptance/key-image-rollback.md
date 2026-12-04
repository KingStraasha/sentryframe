# Qualify AI Key image rollback on current synthetic state

Run on a disposable Linux Docker host as an ordinary user able to access
the local Unix Docker socket. Use two trusted, independently verified and
already loaded AI Key release images for the host's native architecture.
Supply the exact canonical repository@sha256 entries from their RepoDigests,
not local image IDs, tags, AI Port images, or different builds of one version.

    python3 tools/key_rollback/qualify.py "$OLD_KEY_DIGEST_REF" "$NEW_KEY_DIGEST_REF"

The harness does not pull, build, publish, or accept a state path. Guests have
a read-only root, no capabilities, no published ports and only loopback.
During version preflight it reads installed local-aikey distribution metadata
(not the health endpoint's version string); B must sort strictly after A,
excluding local build suffixes. The version comparator is supplied by pip
inside the current images. A missing prerequisite fails the trial.

A initializes an empty private temporary directory and configures a loopback
provider. The fixture uses its own generated certificate as its only controller
trust. A starts the service and verifies its TLS health and loaded configuration
revision. B starts with that same directory, changes the model using the
supported offline provider CLI, then restarts and checks health again. Finally
A starts against the live B state: no backup is restored, and A cannot pass
by merely reverting to the old model. All service processes stop cleanly.
Identity, TLS key and certificate, trust, and both password files are compared
across phases. The receipt contains image references and product versions,
not credentials or state digests. Preserve stdout only on exit zero.

This is unadopted AI Key fixture coverage, not NAS/Apple production recovery,
AI Port, real controller adoption, index/database migration, job preservation,
external inference, or proof of compatibility for another image pair.
If the two distinct product versions are unavailable, record **not run**.

## Apple silicon

On a disposable Apple silicon Mac with Apple container running, use:

    python3 tools/key_rollback/apple.py "$OLD_KEY_DIGEST_REF" "$NEW_KEY_DIGEST_REF"

Use fully qualified repository names with the **top-level** Apple image
descriptor digest (not an ARM variant digest or tag). Preload both trusted
images and keep the local cache unchanged during the run; disable host
registry access for a strictly offline trial. Apple CLI 1.6.1 has no
`--pull=never`. The adapter only selects existing cache records; if Apple
has stored a record by tag, its name is a local creation handle, not the
identity check. The stopped guest's captured descriptor must match the pin
before any guest code runs. The adapter checks mounts, UID/GID, networking,
published ports/sockets, and dropped capabilities before starting each guest.
It deletes its own guest and checks for absence after each invocation,
including failures. The same guest probes, version gate, temporary state
and final comparison are used as on Docker. There is no backup restore.
