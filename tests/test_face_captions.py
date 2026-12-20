"""Tests for continuous face-camera tasks producing stored captions."""

from copy import deepcopy
from io import BytesIO
import json
from urllib.parse import parse_qsl, urlencode, urlsplit

from aiohttp import web
from PIL import Image
import pytest
import pytest_asyncio

from aikey.caption_budget import LIMIT
from aikey.faces import FaceStore
from aikey.worker import JobProcessor, WorkerError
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
        return web.json_response({"choices": [{"finish_reason": "stop",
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


def config(service, tmp_path, *, max_images=3):
    return {
        "runtime": {"mode": "lab"},
        "controller_origins": [service.origin],
        "device": {"mac": "02:00:00:00:00:99"},
        "inference": {"base_url": service.origin + "/v1", "model": "synthetic-vision"},
        "face_recognition": {"server": service.origin, "camera_ids": [CAMERA]},
        "worker": {
            "max_queue": 10,
            "timeout_s": 20,
            "max_images": max_images,
            "max_video_duration_ms": 30_000,
            "continuous": policy(tmp_path),
        },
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
