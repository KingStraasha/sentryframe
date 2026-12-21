"""Tests for continuous face-camera tasks producing stored captions."""

import asyncio
import base64
from copy import deepcopy
import hashlib
from io import BytesIO
import json
from urllib.parse import parse_qsl, urlencode, urlsplit

from aiohttp import web
from PIL import Image
import pytest
import pytest_asyncio

from aikey.caption_budget import LIMIT
from aikey.faces import FaceStore
from aikey.worker import JobProcessor, WorkerError, _is_caption_job, _select_face_window
from test_continuous_admission import MutableRegistry, policy

CAMERA, EVENT = "face-camera-fixture", "face-caption-event-fixture"
START = 1_700_000_000_000
ALICE = [1.0] + [0.0] * 127

_buf = BytesIO()
Image.new("RGB", (64, 64), (128, 128, 128)).save(_buf, format="JPEG")
FRAME = _buf.getvalue()


class SyntheticController:
    def __init__(self):
        self.video = b"0000ftypmp42" + b"\x00" * 64
        self.export_queries = []
        self.face_requests = []
        self.vision_requests = []
        self.callbacks = []

    async def export(self, request):
        self.export_queries.append(request.query_string)
        return web.Response(body=self.video, content_type="video/mp4",
                            headers={"x-start-timestamp": request.query["start"]})

    async def faces(self, request):
        reader = await request.multipart()
        parts = {}
        while (part := await reader.next()) is not None:
            parts[part.name] = await part.read(decode=False)
        self.face_requests.append({"regions": json.loads(parts["regions"]),
                                   "jpeg": parts["image"][:3] == b"\xff\xd8\xff"})
        return web.json_response({
            "embedding_space": "a" * 64,
            "faces": [{"box": [0.4, 0.3, 0.5, 0.45], "score": 0.97, "embedding": ALICE}],
        })

    async def vision(self, request):
        body = await request.json()
        self.vision_requests.append(body)
        return web.json_response({"model": "synthetic-vision",
                                  "choices": [{"finish_reason": "stop",
                                               "message": {"content": "Synthetic description."}}]})

    async def callback(self, request):
        reader = await request.multipart()
        parts = {}
        while (part := await reader.next()) is not None:
            body = await part.read(decode=False)
            parts[part.name] = (part.headers.get("Content-Type"),
                                json.loads(body) if part.name in {"face", "ram"} else body[:3])
        self.callbacks.append(parts)
        return web.json_response({"ram": None})


@pytest_asyncio.fixture
async def controller():
    service = SyntheticController()
    app = web.Application()
    app.router.add_get("/internal/aiprocessors/video/export", service.export)
    app.router.add_post("/v1/faces", service.faces)
    app.router.add_post("/v1/chat/completions", service.vision)
    app.router.add_post("/internal/aiprocessors/recognize-anything", service.callback)
    runner = web.AppRunner(app, shutdown_timeout=1)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    service.origin = f"http://127.0.0.1:{site._server.sockets[0].getsockname()[1]}"
    try:
        yield service
    finally:
        await runner.cleanup()


def config(service, tmp_path, *, max_images=3, continuous=True, **worker_extra):
    worker_cfg = {
        "max_queue": 10,
        "timeout_s": 20,
        "max_images": max_images,
        "max_video_duration_ms": 30_000,
        **worker_extra,
    }
    if continuous:
        worker_cfg["continuous"] = policy(tmp_path)
    return {
        "runtime": {"mode": "lab"},
        "controller_origins": [service.origin],
        "device": {"mac": "02:00:00:00:00:99"},
        "inference": {"base_url": service.origin + "/v1", "model": "synthetic-vision"},
        "face_recognition": {"server": service.origin, "camera_ids": [CAMERA]},
        "worker": worker_cfg,
    }


def roi_item(tracker, ts, *, confidence=0.9):
    return {
        "roi": {
            "name": "",
            "coord": [380, 280, 140, 200],
            "trackerId": tracker,
            "attributes": {"objectType": "face"},
            "confidence": confidence,
            "objectType": "face",
        },
        "ts": ts,
    }


def face_task(event=EVENT, *, duration_ms=10_000, post_vlm=True, key_moments=None, face_meta=None):
    end = START + duration_ms
    base = {
        "camera": CAMERA,
        "event": event,
        "channel": 0,
        "start": START,
        "end": end,
        "type": "rotating",
        "mute": True,
        "format": "mp4",
        "createEvent": False,
    }
    query = {k: ("true" if v is True else "false" if v is False else str(v)) for k, v in base.items()}
    return {
        "command": "recognizeKeyFrames",
        "payload": {
            "reqUrl": "/internal/aiprocessors/video/export?" + urlencode(query),
            "resUrl": "/internal/aiprocessors/recognize-anything",
            "ramType": "videoWithRecognition",
            "keyMoments": list(key_moments) if key_moments is not None else [START + 1000, START + 5000],
            "postVLM": post_vlm,
            "faceMeta": face_meta if face_meta is not None else [roi_item(7, START + 2000)],
            **base,
        },
    }


def write_native_inventory(tmp_path):
    (tmp_path / "camera-inventory.json").write_text(json.dumps({"cameras": [{
        "id": CAMERA,
        "featureFlags": {"smartDetectTypes": ["person", "face"]},
        "smartDetectSettings": {"objectTypes": ["person", "face"]},
    }]}))


async def test_continuous_short_face_task_matches_faces_and_captions_full_frames(
        controller, tmp_path, monkeypatch):
    FaceStore(tmp_path).enroll("Synthetic Alice", ALICE, embedding_space="a" * 64)
    worker = JobProcessor(config(controller, tmp_path, max_images=2), tmp_path,
                          camera_registry=MutableRegistry(CAMERA))
    decoded = []

    async def fake_frame(data, headers, url, job, *, timestamp=None):
        decoded.append(timestamp)
        return FRAME

    monkeypatch.setattr(worker, "_video_frame", fake_frame)
    item = face_task(
        key_moments=[START + 1000, START + 4000, START + 8000],
        face_meta=[roi_item(7, START + 2000), roi_item(8, START + 3000), roi_item(9, START + 6000)],
    )
    original = deepcopy(item)
    try:
        result = await worker.handle(item)
        admitted = worker.captions["admitted"]
    finally:
        await worker.stop()

    assert item == original
    assert admitted == 1
    assert len(controller.export_queries) == 1
    assert len(controller.face_requests) == 3
    assert len(controller.vision_requests) == 1
    # Only sampled full frames go to the vision provider (max_images=2, not 3 face crops).
    vision_images = [
        part for part in controller.vision_requests[0]["messages"][0]["content"]
        if part.get("type") == "image_url"
    ]
    assert len(vision_images) == 2
    for part in vision_images:
        url = part["image_url"]["url"]
        encoded = url.split(",", 1)[1]
        assert base64.b64decode(encoded) == FRAME
    assert set(decoded) == {START + 1000, START + 2000, START + 3000, START + 6000, START + 8000}

    [parts] = controller.callbacks
    assert set(parts) == {"face", "7", "8", "9", "ram"}
    face = parts["face"][1]
    ram = parts["ram"][1]
    assert face["faceAttrs"]["7"]["matchedName"] == "Synthetic Alice"
    assert ram["cameraId"] == CAMERA and ram["eventId"] == EVENT
    assert ram["description"] == "Synthetic description."
    assert ram["keyMomentsTags"] == [] and ram["thumbnailTags"] == []
    for internal in ("_caption", "_caption_moments", "_face_window"):
        assert internal not in face
        assert internal not in ram
    assert result["result"] == {"faces": 3, "matched": 3, "described": 1}

    # Journal on disk must not store descriptions, matched names, crops, or internal fields.
    journal_files = list((tmp_path / "worker-jobs").glob("*.json"))
    assert len(journal_files) == 1
    journal_text = journal_files[0].read_text()
    for secret in ("Synthetic description.", "Synthetic Alice", "_caption", "_caption_moments", "_face_window"):
        assert secret not in journal_text


async def test_continuous_face_task_with_post_vlm_false_stays_local_only(
        controller, tmp_path, monkeypatch):
    FaceStore(tmp_path).enroll("Synthetic Alice", ALICE, embedding_space="a" * 64)
    worker = JobProcessor(config(controller, tmp_path), tmp_path,
                          camera_registry=MutableRegistry(CAMERA))

    async def fake_frame(data, headers, url, job, *, timestamp=None):
        return FRAME

    monkeypatch.setattr(worker, "_video_frame", fake_frame)
    try:
        result = await worker.handle(face_task(post_vlm=False))
        admitted = worker.captions["admitted"]
    finally:
        await worker.stop()

    assert admitted == 0
    assert controller.vision_requests == []
    [parts] = controller.callbacks
    assert set(parts) == {"face", "7"}
    assert "ram" not in parts
    assert result["result"] == {"faces": 1, "matched": 1}


async def test_caption_budget_meters_captioned_face_and_skips_non_captioned_face(
        controller, tmp_path, monkeypatch):
    FaceStore(tmp_path).enroll("Synthetic Alice", ALICE, embedding_space="a" * 64)
    worker = JobProcessor(config(controller, tmp_path), tmp_path,
                          camera_registry=MutableRegistry(CAMERA))

    async def fake_frame(data, headers, url, job, *, timestamp=None):
        return FRAME

    monkeypatch.setattr(worker, "_video_frame", fake_frame)
    try:
        assert worker.caption_budget is not None
        # Fill the global hourly caption budget.
        for idx in range(LIMIT):
            worker.caption_budget.reserve(f"{idx:064x}", f"{idx:064x}", f"other-camera-{idx}")

        exports_before = len(controller.export_queries)
        with pytest.raises(WorkerError, match="budget is exhausted"):
            await worker.submit(face_task(event="exhausted-face", post_vlm=True))
        assert len(controller.export_queries) == exports_before
        assert controller.vision_requests == []
        assert worker.captions["exhausted"] == 1

        # Non-captioned face task (postVLM=False) still succeeds without consuming budget.
        result = await worker.handle(face_task(event="local-only-face", post_vlm=False))
        assert result["result"] == {"faces": 1, "matched": 1}
        assert worker.captions["admitted"] == 0
        assert controller.vision_requests == []
    finally:
        await worker.stop()


async def test_native_face_camera_continuous_skips_local_faces_but_captions(
        controller, tmp_path, monkeypatch):
    write_native_inventory(tmp_path)
    worker = JobProcessor(config(controller, tmp_path), tmp_path,
                          camera_registry=MutableRegistry(CAMERA))
    decoded = []

    async def fake_frame(data, headers, url, job, *, timestamp=None):
        query = dict(parse_qsl(urlsplit(url).query))
        q_start, q_end = int(query["start"]), int(query["end"])
        assert 0 < q_end - q_start <= 30_000
        assert q_start <= timestamp <= q_end
        decoded.append(timestamp)
        return FRAME

    monkeypatch.setattr(worker, "_video_frame", fake_frame)
    try:
        result = await worker.handle(face_task(
            duration_ms=45_000,
            key_moments=[START + 5_000, START + 15_000],
            face_meta=[roi_item(1, START + 10_000)],
        ))
    finally:
        await worker.stop()

    assert controller.face_requests == []
    assert len(controller.export_queries) == 1
    assert len(controller.vision_requests) == 1
    assert decoded
    [parts] = controller.callbacks
    assert set(parts) == {"face", "ram"}
    assert parts["face"][1]["faceSnapshots"] == []
    assert parts["face"][1]["faceAttrs"] == {}
    assert parts["ram"][1]["description"] == "Synthetic description."
    assert parts["ram"][1]["keyMomentsTags"] == []
    assert result["result"] == {"faces": 0, "matched": 0, "described": 1}


@pytest.mark.parametrize("bad_moments", [[], [START - 1], [START + 10_001], ["bad"], [START + 1] * 129])
async def test_face_task_rejects_invalid_key_moments_before_fetch(controller, tmp_path, bad_moments):
    worker = JobProcessor(config(controller, tmp_path), tmp_path,
                          camera_registry=MutableRegistry(CAMERA))
    try:
        with pytest.raises(WorkerError, match="at most 128 integer timestamps"):
            await worker.submit(face_task(key_moments=bad_moments))
        assert controller.export_queries == []
        assert controller.face_requests == []
        assert controller.vision_requests == []
    finally:
        await worker.stop()


# --- Regression tests for audit findings #1-#7, #10 and edge cases ---


def test_is_caption_job_helper():
    assert _is_caption_job("recognizeKeyFrames", {}) is True
    assert _is_caption_job("describe", {}) is True
    assert _is_caption_job("sessionDescribe", {}) is True
    assert _is_caption_job("describeImage", {"_describe": True}) is True
    assert _is_caption_job("describeImage", {}) is False
    assert _is_caption_job("recognizeFaces", {"_caption": True}) is True
    assert _is_caption_job("recognizeFaces", {}) is False
    assert _is_caption_job("on_demand", {}) is False
    assert _is_caption_job("speechToText", {}) is False


async def test_captioned_face_jobs_use_caption_lane_and_do_not_starve_local_jobs(
        controller, tmp_path):
    worker = JobProcessor(config(controller, tmp_path, max_concurrency=2, inference_concurrency=1),
                          tmp_path, camera_registry=MutableRegistry(CAMERA))
    gate_open = asyncio.Event()
    done = []

    def normalize(command):
        op = command["operation"]
        payload = {**command.get("payload", {}), "_name": command["name"]}
        job_id = hashlib.sha256(command["name"].encode()).hexdigest()
        return job_id, "0" * 64, op, payload, "http://127.0.0.1:9/cb", "face", [], 10

    async def execute(job):
        if _is_caption_job(job.operation, job.payload):
            await gate_open.wait()
        done.append(job.payload.get("_name"))
        return {"status": "processed", "jobId": job.job_id, "result": {}}

    worker._normalize, worker._execute = normalize, execute
    try:
        cap1, _ = await worker._admit({"operation": "recognizeFaces", "name": "cap-1",
                                       "payload": {"camera": CAMERA, "_caption": True}})
        cap2, _ = await worker._admit({"operation": "recognizeFaces", "name": "cap-2",
                                       "payload": {"camera": CAMERA, "_caption": True}})
        for _ in range(20):
            await asyncio.sleep(0)
        local, _ = await worker._admit({"operation": "speechToText", "name": "speech"})
        urgent, _ = await worker._admit({"operation": "on_demand", "name": "summary",
                                         "payload": {"camera": CAMERA}})
        await asyncio.wait_for(asyncio.gather(local.future, urgent.future), 2)
        assert set(done) == {"speech", "summary"}
        gate = worker.status()["inference_gate"]
        assert gate["caption_lane"] == 1
        assert gate["captions_active"] == 1
        assert gate["captions_waiting"] == 1
        gate_open.set()
        await asyncio.wait_for(asyncio.gather(cap1.future, cap2.future), 2)
    finally:
        await worker.stop()


def test_captioned_face_timeout_honors_caption_timeout_s(controller, tmp_path):
    worker = JobProcessor(config(controller, tmp_path, timeout_s=120, caption_timeout_s=90),
                          tmp_path, camera_registry=MutableRegistry(CAMERA))
    captioned = worker._normalize_faces(face_task(event="cap-timeout", post_vlm=True))
    local = worker._normalize_faces(face_task(event="local-timeout", post_vlm=False))
    assert captioned[7] == 90
    assert local[7] == 60


async def test_narrowed_captioned_face_job_falls_back_to_face_timestamp_and_keeps_task_end(
        controller, tmp_path, monkeypatch):
    FaceStore(tmp_path).enroll("Synthetic Alice", ALICE, embedding_space="a" * 64)
    worker = JobProcessor(config(controller, tmp_path, max_images=2), tmp_path,
                          camera_registry=MutableRegistry(CAMERA))
    narrowed_bounds = (START + 1_000, START + 16_000)
    decoded = []

    async def fake_fetch_adaptive(self_worker, url, kind, *, anchors=None):
        headers = {"x-start-timestamp": str(narrowed_bounds[0])}
        return controller.video, headers, url, narrowed_bounds

    async def fake_frame(data, headers, url, job, *, timestamp=None):
        decoded.append((timestamp, job.payload["start"], job.payload["end"]))
        return FRAME

    monkeypatch.setattr(JobProcessor, "_fetch_adaptive", fake_fetch_adaptive)
    monkeypatch.setattr(worker, "_video_frame", fake_frame)
    # Face at START+1_000 and another at START+16_000 (narrowed end); keyMoment at START+25_000 is outside.
    item = face_task(
        duration_ms=30_000,
        key_moments=[START + 25_000],
        face_meta=[roi_item(7, START + 1_000), roi_item(8, START + 16_000)],
    )
    try:
        result = await worker.handle(item)
    finally:
        await worker.stop()

    assert result["result"] == {"faces": 2, "matched": 2, "described": 1}
    assert any(ts == START + 16_000 for ts, _, _ in decoded)
    # Only the original task end may use the last-frame fallback; a narrowed
    # export end is not the task end (prevents false EOF recovery).
    assert all(start == narrowed_bounds[0] for _, start, _ in decoded)
    assert all(end == START + 30_000 for _, _, end in decoded)
    assert len(controller.vision_requests) == 1
    assert controller.callbacks[0]["ram"][1]["description"] == "Synthetic description."


def test_select_face_window_centers_pre_roll_slack():
    start, end = _select_face_window([START + 60_000, START + 70_000], START, START + 90_000, 30_000)
    assert (start, end) == (START + 50_000, START + 80_000)
    assert start < START + 60_000
    assert end - start == 30_000


async def test_export_header_shift_without_narrowing_avoids_negative_offset(
        controller, tmp_path, monkeypatch):
    FaceStore(tmp_path).enroll("Synthetic Alice", ALICE, embedding_space="a" * 64)
    worker = JobProcessor(config(controller, tmp_path), tmp_path,
                          camera_registry=MutableRegistry(CAMERA))
    decoded = []

    async def fake_fetch_adaptive(self_worker, url, kind, *, anchors=None):
        headers = {"x-start-timestamp": str(START + 500)}
        return controller.video, headers, url, None

    async def fake_frame(data, headers, url, job, *, timestamp=None):
        header_start = int(headers["x-start-timestamp"])
        assert timestamp >= header_start, f"negative offset: {timestamp} < {header_start}"
        decoded.append((timestamp, job.payload["start"], job.payload["end"]))
        return FRAME

    monkeypatch.setattr(JobProcessor, "_fetch_adaptive", fake_fetch_adaptive)
    monkeypatch.setattr(worker, "_video_frame", fake_frame)
    item = face_task(
        duration_ms=10_000,
        key_moments=[START + 200, START + 5_000],
        face_meta=[roi_item(7, START + 2_000)],
    )
    try:
        result = await worker.handle(item)
    finally:
        await worker.stop()

    assert result["result"] == {"faces": 1, "matched": 1, "described": 1}
    assert all(start == START + 500 for _, start, _ in decoded)
    assert START + 200 not in [ts for ts, _, _ in decoded]


async def test_last_caption_model_tracks_captioned_face_and_ignores_local_face(
        controller, tmp_path, monkeypatch):
    FaceStore(tmp_path).enroll("Synthetic Alice", ALICE, embedding_space="a" * 64)
    worker = JobProcessor(config(controller, tmp_path), tmp_path,
                          camera_registry=MutableRegistry(CAMERA))

    async def fake_frame(data, headers, url, job, *, timestamp=None):
        return FRAME

    monkeypatch.setattr(worker, "_video_frame", fake_frame)
    try:
        await worker.handle(face_task(event="cap-model", post_vlm=True))
        assert worker.status()["last_caption_model"] == {
            "observation": "reported", "model": "synthetic-vision"
        }
        await worker.handle(face_task(event="local-model", post_vlm=False))
        assert worker.status()["last_caption_model"] == {
            "observation": "reported", "model": "synthetic-vision"
        }
    finally:
        await worker.stop()


@pytest.mark.parametrize("continuous,bad_moments", [
    (True, []),
    (True, [START - 1]),
    (False, []),
    (False, [START + 10_001]),
])
async def test_non_captioned_face_tasks_keep_lenient_key_moments(
        controller, tmp_path, monkeypatch, continuous, bad_moments):
    FaceStore(tmp_path).enroll("Synthetic Alice", ALICE, embedding_space="a" * 64)
    registry = MutableRegistry(CAMERA) if continuous else None
    worker = JobProcessor(config(controller, tmp_path, continuous=continuous), tmp_path,
                          camera_registry=registry)

    async def fake_frame(data, headers, url, job, *, timestamp=None):
        return FRAME

    monkeypatch.setattr(worker, "_video_frame", fake_frame)
    try:
        result = await worker.handle(face_task(post_vlm=False, key_moments=bad_moments))
    finally:
        await worker.stop()

    assert result["result"] == {"faces": 1, "matched": 1}
    assert controller.vision_requests == []
    assert "ram" not in controller.callbacks[0]


async def test_registry_flip_preserves_replay_identity_for_identical_face_task(
        controller, tmp_path, monkeypatch):
    FaceStore(tmp_path).enroll("Synthetic Alice", ALICE, embedding_space="a" * 64)
    registry = MutableRegistry(CAMERA)
    worker = JobProcessor(config(controller, tmp_path), tmp_path, camera_registry=registry)

    async def fake_frame(data, headers, url, job, *, timestamp=None):
        return FRAME

    monkeypatch.setattr(worker, "_video_frame", fake_frame)
    item = face_task(event="registry-flip", post_vlm=True)
    try:
        await worker.handle(item)
        assert len(controller.export_queries) == 1
        assert len(controller.vision_requests) == 1
        assert len(controller.callbacks) == 1

        # Flip registry eligibility off and resubmit the identical task.
        registry.allowed_ids = frozenset()
        dup = await worker.submit(deepcopy(item))
        assert dup["duplicate"] is True
        assert len(controller.export_queries) == 1
        assert len(controller.vision_requests) == 1
        assert len(controller.callbacks) == 1

        # Changing a real input field still conflicts.
        changed = deepcopy(item)
        changed["payload"]["keyMoments"] = [START + 1000, START + 6000]
        with pytest.raises(WorkerError, match="different input"):
            await worker.submit(changed)
    finally:
        await worker.stop()


async def test_native_face_skip_counter_excludes_rejected_and_duplicate_jobs(
        controller, tmp_path, monkeypatch):
    write_native_inventory(tmp_path)
    worker = JobProcessor(config(controller, tmp_path), tmp_path,
                          camera_registry=MutableRegistry(CAMERA))

    async def fake_frame(data, headers, url, job, *, timestamp=None):
        return FRAME

    monkeypatch.setattr(worker, "_video_frame", fake_frame)
    try:
        for idx in range(LIMIT):
            worker.caption_budget.reserve(f"{idx:064x}", f"{idx:064x}", f"other-camera-{idx}")
        with pytest.raises(WorkerError, match="budget is exhausted"):
            await worker.submit(face_task(event="native-budget-reject", post_vlm=True))
        assert worker.status()["faces"]["skipped_native_face_camera"] == 0

        item = face_task(event="native-local-once", post_vlm=False)
        await worker.handle(item)
        assert worker.status()["faces"]["skipped_native_face_camera"] == 1
        dup = await worker.submit(deepcopy(item))
        assert dup["duplicate"] is True
        assert worker.status()["faces"]["skipped_native_face_camera"] == 1
    finally:
        await worker.stop()


async def test_long_face_event_with_out_of_window_key_moments_falls_back(
        controller, tmp_path, monkeypatch):
    FaceStore(tmp_path).enroll("Synthetic Alice", ALICE, embedding_space="a" * 64)
    worker = JobProcessor(config(controller, tmp_path, max_images=1), tmp_path,
                          camera_registry=MutableRegistry(CAMERA))
    decoded = []

    async def fake_frame(data, headers, url, job, *, timestamp=None):
        decoded.append(timestamp)
        return FRAME

    monkeypatch.setattr(worker, "_video_frame", fake_frame)
    item = face_task(
        duration_ms=90_000,
        key_moments=[START + 1_000, START + 2_000],
        face_meta=[roi_item(1, START + 60_000), roi_item(2, START + 70_000), roi_item(3, START + 80_000)],
    )
    try:
        result = await worker.handle(item)
    finally:
        await worker.stop()

    assert result["result"] == {"faces": 3, "matched": 3, "described": 1}
    assert len(controller.vision_requests) == 1
    # max_images=1 samples the middle fallback timestamp (START + 70_000).
    assert decoded.count(START + 70_000) == 2


async def test_disallowed_camera_and_non_continuous_stay_local_only(
        controller, tmp_path, monkeypatch):
    FaceStore(tmp_path).enroll("Synthetic Alice", ALICE, embedding_space="a" * 64)

    async def fake_frame(data, headers, url, job, *, timestamp=None):
        return FRAME

    # Continuous mode with disallowed camera.
    worker = JobProcessor(config(controller, tmp_path, continuous=True), tmp_path,
                          camera_registry=MutableRegistry("other-camera"))
    monkeypatch.setattr(worker, "_video_frame", fake_frame)
    try:
        result = await worker.handle(face_task(event="disallowed-cam", post_vlm=True))
        assert result["result"] == {"faces": 1, "matched": 1}
        assert worker.captions["admitted"] == 0
        assert controller.vision_requests == []
    finally:
        await worker.stop()

    # Non-continuous mode with postVLM=True.
    other_state = tmp_path / "non_continuous"
    other_state.mkdir()
    FaceStore(other_state).enroll("Synthetic Alice", ALICE, embedding_space="a" * 64)
    worker2 = JobProcessor(config(controller, other_state, continuous=False), other_state)
    monkeypatch.setattr(worker2, "_video_frame", fake_frame)
    try:
        result = await worker2.handle(face_task(event="non-continuous", post_vlm=True))
        assert result["result"] == {"faces": 1, "matched": 1}
        assert controller.vision_requests == []
    finally:
        await worker2.stop()


async def test_status_counts_caption_waiting_as_queued(controller, tmp_path):
    worker = JobProcessor(config(controller, tmp_path, continuous=True), tmp_path,
                          camera_registry=MutableRegistry(CAMERA))
    try:
        sentinel = object()
        worker._pending["waiting-caption"] = sentinel
        worker._caption_waiting.append((1, 0, sentinel))
        status = worker.status()
        assert status["queued"] == 1
        assert status["active"] == 0
    finally:
        worker._pending.pop("waiting-caption", None)
        worker._caption_waiting.clear()
        await worker.stop()


async def test_disabled_callback_strips_tag_embeddings_from_journal(controller, tmp_path, monkeypatch):
    cfg = config(controller, tmp_path, continuous=False)
    cfg["worker"]["callback_mode"] = "disabled"
    cfg["worker"]["test_scope"] = {"kind": "recognizeKeyFrames", "camera_id": CAMERA,
                                   "permit_id": "disabled-journal-permit"}
    cfg["search"] = {"enabled": True, "profile": "clip-basic-v1"}
    cfg["find_anything"] = {"clip_server": "http://127.0.0.1:8180",
                            "index_camera_ids": [CAMERA]}
    worker = JobProcessor(cfg, tmp_path)

    async def fake_fetch(*_args, **_kwargs):
        return b"video", {"x-start-timestamp": str(START)}, "https://example.invalid/v.mp4", None

    async def fake_frame(*_args, **_kwargs):
        return FRAME

    async def fake_index(*_args, **_kwargs):
        heavy = [{"id": f"obj-{i}", "imgEmbed": [0.1] * 768, "reidEmbed": [0.2] * 1024}
                 for i in range(6)]
        return heavy, heavy, []

    monkeypatch.setattr(worker, "_fetch_adaptive", fake_fetch)
    monkeypatch.setattr(worker, "_video_frame", fake_frame)
    monkeypatch.setattr(worker, "_index_objects", fake_index)
    from test_find_anything import roi
    query = {"camera": CAMERA, "event": "evt-disabled-journal", "channel": "0",
             "start": str(START), "end": str(START + 10_000), "type": "rotating",
             "mute": "true", "format": "mp4", "createEvent": "false"}
    task = {"command": "recognizeKeyFrames", "payload": {
        "camera": CAMERA, "event": "evt-disabled-journal", "channel": 0,
        "start": START, "end": START + 10_000, "type": "rotating", "mute": True,
        "format": "mp4", "createEvent": False, "ramType": "video", "postVLM": True,
        "keyMoments": [START + 1_000],
        "thumbnailMs": [START + 1_000],
        "thumbnailMeta": [roi(7, START + 1_000, [10, 10, 100, 100])],
        "reqUrl": "/internal/aiprocessors/video/export?" + urlencode(query),
        "resUrl": "/internal/aiprocessors/recognize-anything",
    }}
    try:
        result = await worker.handle(task)
        assert result["callback"] == "disabled"
        assert result["result"]["thumbnailTags"] == 6
        assert result["result"]["keyMomentsTags"] == 6
        journal_path = tmp_path / "worker-jobs" / f"{result['jobId']}.json"
        assert journal_path.stat().st_size < 65_536
    finally:
        await worker.stop()

    reloaded = JobProcessor(cfg, tmp_path)
    try:
        assert result["jobId"] in reloaded._history
    finally:
        await reloaded.stop()
