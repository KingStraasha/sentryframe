"""Bounded-window regression tests for long face-recognition events."""

from copy import deepcopy
import json
from urllib.parse import parse_qsl, urlencode, urlsplit

from aiohttp import web
import pytest
import pytest_asyncio

from aikey.faces import FaceStore
from aikey.worker import JobProcessor, WorkerError
from test_continuous_admission import MutableRegistry, policy
from io import BytesIO
from PIL import Image

_buf = BytesIO()
Image.new("RGB", (64, 64), (128, 128, 128)).save(_buf, format="JPEG")
FRAME = _buf.getvalue()

CAMERA, EVENT = "face-camera-fixture", "face-long-event-fixture"
START = 1_700_000_000_000
ALICE = [1.0] + [0.0] * 127


class SyntheticFaceController:
    def __init__(self):
        self.video = b"0000ftypmp42" + b"\x00" * 64
        self.export_queries = []
        self.face_requests = []
        self.clip_requests = []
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

    async def image(self, request):
        reader = await request.multipart()
        parts = {}
        while (part := await reader.next()) is not None:
            parts[part.name] = await part.read(decode=False)
        regions = json.loads(parts["regions"])
        self.clip_requests.append(regions)
        return web.json_response({
            "model": "clip-ViT-L-14", "dim": 768,
            "embeddings": [[1.0] + [0.0] * 767 for _ in regions],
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
    service = SyntheticFaceController()
    app = web.Application()
    app.router.add_get("/internal/aiprocessors/video/export", service.export)
    app.router.add_post("/v1/faces", service.faces)
    app.router.add_post("/v1/image", service.image)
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


def continuous_face_config(service, tmp_path, *, indexing=False, max_video_duration_ms=30_000):
    cfg = {
        "runtime": {"mode": "lab"},
        "controller_origins": [service.origin],
        "device": {"mac": "02:00:00:00:00:99"},
        "inference": {"base_url": service.origin + "/v1", "model": "synthetic-vision"},
        "face_recognition": {"server": service.origin, "camera_ids": [CAMERA]},
        "worker": {
            "max_queue": 10,
            "timeout_s": 20,
            "max_video_duration_ms": max_video_duration_ms,
            "continuous": policy(tmp_path),
        },
    }
    if indexing:
        cfg["find_anything"] = {"clip_server": service.origin, "index_camera_ids": [CAMERA]}
        cfg["search"] = {"enabled": True, "profile": "clip-basic-v1"}
    return cfg


def roi_item(tracker, ts, *, object_type="face", confidence=0.9, coord=(380, 280, 140, 200)):
    return {
        "roi": {
            "name": "",
            "coord": list(coord),
            "trackerId": tracker,
            "attributes": {"objectType": object_type},
            "confidence": confidence,
            "objectType": object_type,
        },
        "ts": ts,
    }


def long_face_task(*, duration_ms=36_131, face_meta=None, person_meta=None,
                   roi_meta=None, thumbnail_meta=None, key_moments=None):
    end = START + duration_ms
    base = {
        "camera": CAMERA,
        "event": EVENT,
        "channel": 0,
        "start": START,
        "end": end,
        "type": "rotating",
        "mute": True,
        "format": "mp4",
        "createEvent": False,
    }
    query = {k: ("true" if v is True else "false" if v is False else str(v)) for k, v in base.items()}
    payload = {
        "reqUrl": "/internal/aiprocessors/video/export?" + urlencode(query),
        "resUrl": "/internal/aiprocessors/recognize-anything",
        "ramType": "videoWithRecognition",
        "keyMoments": list(key_moments) if key_moments is not None else [START + 5500, START + 23000],
        "postVLM": True,
        **base,
    }
    if face_meta is not None:
        payload["faceMeta"] = face_meta
    if person_meta is not None:
        payload["personMeta"] = person_meta
    if roi_meta is not None:
        payload["roiMeta"] = roi_meta
    if thumbnail_meta is not None:
        payload["thumbnailMeta"] = thumbnail_meta
    return {"command": "recognizeKeyFrames", "payload": payload}


@pytest.mark.parametrize("use_person_meta", [False, True])
async def test_36s_face_event_uses_one_bounded_export_and_completes(
        controller, tmp_path, monkeypatch, use_person_meta):
    FaceStore(tmp_path).enroll("Synthetic Alice", ALICE, embedding_space="a" * 64)
    worker = JobProcessor(continuous_face_config(controller, tmp_path), tmp_path,
                          camera_registry=MutableRegistry(CAMERA))
    decoded = []

    async def fake_frame(data, headers, url, job, *, timestamp=None):
        query = dict(parse_qsl(urlsplit(url).query))
        q_start, q_end = int(query["start"]), int(query["end"])
        assert 0 < q_end - q_start <= 30_000
        assert q_start <= timestamp <= q_end
        assert (job.payload["start"], job.payload["end"]) == (q_start, q_end)
        decoded.append(timestamp)
        return FRAME

    monkeypatch.setattr(worker, "_video_frame", fake_frame)
    regions = [
        roi_item(1, START + 5500, object_type="person" if use_person_meta else "face", confidence=0.9),
        roi_item(2, START + 15500, object_type="person" if use_person_meta else "face", confidence=0.8),
        roi_item(3, START + 23000, object_type="person" if use_person_meta else "face", confidence=0.7),
    ]
    item = long_face_task(
        duration_ms=36_131,
        face_meta=None if use_person_meta else regions,
        person_meta=regions if use_person_meta else None,
    )
    original = deepcopy(item)
    try:
        result = await worker.handle(item)
    finally:
        await worker.stop()

    assert item == original
    assert len(controller.vision_requests) == 1
    vision_content = controller.vision_requests[0]["messages"][0]["content"]
    assert len([part for part in vision_content if part.get("type") == "image_url"]) == 2
    assert len(controller.export_queries) == 1
    query = dict(parse_qsl(controller.export_queries[0]))
    q_start, q_end = int(query["start"]), int(query["end"])
    assert START <= q_start < q_end <= START + 36_131
    assert 0 < q_end - q_start <= 30_000
    assert query["camera"] == CAMERA and query["event"] == EVENT
    assert query["format"] == "mp4" and query["mute"] == "true" and query["createEvent"] == "false"
    assert query["channel"] == "0" and query["type"] == "rotating"
    assert set(decoded) == {START + 5500, START + 15500, START + 23000}
    assert all(q_start <= ts <= q_end for ts in decoded)
    [parts] = controller.callbacks
    assert "face" in parts and "ram" in parts
    face = parts["face"][1]
    assert face["cameraId"] == CAMERA and face["eventId"] == EVENT
    for internal in ("_face_window", "_caption", "_caption_moments"):
        assert internal not in face
        assert internal not in parts["ram"][1]
    ram = parts["ram"][1]
    assert ram["cameraId"] == CAMERA and ram["eventId"] == EVENT
    assert ram["description"] == "Synthetic description."
    assert ram["keyMomentsTags"] == [] and ram["thumbnailTags"] == []
    assert result["result"] == {"faces": 3, "matched": 3, "described": 1}


async def test_long_event_picks_densest_face_cluster_and_preserves_replay_identity(
        controller, tmp_path, monkeypatch):
    FaceStore(tmp_path).enroll("Synthetic Alice", ALICE, embedding_space="a" * 64)
    worker = JobProcessor(continuous_face_config(controller, tmp_path), tmp_path,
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
    # 1 isolated face near 2s, 3 faces clustered between 60s and 80s.
    face_meta = [
        roi_item(1, START + 2_000, confidence=0.99),
        roi_item(2, START + 60_000, confidence=0.7),
        roi_item(3, START + 70_000, confidence=0.8),
        roi_item(4, START + 80_000, confidence=0.9),
    ]
    item = long_face_task(duration_ms=90_000, face_meta=face_meta, key_moments=[START + 2_000, START + 70_000])
    original = deepcopy(item)
    try:
        result = await worker.handle(item)
        assert item == original
        assert len(controller.export_queries) == 1
        query = dict(parse_qsl(controller.export_queries[0]))
        q_start, q_end = int(query["start"]), int(query["end"])
        assert 0 < q_end - q_start <= 30_000
        assert set(decoded) == {START + 60_000, START + 70_000, START + 80_000}
        assert START + 2_000 not in decoded
        assert len(controller.vision_requests) == 1
        assert result["result"] == {"faces": 3, "matched": 3, "described": 1}

        face = controller.callbacks[0]["face"][1]
        posted_trackers = {snap["trackerID"] for snap in face["faceSnapshots"]}
        assert posted_trackers == {2, 3, 4}
        assert controller.callbacks[0]["ram"][1]["description"] == "Synthetic description."

        # Resubmitting identical original is a duplicate.
        assert (await worker.submit(original))["duplicate"] is True
        assert len(controller.export_queries) == 1

        # Changing even the discarded out-of-window face timestamp conflicts.
        changed = deepcopy(original)
        changed["payload"]["faceMeta"][0]["ts"] = START + 3_000
        with pytest.raises(WorkerError, match="different input"):
            await worker.submit(changed)
        assert len(controller.export_queries) == 1
    finally:
        await worker.stop()


@pytest.mark.parametrize("index_offset_ms,expect_indexed", [
    (65_000, True),    # inside selected cluster window [60s, 90s]
    (5_000, False),    # outside selected cluster window; face task still succeeds
])
async def test_index_targets_are_filtered_to_selected_face_window(
        controller, tmp_path, monkeypatch, index_offset_ms, expect_indexed):
    FaceStore(tmp_path).enroll("Synthetic Alice", ALICE, embedding_space="a" * 64)
    worker = JobProcessor(continuous_face_config(controller, tmp_path, indexing=True), tmp_path,
                          camera_registry=MutableRegistry(CAMERA))
    decoded = []

    async def fake_frame(data, headers, url, job, *, timestamp=None):
        query = dict(parse_qsl(urlsplit(url).query))
        q_start, q_end = int(query["start"]), int(query["end"])
        assert q_start <= timestamp <= q_end
        decoded.append(timestamp)
        return FRAME

    monkeypatch.setattr(worker, "_video_frame", fake_frame)
    face_meta = [
        roi_item(1, START + 60_000, confidence=0.9),
        roi_item(2, START + 70_000, confidence=0.8),
    ]
    roi_meta = [
        roi_item(10, START + index_offset_ms, object_type="person", confidence=0.95,
                 coord=(300, 100, 200, 500)),
    ]
    item = long_face_task(duration_ms=90_000, face_meta=face_meta, roi_meta=roi_meta)
    try:
        result = await worker.handle(item)
    finally:
        await worker.stop()

    assert len(controller.export_queries) == 1
    query = dict(parse_qsl(controller.export_queries[0]))
    q_start, q_end = int(query["start"]), int(query["end"])
    assert 0 < q_end - q_start <= 30_000
    assert all(q_start <= ts <= q_end for ts in decoded)
    [parts] = controller.callbacks
    assert "face" in parts and "ram" in parts
    assert result["result"]["faces"] == 2
    assert result["result"]["described"] == 1
    assert len(controller.vision_requests) == 1
    ram = parts["ram"][1]
    assert ram["description"] == "Synthetic description."
    for internal in ("_face_window", "_caption", "_caption_moments"):
        assert internal not in ram
    if expect_indexed:
        assert START + index_offset_ms in decoded
        assert len(ram["keyMomentsTags"]) == 1
        assert "10" in parts
        assert result["result"]["snapshots"] == 1
    else:
        assert START + index_offset_ms not in decoded
        assert ram["keyMomentsTags"] == []
        assert "10" not in parts
        assert "snapshots" not in result["result"]


@pytest.mark.parametrize("mutation,error_pattern", [
    ("over_hour", "configured duration bound"),
    ("mismatch", "exact"),
    ("foreign", "origin|approved|export|URL|redirect"),
    ("duplicate", "exact"),
    ("bad_start", "limited to captioned, muted target-camera video"),
])
async def test_long_face_event_rejects_invalid_duration_and_contract_before_fetch(
        controller, tmp_path, mutation, error_pattern):
    item = long_face_task(duration_ms=36_131, face_meta=[roi_item(1, START + 5500)])
    body = item["payload"]
    if mutation == "over_hour":
        item = long_face_task(duration_ms=3_600_001, face_meta=[roi_item(1, START + 5500)])
    elif mutation == "mismatch":
        body["reqUrl"] = body["reqUrl"].replace(f"end={body['end']}", f"end={body['end'] - 1}")
    elif mutation == "foreign":
        body["reqUrl"] = "https://not-approved.invalid" + body["reqUrl"]
    elif mutation == "duplicate":
        body["reqUrl"] += f"&camera={CAMERA}"
    elif mutation == "bad_start":
        body["start"] = body["end"]

    worker = JobProcessor(continuous_face_config(controller, tmp_path), tmp_path,
                          camera_registry=MutableRegistry(CAMERA))
    try:
        with pytest.raises(WorkerError, match=error_pattern):
            await worker.submit(item)
        assert controller.export_queries == []
        assert controller.face_requests == []
        assert controller.callbacks == []
    finally:
        await worker.stop()


async def test_non_continuous_face_event_still_rejects_over_max_duration(controller, tmp_path):
    cfg = continuous_face_config(controller, tmp_path)
    del cfg["worker"]["continuous"]
    worker = JobProcessor(cfg, tmp_path)
    item = long_face_task(duration_ms=36_131, face_meta=[roi_item(1, START + 5500)])
    try:
        with pytest.raises(WorkerError, match="configured duration bound"):
            await worker.submit(item)
        assert controller.export_queries == []
    finally:
        await worker.stop()
