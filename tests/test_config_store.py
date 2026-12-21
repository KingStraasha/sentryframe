"""Transactional admin configuration tests use only synthetic local state."""

import json

import pytest

from aikey.config import initialize
from aikey.config_store import (
    ConfigurationStore,
    ConfigurationStoreError,
    RevisionConflict,
    UnsafeConfigurationChange,
)
from aikey.embedding_profile import ensure_embedding_profile
from aikey.search import EmbeddingService


def store(tmp_path):
    config_path = tmp_path / "config.json"
    initialize(config_path, tmp_path / "state", controller_host="127.0.0.1")
    raw = json.loads(config_path.read_text())
    raw["inference"].update({
        "provider": "openai", "base_url": "https://api.openai.com/v1",
        "model": "synthetic-vision-model", "allow_remote": True,
        "api_key_file": str(tmp_path / "state/provider-key"),
    })
    raw["embeddings"]["bearer_token_file"] = str(tmp_path / "state/embedding-key")
    config_path.write_text(json.dumps(raw, indent=2) + "\n")
    return ConfigurationStore(config_path), config_path


def test_snapshot_redacts_all_secret_references(tmp_path):
    config_store, config_path = store(tmp_path)
    raw = json.loads(config_path.read_text())
    # Unknown provider arguments are refused now; retain the generic nested
    # secret-redaction canary in inert configuration metadata instead.
    raw["metadata"] = {"authorization_header": "synthetic-secret-value"}
    config_path.write_text(json.dumps(raw))
    snapshot = config_store.snapshot()
    encoded = json.dumps(snapshot.configuration)
    assert len(snapshot.revision) == 64
    assert "provider-key" not in encoded
    assert "embedding-key" not in encoded
    assert "management-password" not in encoded
    assert "database-password" not in encoded
    assert "synthetic-secret-value" not in encoded
    assert snapshot.configuration["inference"]["api_key_file"] == {
        "configured": True, "write_only": True,
    }


def test_preview_has_no_write_and_apply_archives_previous_revision(tmp_path):
    config_store, config_path = store(tmp_path)
    original = config_path.read_bytes()
    before = config_store.snapshot()
    preview = config_store.preview(before.revision, {"device": {"name": "Synthetic processor"}})
    assert config_path.read_bytes() == original
    assert preview.changed_fields == ("device.name",)
    assert preview.restart_required
    assert preview.resulting_revision != before.revision

    after = config_store.apply(before.revision, {"device": {"name": "Synthetic processor"}})
    assert after.revision == preview.resulting_revision
    assert after.configuration["device"]["name"] == "Synthetic processor"
    assert (tmp_path / ".aikey-config-history" / f"{before.revision}.json").read_bytes() == original
    assert config_path.stat().st_mode & 0o777 == 0o600


def test_provider_change_does_not_forward_old_key_to_a_new_endpoint(tmp_path):
    config_store, config_path = store(tmp_path)
    before = config_store.snapshot()
    inference = {"provider": "ollama", "model": "synthetic-local-vision",
                 "base_url": "http://127.0.0.1:11434", "max_output_tokens": 128}
    preview = config_store.preview_inference(before.revision, inference)
    assert preview.restart_required
    after = config_store.apply_inference(before.revision, inference)
    assert after.revision == preview.resulting_revision
    assert "api_key_file" not in json.loads(config_path.read_text())["inference"]


def test_provider_key_reference_is_write_only_and_identity_stays_fixed(tmp_path):
    config_store, config_path = store(tmp_path)
    before = json.loads(config_path.read_text())
    selection = {"provider": "openai", "model": "gpt-6-luna",
                 "base_url": "https://api.openai.com/v1", "allow_remote": True,
                 "api_key_file": str(tmp_path / "state" / "new-provider-key")}
    snapshot = config_store.snapshot()
    after = config_store.apply_inference(snapshot.revision, selection)
    assert after.configuration["inference"]["api_key_file"] == {
        "configured": True, "write_only": True}
    saved = json.loads(config_path.read_text())
    assert saved["device"] == before["device"]
    assert saved["controller"] == before["controller"]


def test_stale_or_invalid_apply_preserves_current_bytes(tmp_path):
    config_store, config_path = store(tmp_path)
    before = config_store.snapshot()
    first = config_store.apply(before.revision, {"device": {"name": "First writer"}})
    current = config_path.read_bytes()
    with pytest.raises(RevisionConflict, match="changed since"):
        config_store.apply(before.revision, {"device": {"name": "Stale writer"}})
    with pytest.raises(UnsafeConfigurationChange, match="vision provider"):
        config_store.apply(first.revision, {"inference": {"provider": "unknown"}})
    assert config_path.read_bytes() == current


@pytest.mark.parametrize("patch", [
    {"device": {"mac": "020000000099"}},
    {"runtime": {"state_dir": "/tmp/other-state"}},
    {"device": {"management_password_file": "/tmp/replacement"}},
    {"inference": {"api_key_file": "/tmp/replacement"}},
    {"inference": {"provider_secret": "must-not-be-stored"}},
    {"worker": {"ffmpeg_path": "/tmp/other-ffmpeg"}},
    {"controller": {"search_ca_file": "/tmp/other-search-ca.pem"}},
    {"embeddings": {"model_path": "/tmp/other-model"}},
    {"worker": {"continuous": {"web_trust_file": "/tmp/other-web-trust"}}},
    {"worker": {"continuous": {"web_cert_file": "/tmp/other-web-cert"}}},
])
def test_identity_and_secret_changes_require_separate_operations(tmp_path, patch):
    config_store, config_path = store(tmp_path)
    snapshot = config_store.snapshot()
    original = config_path.read_bytes()
    with pytest.raises(UnsafeConfigurationChange):
        config_store.preview(snapshot.revision, patch)
    assert config_path.read_bytes() == original


def test_validate_config_checks_worker_ffmpeg_path(tmp_path):
    from aikey.config import ConfigError, defaults, validate_config

    cfg = defaults(tmp_path / "state", "020000000001")
    cfg["worker"]["ffmpeg_path"] = "/usr/bin/ffmpeg"
    assert validate_config(cfg)["worker"]["ffmpeg_path"] == "/usr/bin/ffmpeg"
    for bad in ("ffmpeg", "", "/tmp/" + "a" * 1024, 123, "/usr/bin/ff\nmpeg"):
        invalid = defaults(tmp_path / "state", "020000000001")
        invalid["worker"]["ffmpeg_path"] = bad
        with pytest.raises(ConfigError, match="ffmpeg_path"):
            validate_config(invalid)


def test_existing_search_profile_blocks_embedding_identity_change(tmp_path):
    config_store, config_path = store(tmp_path)
    raw = json.loads(config_path.read_text())
    ensure_embedding_profile(
        tmp_path / "state", EmbeddingService(raw["embeddings"]).identity
    )
    snapshot = config_store.snapshot()
    with pytest.raises(UnsafeConfigurationChange, match="search-index migration"):
        config_store.apply(snapshot.revision, {"embeddings": {"revision": "different"}})


def test_corrupt_search_profile_blocks_unrelated_configuration_change(tmp_path):
    config_store, config_path = store(tmp_path)
    raw = json.loads(config_path.read_text())
    ensure_embedding_profile(
        tmp_path / "state", EmbeddingService(raw["embeddings"]).identity
    )
    profile = tmp_path / "state/search-profile.json"
    corrupted = json.loads(profile.read_text())
    corrupted["fingerprint"] = "0" * 64
    profile.write_text(json.dumps(corrupted))
    snapshot = config_store.snapshot()
    with pytest.raises(UnsafeConfigurationChange, match="profile is invalid"):
        config_store.preview(snapshot.revision, {"device": {"name": "No write"}})


def test_rollback_restores_an_archived_revision_without_losing_newer_version(tmp_path):
    config_store, _ = store(tmp_path)
    original = config_store.snapshot()
    changed = config_store.apply(original.revision, {"device": {"name": "Changed"}})
    restored = config_store.rollback(changed.revision, original.revision)
    assert restored.revision == original.revision
    assert restored.configuration["device"]["name"] == original.configuration["device"]["name"]
    newer = tmp_path / ".aikey-config-history" / f"{changed.revision}.json"
    assert newer.is_file()


def test_config_symlink_and_unknown_rollback_revision_fail_closed(tmp_path):
    config_store, config_path = store(tmp_path)
    target = tmp_path / "actual.json"
    config_path.replace(target)
    config_path.symlink_to(target)
    with pytest.raises(ConfigurationStoreError, match="regular configuration"):
        config_store.snapshot()

    safe_store = ConfigurationStore(target)
    snapshot = safe_store.snapshot()
    with pytest.raises(ConfigurationStoreError, match="regular configuration"):
        safe_store.rollback(snapshot.revision, "0" * 64)


def test_history_directory_symlink_fails_before_configuration_replace(tmp_path):
    config_store, config_path = store(tmp_path)
    outside = tmp_path / "outside"
    outside.mkdir()
    (tmp_path / ".aikey-config-history").symlink_to(outside, target_is_directory=True)
    snapshot = config_store.snapshot()
    original = config_path.read_bytes()
    with pytest.raises(ConfigurationStoreError, match="history directory is unsafe"):
        config_store.apply(snapshot.revision, {"device": {"name": "No write"}})
    assert config_path.read_bytes() == original
    assert list(outside.iterdir()) == []


@pytest.mark.parametrize("faces_cfg", [
    {"match_polcy": {"threshold": 0.5, "margin": 0.05}},
    {"match_policy": "invalid"},
    {"match_policy": {"threshold": 1.5, "margin": 0.05}},
    "not-a-dict",
])
def test_validate_config_wraps_invalid_faces_policy_as_config_error(tmp_path, faces_cfg):
    from aikey.config import ConfigError, validate_config

    _, config_path = store(tmp_path)
    raw = json.loads(config_path.read_text())
    raw["faces"] = faces_cfg
    with pytest.raises(ConfigError, match="face_match_policy_invalid"):
        validate_config(raw, base=tmp_path)


def test_rollback_and_rollback_provider_resolve_relative_paths_against_config_dir(tmp_path):
    config_store, config_path = store(tmp_path)
    raw = json.loads(config_path.read_text())
    raw["runtime"]["state_dir"] = "state"
    raw["controller"]["ca_file"] = "state/controller-ca.pem"
    raw["device"]["management_password_file"] = "state/management-password"
    config_path.write_text(json.dumps(raw, indent=2) + "\n")

    original = config_store.snapshot()
    changed = config_store.apply(original.revision, {"device": {"name": "Renamed"}})
    restored = config_store.rollback(changed.revision, original.revision)
    assert restored.revision == original.revision

    # Also verify symlinked history directory is rejected before reading target.
    history_dir = tmp_path / ".aikey-config-history"
    backup_dir = tmp_path / "history-backup"
    history_dir.replace(backup_dir)
    history_dir.symlink_to(backup_dir, target_is_directory=True)
    with pytest.raises(ConfigurationStoreError, match="history directory is unsafe"):
        config_store.rollback(restored.revision, changed.revision)
    history_dir.unlink()
    backup_dir.replace(history_dir)

    # Simulate provider rollback using relative paths and history archive.
    from aikey.config_store import _revision

    provider_key = tmp_path / "state/provider-key"
    provider_key.parent.mkdir(parents=True, exist_ok=True)
    provider_key.write_text("synthetic-provider-key\n")
    provider_key.chmod(0o600)
    prior_bytes = config_path.read_bytes()
    prior_rev = _revision(prior_bytes)
    new_raw = json.loads(prior_bytes)
    new_raw["device"]["name"] = "ProviderUpdated"
    config_store._archive(prior_bytes)
    config_store._replace(config_store._encode(new_raw))
    updated_rev = _revision(config_path.read_bytes())
    config_store._write_provider_journal(prior_rev, updated_rev)
    rolled_back = config_store.rollback_provider(updated_rev)
    assert rolled_back.revision == prior_rev


def test_rollback_rejects_read_back_revision_mismatch(tmp_path, monkeypatch):
    config_store, config_path = store(tmp_path)
    original = config_store.snapshot()
    changed = config_store.apply(original.revision, {"device": {"name": "Changed"}})
    real_read = config_store._read
    calls = 0

    def flaky_read(path):
        nonlocal calls
        calls += 1
        content, checked = real_read(path)
        if calls == 3:
            # Simulate mismatched persisted bytes on read-back after replace.
            return b'{"tampered": true}', checked
        return content, checked

    monkeypatch.setattr(config_store, "_read", flaky_read)
    with pytest.raises(ConfigurationStoreError, match="could not be verified"):
        config_store.rollback(changed.revision, original.revision)
