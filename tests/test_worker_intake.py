"""Integration tests for JobProcessor restart intake watermark reporting."""

import asyncio
import json
import logging

import pytest

from aikey.intake_watermark import FILENAME, SCOPE, UNREADABLE_REASON
from aikey.worker import JobProcessor, WorkerError
from test_worker import command, configuration

pytest_plugins = ["test_worker"]


@pytest.mark.asyncio
async def test_first_ever_start_reports_unobserved_and_emits_no_gap_log(services, tmp_path, caplog):
    config = configuration(services)
    processor = JobProcessor(config, tmp_path)
    try:
        with caplog.at_level(logging.INFO, logger="aikey"):
            await processor.start()
        intake = processor.status()["intake"]
        assert intake["observed"] is False
        assert intake["last_gap_seconds"] is None
        assert intake["starts"] == 1
        assert intake["scope"] == SCOPE
        assert intake["reason"] is None
        assert not any("worker intake resumed" in rec.getMessage() for rec in caplog.records)
    finally:
        await processor.stop()


@pytest.mark.asyncio
async def test_accepted_task_then_restart_reports_gap_and_logs_once(services, tmp_path, caplog):
    config = configuration(services)
    first = JobProcessor(config, tmp_path)
    try:
        accepted = await first.submit(command("task-1"))
        assert accepted["accepted"] is True
        assert accepted["duplicate"] is False
        await first.wait_for_idle()
    finally:
        await first.stop()

    persisted_after_stop = json.loads((tmp_path / FILENAME).read_text())
    assert persisted_after_stop["clean_stop"] is True
    assert persisted_after_stop["last_task_at"] is not None

    await asyncio.sleep(0.02)

    restarted = JobProcessor(config, tmp_path)
    try:
        with caplog.at_level(logging.INFO, logger="aikey"):
            await restarted.start()
        intake = restarted.status()["intake"]
        assert intake["observed"] is True
        assert intake["last_gap_seconds"] > 0
        assert intake["max_gap_seconds"] >= intake["last_gap_seconds"]
        assert intake["starts"] == 2
        assert intake["clean_stop"] is False
        assert intake["reason"] is None
        resumed_lines = [
            rec.getMessage()
            for rec in caplog.records
            if "worker intake resumed" in rec.getMessage()
        ]
        assert len(resumed_lines) == 1
        assert "since last accepted task" in resumed_lines[0]
    finally:
        await restarted.stop()


@pytest.mark.asyncio
async def test_duplicate_and_refused_submissions_do_not_advance_last_task_at(services, tmp_path):
    config = configuration(services)
    processor = JobProcessor(config, tmp_path)
    try:
        first_submit = await processor.submit(command("task-dup"))
        assert first_submit["duplicate"] is False
        await processor.wait_for_idle()

        watermark_path = tmp_path / FILENAME
        persisted_first = json.loads(watermark_path.read_text())
        first_last_task = persisted_first["last_task_at"]
        assert first_last_task is not None

        await asyncio.sleep(0.02)
        duplicate_submit = await processor.submit(command("task-dup"))
        assert duplicate_submit["duplicate"] is True

        persisted_after_dup = json.loads(watermark_path.read_text())
        assert persisted_after_dup["last_task_at"] == first_last_task

        with pytest.raises(WorkerError):
            await processor.submit({"command": "invalid"})
        persisted_after_refusal = json.loads(watermark_path.read_text())
        assert persisted_after_refusal["last_task_at"] == first_last_task
    finally:
        await processor.stop()


@pytest.mark.asyncio
async def test_stop_sets_clean_stop_and_subsequent_begin_still_reports_gap(services, tmp_path):
    config = configuration(services)
    first = JobProcessor(config, tmp_path)
    try:
        await first.submit(command("task-stop"))
        await first.wait_for_idle()
    finally:
        await first.stop()

    persisted = json.loads((tmp_path / FILENAME).read_text())
    assert persisted["clean_stop"] is True

    await asyncio.sleep(0.02)
    second = JobProcessor(config, tmp_path)
    try:
        await second.start()
        intake = second.status()["intake"]
        assert intake["observed"] is True
        assert intake["last_gap_seconds"] > 0
        assert intake["clean_stop"] is False
    finally:
        await second.stop()

    persisted_second = json.loads((tmp_path / FILENAME).read_text())
    assert persisted_second["clean_stop"] is True


@pytest.mark.asyncio
async def test_corrupt_watermark_does_not_break_start_or_emit_gap_log(services, tmp_path, caplog):
    (tmp_path / FILENAME).write_text("{corrupt")
    config = configuration(services)
    processor = JobProcessor(config, tmp_path)
    try:
        with caplog.at_level(logging.INFO, logger="aikey"):
            await processor.start()
        intake = processor.status()["intake"]
        assert intake["observed"] is False
        assert intake["reason"] == UNREADABLE_REASON
        assert intake["reset"] is True
        assert not any("worker intake resumed" in rec.getMessage() for rec in caplog.records)
    finally:
        await processor.stop()


@pytest.mark.asyncio
async def test_watermark_finish_failure_never_breaks_clean_stop(services, tmp_path, monkeypatch):
    config = configuration(services)
    processor = JobProcessor(config, tmp_path)
    await processor.start()

    def broken_finish():
        raise OSError("disk full")

    monkeypatch.setattr(processor.intake, "finish", broken_finish)
    await processor.stop()
