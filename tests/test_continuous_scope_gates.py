"""Continuous-caption admission pins (#12): per-camera allowlist and the reported controller version."""

from copy import deepcopy

import pytest

from aikey import camera_registry
from aikey.camera_registry import CameraRegistry
from aikey.config import ConfigError, defaults, validate_config
from aikey.device import DeviceService
from aikey.protocol import (
    CONTINUOUS_CAPTION_VERSIONS,
    CONTROLLER_VERSION_EVIDENCE,
    UNVERIFIED_OVERRIDE_VERSIONS,
    decode_message,
)
from test_basic_descriptions import command, device_config, wire
from test_continuous_admission import MutableRegistry, policy

LISTED, SIBLING, OTHER = "a" * 24, "b" * 24, "c" * 24


def _row(camera_id, model, state="CONNECTED"):
    return {"id": camera_id, "model": model, "state": state,
            "processing_class": "smart_event_candidate" if state == "CONNECTED" else "offline"}


async def _registry(monkeypatch, tmp_path, rows, **changes):
    async def fetch(*args, **kwargs):
        return {"cameras": deepcopy(rows)}
    monkeypatch.setattr(camera_registry, "fetch_inventory", fetch)
    registry = CameraRegistry("127.0.0.1", dict(policy(tmp_path), **changes), clock=lambda: 1000.0)
    await registry.refresh_once()
    return registry


async def test_a_listed_camera_is_admitted_and_a_same_model_sibling_is_not(monkeypatch, tmp_path):
    rows = [_row(LISTED, "Fixture G4"), _row(SIBLING, "Fixture G4"), _row(OTHER, "Fixture G5")]
    pinned = await _registry(monkeypatch, tmp_path, rows, camera_ids=[LISTED, OTHER])
    assert pinned.allowed_ids == {LISTED, OTHER}
    assert pinned.eligibility(SIBLING)["caption"]["reason"] == "camera_not_listed"
    assert pinned.status()["caption_ineligible"] == {"camera_not_listed": 1}
    # Without the pin, the model policy alone admits the sibling: the gap being closed.
    assert SIBLING in (await _registry(monkeypatch, tmp_path, rows)).allowed_ids


async def test_a_reconnecting_same_model_camera_does_not_widen_the_scope(monkeypatch, tmp_path):
    rows = [_row(LISTED, "Fixture G4"), _row(SIBLING, "Fixture G4", state="DISCONNECTED")]
    registry = await _registry(monkeypatch, tmp_path, rows, camera_ids=[LISTED])
    assert registry.allowed_ids == {LISTED}
    rows[1] = _row(SIBLING, "Fixture G4")                             # the offline sibling returns
    await registry.refresh_once()
    assert registry.allowed_ids == {LISTED}


async def test_a_listed_camera_still_needs_its_model_and_a_connection(monkeypatch, tmp_path):
    rows = [_row(LISTED, "Fixture G6"), _row(OTHER, "Fixture G5", state="DISCONNECTED")]
    registry = await _registry(monkeypatch, tmp_path, rows, camera_ids=[LISTED, OTHER])
    assert registry.allowed_ids == frozenset()
    assert registry.eligibility(LISTED)["caption"]["reason"] == "model_not_allowed"
    assert registry.eligibility(OTHER)["caption"]["reason"] == "offline"


def _config(tmp_path, **policy_changes):
    config = defaults(tmp_path / "state", "020000000001")
    config["controller"]["protect_version"] = "7.3.68"
    config["worker"].update(callback_mode="enabled", request_mp4_exports=True,
                            continuous=dict(policy(tmp_path), **policy_changes))
    return config


def test_the_config_accepts_a_camera_pin_and_the_true_controller_label(tmp_path):
    assert validate_config(_config(tmp_path, camera_ids=[LISTED, OTHER]))["worker"]["continuous"][
        "camera_ids"] == [LISTED, OTHER]
    assert CONTINUOUS_CAPTION_VERSIONS == {"7.3.60", "7.3.68", "7.3.70", "7.3.74"}


@pytest.mark.parametrize("ids", [[], [LISTED, LISTED], [LISTED, 7], ["two words"], [""],
                                 ["x" * 65], [f"{i:024x}" for i in range(17)], LISTED])
def test_a_malformed_camera_pin_is_refused(tmp_path, ids):
    with pytest.raises(ConfigError, match="camera_ids"):
        validate_config(_config(tmp_path, camera_ids=ids))


def test_a_version_without_caption_evidence_is_refused_at_config(tmp_path):
    config = _config(tmp_path)
    config["controller"]["protect_version"] = "7.3.56"
    with pytest.raises(ConfigError, match="caption evidence"):
        validate_config(config)


async def _device(tmp_path, reported, *, allow_unverified=False, configured="7.4.110"):
    config = device_config()
    config.setdefault("controller", {})["protect_version"] = configured
    del config["worker"]["test_scope"]
    continuous = policy(tmp_path)
    if allow_unverified:
        continuous["allow_unverified_controller_version"] = True
    config["worker"]["continuous"] = continuous
    admitted = []

    async def submit(item):
        admitted.append(item["payload"]["camera"])
        return {"accepted": True}

    device = DeviceService(config, tmp_path, submit, camera_registry=MutableRegistry("camera-fixture"))
    if reported is not None:
        await device.handle_message(wire("setConsoleInfo", {"controller": {"protectVersion": reported}},
                                         "console"))
    reply = decode_message(await device.handle_message(
        wire("recognizeKeyFrames", command("one")["payload"], "request-one")))
    return reply.header["errorCode"], admitted, device


@pytest.mark.parametrize("reported", sorted(CONTINUOUS_CAPTION_VERSIONS))
async def test_a_controller_reporting_an_evidenced_version_is_admitted(tmp_path, reported):
    code, admitted, _ = await _device(tmp_path, reported)
    assert code == 0 and admitted == ["camera-fixture"]


@pytest.mark.parametrize("reported", [None, "7.3.56", "7.3.73", "7.3.75", "7.4.1", "not-a-version"])
async def test_an_unreported_or_unevidenced_controller_version_blocks_admission(tmp_path, reported):
    code, admitted, device = await _device(tmp_path, reported)
    assert code == 95 and admitted == []                             # no worker, no budget, no media
    phases = device.status["recognize_key_frames"]["phase_counts"]
    assert phases["controller_version_unverified"] == 1


async def test_a_partially_observed_controller_keeps_baseline_control_not_caption_admission(tmp_path):
    code, admitted, device = await _device(tmp_path, "7.3.56")
    assert code == 95 and admitted == []
    reply = decode_message(await device.handle_message(wire("getInfo", {}, "baseline")))
    assert reply.header["errorCode"] == 0
    assert reply.body["mac"] == device.mac
    assert device.status["compatibility"]["controller_version_evidence"] == "live_partial"


@pytest.mark.parametrize("version", ["7.3.60", "7.3.68", "7.3.70", "7.3.74"])
def test_each_caption_evidenced_version_accepts_explicit_continuous_config(tmp_path, version):
    config = _config(tmp_path)
    config["controller"]["protect_version"] = version
    assert validate_config(config)["controller"]["protect_version"] == version


async def test_a_reported_upgrade_revokes_caption_admission_despite_the_old_config_pin(tmp_path):
    code, admitted, device = await _device(tmp_path, "7.3.74")
    assert code == 0 and admitted == ["camera-fixture"]
    identity = device.mac
    for version, expected in (("7.3.75", 95), ("7.3.74", 0)):
        reply = decode_message(await device.handle_message(wire(
            "setConsoleInfo", {"controller": {"protectVersion": version}}, f"console-{version}")))
        assert reply.header["errorCode"] == 0
        response = decode_message(await device.handle_message(wire(
            "recognizeKeyFrames", command(version)["payload"], version)))
        assert response.header["errorCode"] == expected
        assert device.mac == identity
    assert admitted == ["camera-fixture", "camera-fixture"]


def test_unverified_override_config_gate_and_boolean_validation(tmp_path):
    assert CONTINUOUS_CAPTION_VERSIONS == {"7.3.60", "7.3.68", "7.3.70", "7.3.74"}
    assert UNVERIFIED_OVERRIDE_VERSIONS == frozenset({"7.4.110", "7.4.114", "7.4.119"})

    defaulted = validate_config(_config(tmp_path))
    assert defaulted["worker"]["continuous"]["allow_unverified_controller_version"] is False

    allowed = _config(tmp_path, allow_unverified_controller_version=True)
    allowed["controller"]["protect_version"] = "7.4.110"
    validated = validate_config(allowed)
    assert validated["controller"]["protect_version"] == "7.4.110"
    assert validated["worker"]["continuous"]["allow_unverified_controller_version"] is True

    no_flag = _config(tmp_path)
    no_flag["controller"]["protect_version"] = "7.4.110"
    with pytest.raises(ConfigError, match="caption evidence"):
        validate_config(no_flag)

    unlisted = _config(tmp_path, allow_unverified_controller_version=True)
    unlisted["controller"]["protect_version"] = "7.4.111"
    with pytest.raises(ConfigError, match="caption evidence"):
        validate_config(unlisted)

    for bad in ("yes", 1, None):
        with pytest.raises(ConfigError, match="allow_unverified_controller_version"):
            validate_config(_config(tmp_path, allow_unverified_controller_version=bad))


def test_protect_7_4_114_is_an_explicit_unverified_override(tmp_path):
    assert "7.4.114" in UNVERIFIED_OVERRIDE_VERSIONS

    allowed = _config(tmp_path, allow_unverified_controller_version=True)
    allowed["controller"]["protect_version"] = "7.4.114"
    assert validate_config(allowed)["controller"]["protect_version"] == "7.4.114"

    refused = _config(tmp_path)
    refused["controller"]["protect_version"] = "7.4.114"
    with pytest.raises(ConfigError, match="caption evidence"):
        validate_config(refused)


def test_protect_7_4_119_is_an_explicit_unverified_override(tmp_path):
    assert "7.4.119" in UNVERIFIED_OVERRIDE_VERSIONS
    assert "7.4.119" not in CONTINUOUS_CAPTION_VERSIONS
    assert "7.4.119" not in CONTROLLER_VERSION_EVIDENCE

    allowed = _config(tmp_path, allow_unverified_controller_version=True)
    allowed["controller"]["protect_version"] = "7.4.119"
    validated = validate_config(allowed)
    assert validated["controller"]["protect_version"] == "7.4.119"
    assert validated["worker"]["continuous"]["allow_unverified_controller_version"] is True

    refused = _config(tmp_path)
    refused["controller"]["protect_version"] = "7.4.119"
    with pytest.raises(ConfigError, match="caption evidence"):
        validate_config(refused)


async def test_protect_7_4_119_device_admission_requires_override_flag(tmp_path):
    code, admitted, device = await _device(tmp_path / "no-flag", "7.4.119", allow_unverified=False, configured="7.4.119")
    assert code == 95 and admitted == []
    assert device.status["recognize_key_frames"]["phase_counts"]["controller_version_unverified"] == 1
    assert device.status["compatibility"]["controller_version_evidence"] == "unknown"
    assert "unverified_controller_version_override" not in device.status["compatibility"]

    code, admitted, device = await _device(tmp_path / "override", "7.4.119", allow_unverified=True, configured="7.4.119")
    assert code == 0 and admitted == ["camera-fixture"]
    assert device.status["compatibility"]["controller_version"] is None
    assert device.status["compatibility"]["controller_version_evidence"] == "unknown_evidence"
    assert device.status["compatibility"]["unverified_controller_version_override"] is True


async def test_unverified_override_device_admission_and_compatibility_status(tmp_path):
    code, admitted, device = await _device(tmp_path, "7.4.110", allow_unverified=True)
    assert code == 0 and admitted == ["camera-fixture"]
    assert device.status["compatibility"]["controller_version"] is None
    assert device.status["compatibility"]["controller_version_evidence"] == "unknown_evidence"
    assert device.status["compatibility"]["unverified_controller_version_override"] is True

    code, admitted, device = await _device(tmp_path / "upgrade", "7.4.110", allow_unverified=True, configured="7.3.68")
    assert code == 95 and admitted == []
    assert "unverified_controller_version_override" not in device.status["compatibility"]

    code, admitted, device = await _device(tmp_path / "no-flag", "7.4.110", allow_unverified=False)
    assert code == 95 and admitted == []
    assert device.status["recognize_key_frames"]["phase_counts"]["controller_version_unverified"] == 1
    assert device.status["compatibility"]["controller_version_evidence"] == "unknown"
    assert "unverified_controller_version_override" not in device.status["compatibility"]

    code, admitted, device = await _device(tmp_path / "other-ver", "7.4.111", allow_unverified=True)
    assert code == 95 and admitted == []


async def test_unverified_controller_blocks_on_demand_and_shared_camera_captions(tmp_path):
    from aikey import clip
    from aikey.device import CommandFailure
    from aikey.worker import JobProcessor
    from test_find_anything import roi

    config = device_config()
    config["runtime"]["mode"] = "lab"
    config.setdefault("controller", {})["protect_version"] = "7.3.68"
    del config["worker"]["test_scope"]
    config["worker"].update(callback_mode="enabled", request_mp4_exports=True,
                            continuous=policy(tmp_path))
    config["search"] = {"enabled": True, "profile": clip.PROFILE}
    config["inference"] = {"model": "synthetic-test-only"}
    config["controller_origins"] = ["https://127.0.0.1"]
    config["find_anything"] = {
        "clip_server": "http://127.0.0.1:9",
        "index_camera_ids": ["camera-fixture"],
        "max_objects": 4,
    }
    config["face_recognition"] = {
        "server": "http://127.0.0.1:9",
        "camera_ids": ["camera-fixture"],
    }
    registry = MutableRegistry("camera-fixture")
    holder = {}
    worker = JobProcessor(
        config, tmp_path, camera_registry=registry,
        continuous_controller_verified=lambda: holder["device"]._continuous_controller_verified(),
    )
    device = DeviceService(config, tmp_path, worker.submit, camera_registry=registry)
    holder["device"] = device

    # RequestAI :7968/on_demand_inference must be refused with CommandFailure(95).
    with pytest.raises(CommandFailure) as exc_info:
        await device._command("RequestAI", {
            "targetUri": ":7968/on_demand_inference",
            "timeoutMs": 5000,
            "resUrl": "/internal/aiprocessors/upload",
            "payload": {
                "cameraId": "camera-fixture",
                "eventId": "event-fixture",
                "timestamp": 1000,
                "videoUrl": "/internal/aiprocessors/video/export?camera=camera-fixture&start=1000&end=2000",
            },
        })
    assert exc_info.value.code == 95

    # With unverified controller, a shared index+face+caption camera routes
    # recognizeKeyFrames(postVLM=True) to local-only normalization (zero captions).
    unverified = command("unverified")
    unverified["payload"]["thumbnailMs"] = [6000]
    unverified["payload"]["thumbnailMeta"] = [roi(7, 6000, [100, 200, 300, 400])]
    normalized = worker._normalize(unverified)
    assert normalized[2] == "indexKeyFrames"
    assert worker.captions["admitted"] == 0
    assert not (tmp_path / "caption-budget.json").exists()
    await worker.stop()


async def test_camera_registry_forwards_unverified_override_to_inventory(monkeypatch, tmp_path):
    seen_flags = []

    async def fetch(*args, **kwargs):
        seen_flags.append(kwargs.get("allow_unverified_version"))
        return {"cameras": [_row(LISTED, "Fixture G4")]}

    monkeypatch.setattr(camera_registry, "fetch_inventory", fetch)
    registry = CameraRegistry(
        "127.0.0.1",
        dict(policy(tmp_path), allow_unverified_controller_version=True),
        clock=lambda: 1000.0,
    )
    await registry.refresh_once()
    assert seen_flags == [True]
    assert registry.allowed_ids == {LISTED}
