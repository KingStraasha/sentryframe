"""Phase 3 boundary and resource-limit regression tests (synthetic only)."""

import asyncio
import io
import threading
import wave

from aiohttp import FormData
from aiohttp.test_utils import TestClient, TestServer
import pytest

from aikey.vision_server import build_app as build_vision_app
from aikey.whisper_server import _bind_host_allowed, build_app as build_whisper_app
from aikey.worker import JobProcessor, WorkerError
from test_vision_server import _Fake


def _worker_config(tmp_path, **worker):
    return {"runtime": {"mode": "lab"}, "controller_origins": ["http://127.0.0.1:9"],
            "device": {"mac": "02:00:00:00:00:99"},
            "inference": {"base_url": "http://127.0.0.1:9/v1", "model": "synthetic-vision"},
            "worker": {"max_queue": 8, "timeout_s": 10, "max_concurrency": 2, **worker}}


def _wav():
    out = io.BytesIO()
    with wave.open(out, "wb") as audio:
        audio.setnchannels(1)
        audio.setsampwidth(2)
        audio.setframerate(16000)
        audio.writeframes(b"\x00\x01" * 16000)
    return out.getvalue()


async def test_speech_lane_leaves_worker_capacity_for_local_jobs(tmp_path):
    worker = JobProcessor(_worker_config(tmp_path, max_concurrency=2), tmp_path)
    release, started, order = asyncio.Event(), asyncio.Event(), []

    class FakeJob:
        def __init__(self, operation, job_id):
            self.operation, self.payload, self.job_id = operation, {}, job_id

    async def fake_run(job):
        order.append(("start", job.operation))
        if job.operation == "speechToText":
            started.set()
            await release.wait()
        worker._pending.pop(job.job_id, None)
        if not worker._pending:
            worker._idle_event.set()

    worker._run_job = fake_run
    worker._tasks = [asyncio.create_task(worker._consume()) for _ in range(2)]
    try:
        for index in range(3):
            job = FakeJob("speechToText", f"speech-{index}")
            worker._pending[job.job_id] = job
            worker._idle_event.clear()
            worker._queue.put_nowait((0, index, job))
        await asyncio.wait_for(started.wait(), 1)
        local = FakeJob("recognizeFaces", "local")
        worker._pending[local.job_id] = local
        worker._idle_event.clear()
        worker._queue.put_nowait((0, 10, local))
        for _ in range(100):
            if ("start", "recognizeFaces") in order:
                break
            await asyncio.sleep(0.01)
        assert ("start", "recognizeFaces") in order
        assert order.count(("start", "speechToText")) == 1
    finally:
        release.set()
        await asyncio.wait_for(worker.wait_for_idle(), 2)
        await worker.stop()
    assert order.count(("start", "speechToText")) == 3


def test_max_audio_ms_is_bounded_at_configuration_time(tmp_path):
    with pytest.raises(WorkerError, match="max_audio_ms"):
        JobProcessor(_worker_config(tmp_path, max_audio_ms=300_001), tmp_path)


def test_startup_sweep_removes_orphaned_media_temp_directories(tmp_path):
    worker = JobProcessor(_worker_config(tmp_path, max_concurrency=1), tmp_path)
    old_audio = worker.state_dir / "aikey-audio-deadbeef"
    old_video = worker.state_dir / "aikey-video-deadbeef"
    unrelated = worker.state_dir / "keep-this"
    for path in (old_audio, old_video, unrelated):
        path.mkdir(mode=0o700)
        (path / "file").write_bytes(b"fixture")
    worker._sweep_stale_media_temps()
    assert not old_audio.exists() and not old_video.exists()
    assert unrelated.is_dir()


@pytest.mark.parametrize("segments", [
    [(float("nan"), 1.0, "x")],
    [(0.0, float("inf"), "x")],
    [(0.0, 1.0, "x")] * 201,
    [(0.0, 1.0, "x" * 1001)],
])
async def test_whisper_rejects_runaway_or_nonfinite_output(segments):
    def transcribe(samples, language):
        return segments, "en"

    async with TestClient(TestServer(build_whisper_app(transcribe))) as client:
        form = FormData()
        form.add_field("file", _wav(), filename="audio.wav", content_type="audio/wav")
        response = await client.post("/v1/audio/transcriptions", data=form)
        assert response.status == 500
        assert await response.json() == {"error": "transcription_failed"}


async def test_whisper_bounds_in_flight_requests_with_backpressure(tmp_path):
    gate = threading.Event()

    def transcribe(samples, language):
        gate.wait(2)
        return [], "en"

    async def post(client):
        form = FormData()
        form.add_field("file", _wav(), filename="audio.wav", content_type="audio/wav")
        response = await client.post("/v1/audio/transcriptions", data=form)
        status = response.status
        await response.release()
        return status

    async with TestClient(TestServer(build_whisper_app(transcribe))) as client:
        requests = [asyncio.create_task(post(client)) for _ in range(7)]
        await asyncio.sleep(0.2)
        gate.set()
        statuses = await asyncio.gather(*requests)
    assert statuses.count(200) == 5 and statuses.count(429) == 2


def test_whisper_bind_host_requires_explicit_private_network_opt_in():
    assert _bind_host_allowed("127.0.0.1", False)
    assert _bind_host_allowed("localhost", False)
    assert not _bind_host_allowed("192.168.60.5", False)
    assert _bind_host_allowed("192.168.60.5", True)
    assert not _bind_host_allowed("0.0.0.0", True)


async def test_vision_rejects_oversize_json_before_decoding():
    async with TestClient(TestServer(build_vision_app(_Fake()))) as client:
        body = b'{"input":["' + b"x" * 600_000 + b'"]}'
        response = await client.post("/v1/embeddings", data=body,
                                     headers={"Content-Type": "application/json"})
        assert response.status == 400
        assert await response.json() == {"error": "invalid_request"}


@pytest.mark.parametrize("bad_job_id", ["../escape", "nested/job", "..", ""])
def test_retroactive_intake_write_refuses_unsafe_job_id(tmp_path, bad_job_id):
    from aikey.retroactive_intake import write as write_intake

    intake_dir = tmp_path / "intake"
    row = {
        "schema": 1,
        "receivedAt": 1700000000,
        "camera": "cam1",
        "event": "evt1",
        "start": 0,
        "end": 1,
        "outcome": "accepted",
        "reason": "ok",
        "jobId": bad_job_id,
        "received": [],
        "selected": [],
        "ties": 0,
    }
    with pytest.raises(ValueError, match="intake_invalid_job_id"):
        write_intake(intake_dir, row)
    assert list(intake_dir.iterdir()) == []
