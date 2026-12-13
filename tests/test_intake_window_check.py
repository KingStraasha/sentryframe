"""Pure unit tests for tools/intake_window_check.py (no network)."""
import hashlib
import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _tool():
    path = ROOT / "tools" / "intake_window_check.py"
    spec = importlib.util.spec_from_file_location("intake_window_check", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _base_argv(tmp_path, **overrides):
    options = {
        "--native-host": "10.99.88.77",
        "--native-username-file": str(tmp_path / "user"),
        "--native-password-file": str(tmp_path / "pass"),
        "--native-trust-file": str(tmp_path / "trust"),
        "--native-cert-file": str(tmp_path / "cert"),
        "--camera": "secret-camera-id-99",
        "--event": "secret-event-id-77",
        "--start": "1000",
        "--end": "2000",
        "--query": "secret-query-phrase-42",
    }
    options.update(overrides)
    argv = []
    for flag, value in options.items():
        if value is not None:
            argv.extend([flag, value])
    return argv


@pytest.mark.parametrize("outcome,expected_verdict,expected_reason,expected_matched,expected_returned,expected_code", [
    (
        {"verdict": "present", "reason": "ok", "matched": 1, "returned": 1},
        "present", "ok", 1, 1, 0,
    ),
    (
        {"verdict": "present", "reason": "ok", "matched": 1, "returned": 3},
        "present", "ok", 1, 3, 0,
    ),
    (
        {"verdict": "absent", "reason": "ok", "matched": 0, "returned": 0},
        "absent", "ok", 0, 0, 3,
    ),
    (
        {"verdict": "unverifiable", "reason": "other_events_only", "matched": 0, "returned": 2},
        "unverifiable", "other_events_only", 0, 2, 4,
    ),
    (
        {"verdict": "unverifiable", "reason": "window_echo_mismatch", "matched": 0, "returned": 0},
        "unverifiable", "window_echo_mismatch", 0, 0, 4,
    ),
    (
        {"verdict": "unverifiable", "reason": "camera_scope_mismatch", "matched": 0, "returned": 1},
        "unverifiable", "camera_scope_mismatch", 0, 1, 4,
    ),
    (
        {"verdict": "unverifiable", "reason": "event_identity_unavailable", "matched": 0, "returned": 1},
        "unverifiable", "event_identity_unavailable", 0, 1, 4,
    ),
    (
        None,
        "unverifiable", "request_failed", None, None, 4,
    ),
    (
        {"verdict": "present", "reason": "unexpected", "matched": 1, "returned": 1},
        "unverifiable", "request_failed", None, None, 4,
    ),
])
def test_verdict_and_exit_code_mapping(
    outcome,
    expected_verdict,
    expected_reason,
    expected_matched,
    expected_returned,
    expected_code,
):
    tool = _tool()
    payload, code = tool.evaluate_presence(
        camera="camera-a",
        event="event-1",
        start_ms=1000,
        end_ms=2000,
        query="a delivery van",
        outcome=outcome,
    )
    assert code == expected_code
    assert payload == {
        "camera_sha256": hashlib.sha256(b"camera-a").hexdigest()[:12],
        "event_sha256": hashlib.sha256(b"event-1").hexdigest()[:12],
        "window": {"start": 1000, "end": 2000},
        "query_sha256": hashlib.sha256(b"a delivery van").hexdigest()[:12],
        "verdict": expected_verdict,
        "reason": expected_reason,
        "matched": expected_matched,
        "returned": expected_returned,
    }


def test_output_redacts_query_camera_event_and_host(tmp_path, capsys):
    tool = _tool()

    async def fake_presence(args):
        assert args.event == "secret-event-id-77"
        return {"verdict": "present", "reason": "ok", "matched": 1, "returned": 2}

    code = tool.main(_base_argv(tmp_path), fetch_presence=fake_presence)
    captured = capsys.readouterr()
    assert code == 0
    assert captured.err == ""
    raw = captured.out.strip()
    assert "\n" not in raw
    for secret in (
        "secret-query-phrase-42",
        "secret-camera-id-99",
        "secret-event-id-77",
        "10.99.88.77",
    ):
        assert secret not in raw
    parsed = json.loads(raw)
    assert parsed == {
        "camera_sha256": hashlib.sha256(b"secret-camera-id-99").hexdigest()[:12],
        "event_sha256": hashlib.sha256(b"secret-event-id-77").hexdigest()[:12],
        "window": {"start": 1000, "end": 2000},
        "query_sha256": hashlib.sha256(b"secret-query-phrase-42").hexdigest()[:12],
        "verdict": "present",
        "reason": "ok",
        "matched": 1,
        "returned": 2,
    }


@pytest.mark.parametrize("overrides", [
    {"--camera": None},
    {"--camera": "../bad"},
    {"--event": None},
    {"--event": "../bad"},
    {"--event": ""},
    {"--query": ""},
    {"--query": "   "},
    {"--query": "bad\x00text"},
    {"--start": "2000", "--end": "1000"},
    {"--start": "-1"},
    {"--start": "not-an-int"},
])
def test_usage_errors_exit_two(tmp_path, capsys, overrides):
    tool = _tool()
    called = False

    async def fail_if_called(_args):
        nonlocal called
        called = True
        return {"verdict": "absent", "reason": "ok", "matched": 0, "returned": 0}

    code = tool.main(_base_argv(tmp_path, **overrides), fetch_presence=fail_if_called)
    captured = capsys.readouterr()
    assert code == 2
    assert not called
    assert captured.out == ""
    assert "secret-query-phrase-42" not in captured.err
    assert "secret-camera-id-99" not in captured.err
    assert "secret-event-id-77" not in captured.err


def test_unexpected_exception_maps_to_exit_four_and_prints_unverifiable(tmp_path, capsys):
    tool = _tool()

    async def boom(_args):
        raise RuntimeError("sensitive internal controller failure")

    code = tool.main(_base_argv(tmp_path), fetch_presence=boom)
    captured = capsys.readouterr()
    assert code == 4
    assert captured.err == ""
    assert "sensitive internal controller failure" not in captured.out
    assert "Traceback" not in captured.out
    for secret in ("secret-query-phrase-42", "secret-camera-id-99", "secret-event-id-77"):
        assert secret not in captured.out
    parsed = json.loads(captured.out)
    assert parsed["verdict"] == "unverifiable"
    assert parsed["reason"] == "request_failed"
    assert parsed["matched"] is None
    assert parsed["returned"] is None
    assert parsed["window"] == {"start": 1000, "end": 2000}


def test_absent_main_returns_exit_three(tmp_path, capsys):
    tool = _tool()

    async def empty(_args):
        return {"verdict": "absent", "reason": "ok", "matched": 0, "returned": 0}

    code = tool.main(_base_argv(tmp_path), fetch_presence=empty)
    captured = capsys.readouterr()
    assert code == 3
    parsed = json.loads(captured.out)
    assert parsed["verdict"] == "absent"
    assert parsed["reason"] == "ok"
    assert parsed["matched"] == 0
    assert parsed["returned"] == 0


def test_unverifiable_main_returns_exit_four(tmp_path, capsys):
    tool = _tool()

    async def other_event(_args):
        return {"verdict": "unverifiable", "reason": "other_events_only", "matched": 0, "returned": 1}

    code = tool.main(_base_argv(tmp_path), fetch_presence=other_event)
    captured = capsys.readouterr()
    assert code == 4
    parsed = json.loads(captured.out)
    assert parsed["verdict"] == "unverifiable"
    assert parsed["reason"] == "other_events_only"
    assert parsed["matched"] == 0
    assert parsed["returned"] == 1
