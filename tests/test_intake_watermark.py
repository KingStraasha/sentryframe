"""Unit tests for IntakeWatermark durability, gap accounting and safety guards."""

import json
import os
import stat
from types import SimpleNamespace
import time

import pytest

from aikey import intake_watermark
from aikey.intake_watermark import (
    FILENAME,
    SCOPE,
    UNREADABLE_REASON,
    IntakeWatermark,
)


def test_read_conversion_error_does_not_prevent_start(tmp_path, monkeypatch):
    def invalid_number(*_args):
        raise OverflowError("number outside conversion range")

    monkeypatch.setattr(IntakeWatermark, "_read", invalid_number)
    status = IntakeWatermark(tmp_path).begin()
    assert status["observed"] is False
    assert status["reason"] == UNREADABLE_REASON
    assert status["reset"] is True


def test_first_ever_begin_reports_unobserved_and_no_last_gap(tmp_path):
    wm = IntakeWatermark(tmp_path)
    status = wm.begin(now=1000.0)
    assert status["observed"] is False
    assert status["last_gap_seconds"] is None
    assert status["max_gap_seconds"] is None
    assert status["starts"] == 1
    assert status["started_at"] == 1000.0
    assert status["last_task_at"] is None
    assert status["clean_stop"] is False
    assert status["reset"] is False
    assert status["reason"] is None
    assert status["scope"] == SCOPE
    assert wm.status() == status


def test_observe_then_begin_tracks_gap_and_monotonic_max(tmp_path):
    first = IntakeWatermark(tmp_path)
    first.begin(now=100.0)
    first.observe(now=110.0)
    first.finish(now=115.0)

    second = IntakeWatermark(tmp_path)
    s2 = second.begin(now=140.0)
    assert s2["observed"] is True
    assert s2["starts"] == 2
    assert s2["last_task_at"] == 110.0
    assert s2["last_gap_seconds"] == pytest.approx(30.0)
    assert s2["max_gap_seconds"] == pytest.approx(30.0)
    assert s2["clean_stop"] is False
    assert s2["reason"] is None

    second.observe(now=145.0)
    third = IntakeWatermark(tmp_path)
    s3 = third.begin(now=155.0)
    assert s3["observed"] is True
    assert s3["starts"] == 3
    assert s3["last_gap_seconds"] == pytest.approx(10.0)
    assert s3["max_gap_seconds"] == pytest.approx(30.0)


def test_restart_with_no_intervening_task_still_reports_growing_gap(tmp_path):
    first = IntakeWatermark(tmp_path)
    first.begin(now=100.0)
    first.observe(now=120.0)

    second = IntakeWatermark(tmp_path)
    s2 = second.begin(now=150.0)
    assert s2["observed"] is True
    assert s2["last_gap_seconds"] == pytest.approx(30.0)

    third = IntakeWatermark(tmp_path)
    s3 = third.begin(now=200.0)
    assert s3["observed"] is True
    assert s3["last_gap_seconds"] == pytest.approx(80.0)
    assert s3["max_gap_seconds"] == pytest.approx(80.0)


def test_written_record_is_0600_and_leaves_no_temp_files(tmp_path):
    wm = IntakeWatermark(tmp_path)
    wm.begin(now=100.0)
    wm.observe(now=105.0)
    wm.finish(now=106.0)

    entries = [p.name for p in tmp_path.iterdir()]
    assert entries == [FILENAME]
    record_path = tmp_path / FILENAME
    assert stat.S_IMODE(record_path.stat().st_mode) == 0o600
    persisted = json.loads(record_path.read_text())
    assert set(persisted) == {
        "schema",
        "starts",
        "started_at",
        "last_task_at",
        "last_gap_seconds",
        "max_gap_seconds",
        "clean_stop",
        "reset",
    }
    assert persisted["clean_stop"] is True


@pytest.mark.parametrize(
    "fault",
    ["corrupt_json", "symlink", "bad_dir_mode", "oversized", "foreign_owned", "fifo"],
)
def test_unusable_record_or_dir_resets_without_raising(tmp_path, monkeypatch, fault):
    record_path = tmp_path / FILENAME
    if fault == "corrupt_json":
        record_path.write_text("{not valid json")
    elif fault == "symlink":
        target = tmp_path / "outside.json"
        target.write_text('{"schema":1}')
        record_path.symlink_to(target)
    elif fault == "bad_dir_mode":
        tmp_path.chmod(0o755)
    elif fault == "oversized":
        record_path.write_bytes(b"{" + b" " * 5000 + b"}")
    elif fault == "foreign_owned":
        wm_seed = IntakeWatermark(tmp_path)
        wm_seed.begin(now=100.0)
        wm_seed.observe(now=110.0)
        real_fstat = os.fstat

        def fake_fstat(fd):
            info = real_fstat(fd)
            if stat.S_ISREG(info.st_mode):
                return SimpleNamespace(
                    st_mode=info.st_mode,
                    st_size=info.st_size,
                    st_uid=os.geteuid() + 1,
                )
            return info

        monkeypatch.setattr(intake_watermark.os, "fstat", fake_fstat)
    elif fault == "fifo":
        os.mkfifo(record_path, 0o600)

    wm = IntakeWatermark(tmp_path)
    status = wm.begin(now=200.0)
    assert status["observed"] is False
    assert status["reason"] == UNREADABLE_REASON
    assert status["reset"] is True
    assert status["last_gap_seconds"] is None

    if fault != "bad_dir_mode":
        monkeypatch.undo()
        assert not record_path.is_symlink()
        assert stat.S_ISREG(record_path.lstat().st_mode)
        assert stat.S_IMODE(record_path.lstat().st_mode) == 0o600


@pytest.mark.parametrize(
    "bad_ts",
    ["NaN", "Infinity", "-Infinity", -1.0, time.time() + 86400, "123", True],
)
def test_non_finite_negative_or_future_last_task_at_is_unreadable(tmp_path, bad_ts):
    record_path = tmp_path / FILENAME
    if isinstance(bad_ts, str) and bad_ts in {"NaN", "Infinity", "-Infinity"}:
        raw = (
            '{"schema":1,"starts":1,"started_at":100.0,"last_task_at":'
            + bad_ts
            + ',"last_gap_seconds":null,"max_gap_seconds":null,"clean_stop":false,"reset":false}'
        )
    else:
        raw = json.dumps({
            "schema": 1,
            "starts": 1,
            "started_at": 100.0,
            "last_task_at": bad_ts,
            "last_gap_seconds": None,
            "max_gap_seconds": None,
            "clean_stop": False,
            "reset": False,
        })
    record_path.write_text(raw)

    status = IntakeWatermark(tmp_path).begin()
    assert status["observed"] is False
    assert status["reason"] == UNREADABLE_REASON
    assert status["reset"] is True
    assert status["last_gap_seconds"] is None
