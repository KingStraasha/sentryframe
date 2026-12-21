"""Read-only backup and restore preflight for AI Key and AI Port state (#13).

``inventory`` lists, per profile, what a safe backup must hold: the config,
the adopted identity and TLS key, controller trust, the secret files the
config references, and the config journals. ``validate`` checks a candidate
backup (``manifest.json`` plus one directory per profile) against live state
for identity, a stale revision, missing secrets, a partial archive and
cross-slot contamination.

Both report counts and fixed reason codes only: never paths, file names of
secrets, keys, MACs or values. Neither exports, restores or writes anything.
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import stat

from . import state_layout

MANIFEST_SCHEMA = "aikey-state-backup/1"
_MAX = 1024 * 1024
_MAC = re.compile(r"[^0-9A-F]")


def _mac(value) -> str | None:
    if not isinstance(value, str):
        return None
    normalized = _MAC.sub("", value.upper())
    return normalized if len(normalized) == 12 else None


def _valid_member_parts(name) -> tuple[str, ...] | None:
    if (not isinstance(name, str) or not name or "\x00" in name or "\\" in name
            or name.startswith("/") or name.endswith("/")):
        return None
    parts = name.split("/")
    if any(not part or part in {".", ".."} for part in parts):
        return None
    return tuple(parts)


def _read_bounded_fd(fd: int, limit: int = _MAX) -> bytes:
    with os.fdopen(fd, "rb") as source:
        info = os.fstat(source.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size > limit:
            raise ValueError("not a small regular file")
        chunks = []
        total = 0
        while True:
            chunk = source.read(min(65536, limit - total + 1))
            if not chunk:
                break
            total += len(chunk)
            if total > limit:
                raise ValueError("file exceeds size limit")
            chunks.append(chunk)
        return b"".join(chunks)


def _sha256_fd(fd: int, limit: int = _MAX) -> str:
    digest = hashlib.sha256()
    with os.fdopen(fd, "rb") as source:
        info = os.fstat(source.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size > limit:
            raise ValueError("not a small regular file")
        total = 0
        while True:
            chunk = source.read(min(65536, limit - total + 1))
            if not chunk:
                break
            total += len(chunk)
            if total > limit:
                raise ValueError("file exceeds size limit")
            digest.update(chunk)
    return digest.hexdigest()


def _open_member_fd(root_fd: int, parts: tuple[str, ...]) -> int:
    current = root_fd
    opened = False
    try:
        for directory in parts[:-1]:
            next_fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=current)
            if opened:
                os.close(current)
            current = next_fd
            opened = True
        leaf_fd = os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=current)
        if opened:
            os.close(current)
        return leaf_fd
    except Exception:
        if opened:
            os.close(current)
        raise


def _sha256(path: Path) -> str:
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    return _sha256_fd(fd, _MAX)


def _json(path: Path):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    return json.loads(_read_bounded_fd(fd, _MAX))


def _host(reference, directory: Path, runtime: str | None) -> Path | None:
    """Map a config file reference (possibly a container path) to the host file."""
    if not isinstance(reference, str) or not reference:
        return None
    directory = Path(directory)
    path = Path(reference)
    if runtime and path.is_absolute():
        runtime_path = state_layout.PurePosixPath(runtime)
        candidate = state_layout.PurePosixPath(reference)
        prefix = state_layout.state_prefix_for(directory, runtime)
        state_dir = directory / prefix if prefix else directory
        if candidate == runtime_path or runtime_path in candidate.parents:
            return state_dir.joinpath(*candidate.relative_to(runtime_path).parts)
        if prefix and runtime_path.name == prefix:
            profile_root = runtime_path.parent
            if candidate == profile_root or profile_root in candidate.parents:
                return directory.joinpath(*candidate.relative_to(profile_root).parts)
    if runtime and str(path.parent) == runtime.rstrip("/"):
        return directory / path.name
    return path if path.is_absolute() else directory / path


def _external_present(path: Path | None) -> str:
    state = _present(path)
    if state != "present":
        return state
    try:
        info = path.lstat()
    except OSError:
        return "missing"
    if not stat.S_ISREG(info.st_mode):
        return "not_regular"
    if info.st_mode & 0o077:
        return "unsafe_mode"
    if info.st_uid != os.geteuid():
        return "wrong_owner"
    return "present"


def _profile_spec(kind: str, directory: Path) -> dict:
    """Required files, secret references and journals for one profile."""
    directory = Path(directory)
    config = _json(directory / "config.json")
    layout = state_layout.resolve_layout(directory, config, kind=kind)
    from .device_workflow_fence import check as check_device_intent, path as device_journal, read as read_device_journal
    journal = device_journal(layout.config_path)
    check_device_intent(layout.config_path, durable=False)
    external = {}

    def reference_path(reference):
        side, path = layout.resolve_reference(reference)
        if side == "external":
            return None
        return path

    def add_secret(name, reference):
        if reference is None:
            return
        side, path = layout.resolve_reference(reference)
        if side == "external":
            external[name] = path
        elif path is not None:
            secrets[name] = path

    secrets = {}
    if kind == "aikey":
        controller = config.get("controller") or {}
        required = {"config": layout.config_path,
                    "device_identity": layout.state_path("device-state.json"),
                    "tls_certificate": layout.state_path("device.crt"),
                    "tls_key": layout.state_path("device.key"),
                    "controller_trust": reference_path(controller.get("ca_file"))}
        if controller.get("search_ca_file"):
            required["search_trust"] = reference_path(controller["search_ca_file"])
        if (config.get("search") or {}).get("enabled"):
            required["search_profile"] = layout.state_path("search-profile.json")
        add_secret("inference_key", (config.get("inference") or {}).get("api_key_file"))
        add_secret("embedding_token", (config.get("embeddings") or {}).get("bearer_token_file"))
        add_secret("speech_key", (config.get("speech_to_text") or {}).get("api_key_file"))
        database_password = (config.get("database") or {}).get("password_file")
        if database_password:
            add_secret("database_password", database_password)
        else:
            for candidate in (layout.profile_dir / "database-password",
                              layout.state_path("database-password")):
                if candidate.exists():
                    secrets["database_password"] = candidate
                    break
        journals = {"config_history": layout.profile_dir / ".aikey-config-history",
                    "worker_jobs": layout.state_path("worker-jobs"),
                    "worker_archive": layout.state_path("worker-archive"),
                    "one_use_permits": layout.state_path("worker-test-scopes"),
                    "caption_budget": layout.state_path("caption-budget.json")}
        sensitive = {"face_store": layout.state_path("faces/identities.json")}
        identity = _mac(_json(layout.state_path("device-state.json")).get("mac")
                        if layout.state_path("device-state.json").is_file() else None)
    else:
        provider = (config.get("live_pool_detector") or {}).get("provider_config") or {}
        adoption = next((directory / name for name in ("aiport-adoption.json", "identity.json")
                         if (directory / name).exists()), directory / "aiport-adoption.json")
        required = {"config": layout.config_path, "adoption_state": adoption,
                    "tls_certificate": layout.state_path("device.crt"),
                    "tls_key": layout.state_path("device.key"),
                    "controller_trust": layout.state_path("controller-ca.pem")}
        if provider.get("api_key_file"):
            add_secret("provider_key", provider.get("api_key_file"))
        journals = {"config_history": layout.profile_dir / ".aiport-config-history"}
        sensitive = {}
        identity = _mac(config.get("mac"))

    def archive_name(path: Path) -> str:
        try:
            return path.relative_to(layout.profile_dir).as_posix()
        except ValueError:
            return path.as_posix()

    from .controller_trust import DIRECTORY, selected, _root as trust_root, _read as trust_read
    retained = {}
    from .host_activation import read as host_activation, path as activation_path
    reservation = host_activation(layout.config_path)
    if reservation is not None:
        if reservation['phase'] == 'prepared':
            raise ValueError('pending host activation blocks coherent backup')
        reserved = activation_path(layout.config_path)
        retained[archive_name(reserved)] = _sha256(reserved)
    if kind == 'aiport' and config.get('face_model_space_ref'):
        from .port_feature_models import load_face_space
        load_face_space(directory, config['face_model_space_ref'], _mac(config.get('mac')), config.get('live_face'))
        required['port_face_model_space'] = directory / config['face_model_space_ref']
    from .port_feature_models import valid_space_ref
    for path in directory.glob('port-face-space.*'):
        if not valid_space_ref(path.name):
            raise ValueError('invalid retained face model-space resource')
        from .device_workflow import _private
        retained[archive_name(path)] = hashlib.sha256(_private(path, 8192)).hexdigest()
    if kind == 'aiport' and config.get('onvif_catalog_ref'):
        from .onvif_catalog import load as load_onvif
        catalog = load_onvif(directory, config['onvif_catalog_ref'], _mac(config.get('mac')))
        required['onvif_metadata_catalog'] = directory / config['onvif_catalog_ref']
        for index, row in enumerate(catalog['entries']):
            for role in ('username', 'password'):
                secrets['onvif_' + role + '_' + str(index)] = directory / row[role + '_ref']
    from .onvif_catalog import valid_reference as onvif_reference, _SECRET as onvif_secret
    from .device_workflow import _private
    for path in directory.glob('onvif-*'):
        if not (onvif_reference(path.name) or onvif_secret.fullmatch(path.name)):
            raise ValueError('invalid retained ONVIF resource')
        raw = _private(path, 8192)
        retained[archive_name(path)] = hashlib.sha256(raw).hexdigest()
    for channel in (('control', 'search') if kind == 'aikey' else ('control',)):
        trust = selected(config, kind=kind, state_dir=layout.state_dir, channel=channel)
        if trust is not None:
            required[channel + '_trust_object'] = layout.state_path(DIRECTORY) / trust.reference
    trust_history = layout.state_path(DIRECTORY)
    if trust_history.exists() or trust_history.is_symlink():
        journals['controller_trust_history'] = trust_history
        descriptor = trust_root(trust_history)
        try:
            names = os.listdir(descriptor)
            if len(names) > 4096:
                raise ValueError('retained trust inspection limit')
            for name in names:
                # Historical certificates may be expired. Preserve their exact
                # private digest-bound objects without authorizing their use.
                retained[layout.state_archive_name(f"{DIRECTORY}/{name}")] = hashlib.sha256(
                    trust_read(descriptor, name)).hexdigest()
        finally:
            os.close(descriptor)
    if journal.exists():
        required['device_workflow_journal'] = journal
        record = read_device_journal(layout.config_path, durable=False)
        if record['state'] == 'saved':
            history = layout.profile_dir / ('.aikey-config-history' if kind == 'aikey' else '.aiport-config-history')
            archived = history / (record['before'] + '.json')
            if hashlib.sha256(_private(archived, _MAX)).hexdigest() != record['before']:
                raise ValueError('device rollback archive mismatch')
            required['device_rollback_revision'] = archived
        retained[archive_name(journal)] = _sha256(journal)
    from .model_work_fence import FILENAME
    fence = layout.state_path(FILENAME)
    enrolled = fence.exists() or fence.is_symlink()
    if enrolled:
        required["model_work_fence"] = fence
    return {"config": config, "required": required, "secrets": secrets, "external_secrets": external,
            "journals": journals, "sensitive": sensitive, "identity": identity,
            "model_work_fence": enrolled, "retained_device_state": retained}


def _present(path: Path | None) -> str:
    if path is None:
        return "unset"
    try:
        info = path.lstat()
    except OSError:
        return "missing"
    if stat.S_ISLNK(info.st_mode):
        return "symlink"
    if path.name == "model-work.lock" and not stat.S_ISREG(info.st_mode):
        return "not_regular"
    if stat.S_ISREG(info.st_mode) and info.st_mode & 0o077 and path.name in {"device.key", "model-work.lock"}:
        return "unsafe_mode"
    return "present"


def inventory(profiles: dict[str, tuple[str, Path]]) -> dict:
    """``profiles`` maps a label to (kind, host directory); kind is aikey or aiport."""
    report, identities = {}, {}
    for label, (kind, directory) in profiles.items():
        try:
            spec = _profile_spec(kind, Path(directory))
        except (OSError, ValueError, TypeError, AttributeError):
            report[label] = {"kind": kind, "readable": False, "problems": ["config_unreadable"]}
            continue
        problems = []
        states = {name: _present(path) for name, path in spec["required"].items()}
        problems += [f"{state}:{name}" for name, state in states.items() if state != "present"]
        secret_states = {name: _present(path) for name, path in spec["secrets"].items()}
        problems += [f"secret_{state}:{name}" for name, state in secret_states.items() if state != "present"]
        external_states = {name: _external_present(path)
                           for name, path in spec["external_secrets"].items()}
        problems += [f"external_secret_{state}:{name}"
                     for name, state in external_states.items() if state != "present"]
        if spec["identity"] is None:
            problems.append("identity_unreadable")
        else:
            identities.setdefault(spec["identity"], []).append(label)
        report[label] = {
            "kind": kind, "readable": True,
            "required": len(states), "required_present": sum(s == "present" for s in states.values()),
            "secret_references": len(secret_states),
            "secrets_present": sum(s == "present" for s in secret_states.values()),
            "journals_present": sum(p.exists() for p in spec["journals"].values()),
            "sensitive_present": sum(p.exists() for p in spec["sensitive"].values()),
            "problems": problems}
        if external_states:
            report[label]["external_secret_references"] = len(external_states)
            report[label]["external_secrets_present"] = sum(
                s == "present" for s in external_states.values())
    for labels in identities.values():
        if len(labels) > 1:
            for label in labels:
                report[label]["problems"].append("identity_shared_with_another_profile")
    ready = all(item.get("readable") and not item["problems"] for item in report.values())
    return {"schema": "aikey-state-backup-preflight/1", "ready_for_backup": ready, "profiles": report}


def validate(backup: Path, profiles: dict[str, tuple[str, Path]]) -> dict:
    """Check a candidate backup against live state; never restores anything."""
    backup = Path(backup)
    try:
        backup_fd = os.open(backup, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    except OSError:
        return {"restorable": False, "problems": ["manifest_invalid"], "profiles": {}}
    try:
        try:
            manifest_fd = _open_member_fd(backup_fd, ("manifest.json",))
            manifest = json.loads(_read_bounded_fd(manifest_fd, _MAX))
            if not isinstance(manifest, dict) or manifest.get("schema") != MANIFEST_SCHEMA or not isinstance(manifest.get("profiles"), dict):
                raise ValueError
        except (OSError, ValueError, TypeError, AttributeError):
            return {"restorable": False, "problems": ["manifest_invalid"], "profiles": {}}
        live = {}
        for label, (kind, directory) in profiles.items():
            try:
                live[label] = _profile_spec(kind, Path(directory))
            except (OSError, ValueError, TypeError, AttributeError):
                live[label] = None
        results, problems = {}, []
        backup_identities: dict[str, list[str]] = {}
        external_required: set[str] = set()
        for label, entry in manifest["profiles"].items():
            codes = []
            files = entry.get("files") if isinstance(entry, dict) else None
            root_name = str(label).replace(":", "_")
            root = backup / root_name
            if not isinstance(files, dict) or label not in profiles:
                results[label] = {"problems": ["unknown_profile" if label not in profiles else "entry_invalid"]}
                continue
            kind = profiles[label][0]
            root_parts = _valid_member_parts(root_name)
            root_fd = None
            if root_parts is None or len(root_parts) != 1:
                codes.append("partial_archive")
            else:
                try:
                    root_fd = os.open(root_parts[0], os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,
                                      dir_fd=backup_fd)
                except OSError:
                    codes.append("partial_archive")
            try:
                # Partial archive: every listed file present, regular and matching its digest.
                if root_fd is not None:
                    for name, digest in files.items():
                        parts = _valid_member_parts(name)
                        if parts is None:
                            codes.append("partial_archive")
                            break
                        try:
                            member_fd = _open_member_fd(root_fd, parts)
                            actual = _sha256_fd(member_fd, _MAX)
                        except (OSError, ValueError):
                            codes.append("partial_archive")
                            break
                        if actual != digest:
                            codes.append("digest_mismatch")
                            break
            finally:
                if root_fd is not None:
                    os.close(root_fd)
            try:
                spec = _profile_spec(kind, root)
            except (OSError, ValueError, TypeError, AttributeError):
                results[label] = {"problems": codes + ["backup_config_unreadable"]}
                continue
            def listed(path):
                try:
                    return path.relative_to(root).as_posix() in files
                except ValueError:
                    return False                     # outside the backup: cannot be restored from it
            for name, path in spec["required"].items():
                if path is None or _present(path) != "present" or not listed(path):
                    codes.append(f"missing:{name}")
            if spec["model_work_fence"]:
                # Content/digest equality does not restore shared inode identity or
                # settle old maintenance intent. No generic green restore claim.
                codes.append("model_work_fence_reenrollment_required")
            for name, path in spec["secrets"].items():
                if path is None or _present(path) != "present" or not listed(path):
                    codes.append(f"missing_secret:{name}")
            external_required.update(spec["external_secrets"])
            for name, path in spec["external_secrets"].items():
                external_state = _external_present(path)
                if external_state != "present":
                    codes.append(f"external_secret_{external_state}:{name}")
            identity = spec["identity"]
            if identity is None:
                codes.append("identity_unreadable")
            else:
                backup_identities.setdefault(identity, []).append(label)
                current = live.get(label)
                if current and current["identity"] and current["identity"] != identity:
                    others = [other for other, value in live.items()
                              if value and value["identity"] == identity and other != label]
                    codes.append("cross_slot_contamination" if others else "identity_mismatch")
            current = live.get(label)
            if current is None:
                codes.append('live_profile_unreadable')
            if current:
                # A complete manifest of an incomplete copy is not sufficient.
                # Include all live retained trust versions and its last Undo intent.
                for name, digest in current['retained_device_state'].items():
                    if name not in files or name not in spec['retained_device_state']:
                        codes.append('retained_device_state_missing')
                    elif files[name]!=digest or spec['retained_device_state'][name]!=digest:
                        codes.append('retained_device_state_changed')
                live_digest = _sha256(Path(profiles[label][1]) / "config.json")
                backup_digest = _sha256(root / "config.json")
                if backup_digest != live_digest:
                    history = Path(profiles[label][1]) / (".aikey-config-history" if kind == "aikey"
                                                          else ".aiport-config-history")
                    codes.append("stale_revision" if (history / f"{backup_digest}.json").exists()
                                 else "revision_not_in_history")
            results[label] = {"files": len(files), "problems": sorted(set(codes))}
        for labels in backup_identities.values():
            if len(labels) > 1:
                problems.append("identity_duplicated_across_profiles")
                for label in labels:
                    results[label]["problems"] = sorted(set(results[label]["problems"]) | {"cross_slot_contamination"})
        missing = sorted(set(profiles) - set(manifest["profiles"]))
        if missing:
            problems.append(f"profiles_missing:{len(missing)}")
        restorable = not problems and all(not r["problems"] for r in results.values())
        result = {"restorable": restorable, "problems": problems, "profiles": results}
        if external_required:
            result["external_secrets_required"] = sorted(external_required)
        return result
    finally:
        os.close(backup_fd)
