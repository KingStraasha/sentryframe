"""Basic/legacy person ReID (Protect 7.4.x): contracts, server helpers, capability, and worker."""

import io
import json
import math
import time
from urllib.parse import parse_qs, urlsplit

from aiohttp import web
import pytest
import pytest_asyncio
from PIL import Image

from aikey import clip, person_reid, reid_server
from aikey.config import ConfigError, defaults, validate_config
from aikey.device import DeviceService
from aikey.worker import JobProcessor, WorkerError
from test_basic_descriptions import device_config

CAMERA = "reid-camera-fixture"
EVENT = "reid-event-fixture"
FAKE_MP4 = b"\x00\x00\x00\x18ftypisom\x00\x00\x02\x00isomiso2"


def _make_jpeg(size=(160, 120), color=(40, 120, 200)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, format="JPEG")
    return buf.getvalue()


def _unit_1024(x=3.0, y=4.0) -> list[float]:
    return [x, y] + [0.0] * 1022


# --- person_reid.validate_config ---------------------------------------------

def test_validate_config_accepts_local_and_private_http():
    assert person_reid.validate_config(None) is None
    assert person_reid.validate_config({"server": "http://127.0.0.1:8182"}) == {
        "server": "http://127.0.0.1:8182"
    }
    assert person_reid.validate_config({"server": "http://127.0.0.1:8182/"}) == {
        "server": "http://127.0.0.1:8182"
    }
    assert person_reid.validate_config({"server": "http://192.168.10.20:8182"}) == {
        "server": "http://192.168.10.20:8182"
    }
    assert person_reid.validate_config({"server": "http://10.0.0.5:8182"}) == {
        "server": "http://10.0.0.5:8182"
    }


@pytest.mark.parametrize("bad", [
    {},
    "http://127.0.0.1:8182",
    True,
    {"server": ""},
    {"server": "   "},
    {"server": "https://127.0.0.1:8182"},
    {"server": "http://8.8.8.8:8182"},
    {"server": "http://example.com:8182"},
    {"server": "http://127.0.0.1:8182/v1"},
    {"server": "http://127.0.0.1:8182?a=1"},
    {"server": "http://127.0.0.1:8182#frag"},
    {"server": "http://user:pass@127.0.0.1:8182"},
    {"server": "http://127.0.0.1:8182", "extra": True},
    {"server": True},
])
def test_validate_config_rejects_invalid_values(bad):
    with pytest.raises(person_reid.PersonReIDError):
        person_reid.validate_config(bad)


def test_config_py_wraps_person_reid_error(tmp_path):
    cfg = defaults(tmp_path, "020000000001")
    cfg["person_reid"] = {"server": "http://8.8.8.8:8182"}
    with pytest.raises(ConfigError):
        validate_config(cfg)

    cfg["person_reid"] = {"server": "http://127.0.0.1:8182/"}
    validated = validate_config(cfg)
    assert validated["person_reid"] == {"server": "http://127.0.0.1:8182"}


# --- person_reid.embedding_response ------------------------------------------

def test_embedding_response_normalizes_and_rounds_1024():
    raw = json.dumps({
        "embedding": _unit_1024(3.0, 4.0),
        "model": "person-reidentification-retail-0288",
        "dim": 1024,
    }).encode()
    vec = person_reid.embedding_response(raw)
    assert len(vec) == 1024
    assert vec[:4] == [0.6, 0.8, 0.0, 0.0]
    assert math.isclose(math.hypot(*vec), 1.0, abs_tol=1e-5)


@pytest.mark.parametrize("magnitude", [1e-300, 1e-150, 1e150, 1e300])
def test_embedding_response_handles_extreme_magnitudes(magnitude):
    raw = json.dumps({
        "embedding": [3.0 * magnitude, 4.0 * magnitude] + [0.0] * 1022,
        "model": "person-reidentification-retail-0288",
        "dim": 1024,
    }).encode()
    vec = person_reid.embedding_response(raw)
    assert math.isclose(vec[0], 0.6, abs_tol=1e-5)
    assert math.isclose(vec[1], 0.8, abs_tol=1e-5)
    assert math.isclose(math.hypot(*vec), 1.0, abs_tol=1e-5)


@pytest.mark.parametrize("payload", [
    {"embedding": [0.6, 0.8] + [0.0] * 254, "model": "retail-0288", "dim": 256},
    {"embedding": [0.6, 0.8] + [0.0] * 254, "model": "retail-0288", "dim": 1024},
    {"embedding": [0.0] * 1024, "model": "retail-0288", "dim": 1024},
    {"embedding": [True] + [0.0] * 1023, "model": "retail-0288", "dim": 1024},
    {"embedding": _unit_1024(), "model": "", "dim": 1024},
    {"embedding": _unit_1024(), "model": "retail-0288", "dim": True},
    {"embedding": _unit_1024(), "model": "retail-0288"},
    {"embedding": _unit_1024(), "model": "retail-0288", "dim": 1024, "extra": 1},
])
def test_embedding_response_rejects_invalid_payloads(payload):
    with pytest.raises(person_reid.PersonReIDError):
        person_reid.embedding_response(json.dumps(payload).encode())


def test_embedding_response_rejects_nan_and_inf():
    for token in ("NaN", "Infinity", "-Infinity"):
        raw = (
            '{"embedding":[' + token + ',' + ",".join(["0"] * 1023)
            + '],"model":"retail-0288","dim":1024}'
        ).encode()
        with pytest.raises(person_reid.PersonReIDError):
            person_reid.embedding_response(raw)


# --- person_reid.segment_response --------------------------------------------

def test_segment_response_empty_and_sorted_capped():
    assert person_reid.segment_response(b'{"results": []}') == []
    items = [
        {
            "bbox": [10, 20, 100, 200],
            "contour": [[10, 20], [110, 20], [110, 220], [10, 220]],
            "objectType": "person",
            "score": i / 12.0,
        }
        for i in range(12)
    ]
    cleaned = person_reid.segment_response(json.dumps({"results": items, "model": "seg"}).encode())
    assert len(cleaned) == 8
    assert cleaned[0]["score"] >= cleaned[1]["score"] >= cleaned[-1]["score"]
    assert math.isclose(cleaned[0]["score"], 11 / 12.0)
    assert set(cleaned[0]) == {"bbox", "contour", "objectType", "score"}


@pytest.mark.parametrize("item", [
    {"bbox": [0, 0, 100, 100], "contour": [[0, 0], [10, 0], [10, 10]], "objectType": "vehicle"},
    {"bbox": [0, 0, 0, 100], "contour": [[0, 0], [10, 0], [10, 10]], "objectType": "person"},
    {"bbox": [950, 0, 100, 100], "contour": [[0, 0], [10, 0], [10, 10]], "objectType": "person"},
    {"bbox": [0, 0, 100, 100], "contour": [[0, 0], [10, 0]], "objectType": "person"},
    {"bbox": [0, 0, 100, 100], "contour": [[0, 0], [1001, 0], [10, 10]], "objectType": "person"},
    {"bbox": [0, 0, 100, 100], "contour": [[0, 0], [10, 0], [10, 10]], "objectType": "person", "score": 1.5},
    {"bbox": [0, 0, 100, 100], "contour": [[0, 0], [10, 0], [10, 10]], "objectType": "person", "extra": 1},
    {"bbox": [True, 0, 100, 100], "contour": [[0, 0], [10, 0], [10, 10]], "objectType": "person"},
])
def test_segment_response_rejects_bad_items(item):
    with pytest.raises(person_reid.PersonReIDError):
        person_reid.segment_response(json.dumps({"results": [item]}).encode())


# --- device capability -------------------------------------------------------

async def test_device_capability_basic_person_reid_without_deep_mode(tmp_path):
    async def admit(payload):
        return {"accepted": True}

    svc = DeviceService(device_config(), tmp_path, admit)
    assert svc._served_capabilities()["supportPersonReId"] is False

    cfg_reid = device_config()
    cfg_reid["person_reid"] = {"server": "http://127.0.0.1:8182"}
    svc_reid = DeviceService(cfg_reid, tmp_path / "reid", admit)
    assert svc_reid._served_capabilities()["supportPersonReId"] is True
    assert svc_reid._deep_mode_capable() is False
    flags = svc_reid.get_info()["featureFlags"]
    assert flags["supportPersonReId"] == {"enabled": True, "version": "v1"}
    assert flags["supportDeepMode"] is False
    assert flags["supportVlm"] is False


# --- reid_server pure helpers ------------------------------------------------

def test_reid_server_pad_embedding_and_cosine_preservation():
    src = [3.0, 4.0] + [0.0] * 254
    padded = reid_server.pad_embedding(src, dim=1024)
    assert len(padded) == 1024
    assert padded[:2] == [0.6, 0.8]
    assert all(v == 0.0 for v in padded[2:])
    assert math.isclose(math.hypot(*padded), 1.0, abs_tol=1e-5)

    other = reid_server.pad_embedding([0.0, 5.0] + [0.0] * 254, dim=1024)
    dot = sum(a * b for a, b in zip(padded, other))
    assert math.isclose(dot, 0.8, abs_tol=1e-5)

    for bad in ([], [0.0] * 256, [0.1] * 1025, [True, 1.0], [float("nan"), 1.0]):
        with pytest.raises(ValueError):
            reid_server.pad_embedding(bad, dim=1024)


def test_reid_server_letterbox_and_decode_segments():
    scale, new_w, new_h, pad_x, pad_y = reid_server.letterbox_geometry(1920, 1080, 544, 320)
    assert new_w == 544
    assert new_h == round(1080 * scale)
    assert pad_x == 0
    assert pad_y == (320 - new_h) // 2

    # Full-width, half-height box inside the letterboxed region
    x1, y1, x2, y2 = 0, pad_y, 544, pad_y + new_h // 2
    bbox = reid_server.unletterbox_box(x1, y1, x2, y2, 1920, 1080)
    assert bbox[0] == 0 and bbox[1] == 0
    assert 995 <= bbox[2] <= 1000
    assert 490 <= bbox[3] <= 510

    boxes = [
        [0, pad_y, 272, pad_y + new_h, 0.9],
        [272, pad_y, 544, pad_y + new_h, 0.6],
        [0, pad_y, 100, pad_y + new_h, 0.99],  # non-person
        [0, pad_y, 100, pad_y + new_h, 0.2],   # below threshold
    ]
    labels = [0, 0, 1, 0]
    masks = [object()] * 4

    # Fallback rectangle contour when contour extractor returns None
    fallback = reid_server.decode_segments(
        boxes, labels, masks, 1920, 1080, contour_fn=lambda *a, **kw: None
    )
    assert len(fallback) == 2
    assert fallback[0]["score"] == 0.9
    assert fallback[1]["score"] == 0.6
    assert len(fallback[0]["contour"]) == 4

    # Custom contour extractor result preserved
    custom_pts = [[10, 20], [200, 20], [150, 500], [10, 500]]
    custom = reid_server.decode_segments(
        boxes, labels, masks, 1920, 1080, contour_fn=lambda *a, **kw: custom_pts
    )
    assert custom[0]["contour"] == custom_pts


def test_reid_server_clip_reid_pixels():
    np = pytest.importorskip("numpy")
    picture = Image.new("RGB", (32, 64), (255, 128, 0))
    out1 = reid_server.clip_reid_pixels(picture)
    out2 = reid_server.clip_reid_pixels(picture)

    assert out1.shape == (1, 3, 256, 128)
    assert out1.dtype == np.float32
    assert out1.flags.c_contiguous
    assert np.array_equal(out1, out2)

    expected_r = (1.0 - 0.485) / 0.229
    expected_g = ((128.0 / 255.0) - 0.456) / 0.224
    expected_b = (0.0 - 0.406) / 0.225
    assert np.allclose(out1[0, 0], expected_r, atol=1e-5)
    assert np.allclose(out1[0, 1], expected_g, atol=1e-5)
    assert np.allclose(out1[0, 2], expected_b, atol=1e-5)


# --- worker integration: indexing + segment-video ----------------------------

class MockReidAndController:
    def __init__(self):
        self.reid_calls = 0
        self.segment_calls = 0
        self.reid_status = 200
        self.segment_status = 200
        self.segments = [
            {
                "bbox": [100, 100, 300, 600],
                "contour": [[100, 100], [400, 100], [400, 700], [100, 700]],
                "objectType": "person",
                "score": 0.92,
            },
            {
                "bbox": [550, 150, 250, 550],
                "contour": [[550, 150], [800, 150], [800, 700], [550, 700]],
                "objectType": "person",
                "score": 0.81,
            },
        ]
        self.export_urls = []
        self.callbacks = []

    async def reid(self, request):
        self.reid_calls += 1
        if self.reid_status != 200:
            return web.json_response({"error": "down"}, status=self.reid_status)
        vec = [3.0, 4.0] + [0.0] * 1022
        return web.json_response({
            "embedding": vec,
            "model": "person-reidentification-retail-0288",
            "dim": 1024,
        })

    async def segment(self, request):
        self.segment_calls += 1
        if self.segment_status != 200:
            return web.json_response({"error": "down"}, status=self.segment_status)
        return web.json_response({
            "results": self.segments,
            "model": "instance-segmentation-person-0007",
        })

    async def export(self, request):
        self.export_urls.append(str(request.rel_url))
        return web.Response(body=FAKE_MP4, content_type="video/mp4")

    async def image(self, request):
        return web.Response(body=_make_jpeg((100, 200)), content_type="image/jpeg")

    async def callback(self, request):
        self.callbacks.append((request.path, await request.json()))
        return web.json_response({"received": 1})


@pytest_asyncio.fixture
async def mock_services():
    svc = MockReidAndController()
    app = web.Application()
    app.router.add_post("/v1/reid", svc.reid)
    app.router.add_post("/v1/segment", svc.segment)
    app.router.add_get("/internal/aiprocessors/video/export", svc.export)
    app.router.add_get("/internal/aiprocessors/image/{image}", svc.image)
    app.router.add_post("/internal/camera-upload/{token}", svc.callback)
    runner = web.AppRunner(app, shutdown_timeout=1)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    svc.origin = f"http://127.0.0.1:{site._server.sockets[0].getsockname()[1]}"
    try:
        yield svc
    finally:
        await runner.cleanup()


class _FakeClip:
    async def embed_regions(self, _frame, regions):
        return [[0.1] * 768 for _ in regions]

    async def close(self):
        pass


class _Registry:
    def allows(self, camera_id):
        return camera_id == CAMERA


def _worker_cfg(origin, *, with_reid=True, request_mp4_exports=True, continuous=False):
    cfg = {
        "runtime": {"mode": "lab"},
        "controller_origins": [origin],
        "device": {"mac": "02:00:00:00:00:99"},
        "inference": {"provider": "openai-compatible", "base_url": origin + "/v1", "model": "fixture"},
        "embeddings": {"backend": "disabled"},
        "search": {"enabled": True, "profile": clip.PROFILE},
        "find_anything": {"clip_server": origin, "index_camera_ids": [CAMERA]},
        "worker": {"max_queue": 4, "timeout_s": 20, "request_mp4_exports": request_mp4_exports},
    }
    if with_reid:
        cfg["person_reid"] = {"server": origin}
    if continuous:
        cfg["worker"]["continuous"] = {
            "enabled": True, "camera_models": ["Fixture"], "unmetered": True
        }
    return cfg


def _segment_command(timestamp=10000, **payload_overrides):
    payload = {
        "cameraId": CAMERA,
        "timestamp": timestamp,
        "videoUrl": (
            f"/internal/aiprocessors/video/export?camera={CAMERA}&channel=0"
            f"&type=rotating&start={timestamp - 5000}&end={timestamp + 5000}"
            "&mute=true&format=ubv&createEvent=false"
        ),
        "includeReidEmbedding": True,
    }
    payload.update(payload_overrides)
    return {
        "targetUri": ":7445/segment-video",
        "timeoutMs": 30000,
        "resUrl": "/internal/camera-upload/tok-seg-1",
        "payload": payload,
    }


async def test_index_objects_existing_and_snapshot_attach_reid(mock_services, tmp_path, monkeypatch):
    worker = JobProcessor(_worker_cfg(mock_services.origin), tmp_path)
    worker._clip = _FakeClip()
    frame = _make_jpeg((320, 240))

    async def fake_frame(data, headers, url, job, *, timestamp=None):
        return frame

    monkeypatch.setattr(worker, "_video_frame", fake_frame)
    await worker.start()
    try:
        from types import SimpleNamespace
        job = SimpleNamespace(payload={
            "_index": [
                (1, 1000, [0.1, 0.1, 0.5, 0.9], "person", "existing", 0.9),
                (2, 1000, [0.5, 0.2, 0.9, 0.8], "vehicle", "existing", 0.8),
                (3, 1000, [0.2, 0.2, 0.6, 0.9], "person", "snapshot", 0.85),
                (4, 1000, [0.6, 0.2, 0.9, 0.8], "vehicle", "snapshot", 0.75),
            ]
        })
        tags, moments, images = await worker._index_objects(job, FAKE_MP4, {}, "/export")
        assert mock_services.reid_calls == 2
        by_tracker = {entry["trackerID"]: entry for entry in tags}
        assert set(by_tracker) == {1, 2, 3}
        assert len(by_tracker[1]["reidEmbed"]) == 1024
        assert math.isclose(math.hypot(*by_tracker[1]["reidEmbed"]), 1.0, abs_tol=1e-5)
        assert "reidEmbed" not in by_tracker[2]
        assert len(by_tracker[3]["reidEmbed"]) == 1024
        assert len(moments) == 2
        assert all("reidEmbed" not in m for m in moments)
        assert len(images) == 2
        assert worker.status()["person_reid"]["embeddings"] == 2

        # Server 503 omits reidEmbed without failing indexing
        mock_services.reid_status = 503
        tags2, moments2, _ = await worker._index_objects(job, FAKE_MP4, {}, "/export")
        assert {e["trackerID"] for e in tags2} == {1, 2}
        assert all("reidEmbed" not in e for e in tags2)
        assert len(moments2) == 2
        assert worker.status()["person_reid"]["embedding_failures"] == 2
    finally:
        await worker.stop()


async def test_index_objects_without_person_reid_preserves_old_behavior(mock_services, tmp_path, monkeypatch):
    worker = JobProcessor(_worker_cfg(mock_services.origin, with_reid=False), tmp_path)
    worker._clip = _FakeClip()
    frame = _make_jpeg((320, 240))

    async def fake_frame(data, headers, url, job, *, timestamp=None):
        return frame

    monkeypatch.setattr(worker, "_video_frame", fake_frame)
    await worker.start()
    try:
        from types import SimpleNamespace
        job = SimpleNamespace(payload={
            "_index": [
                (1, 1000, [0.1, 0.1, 0.5, 0.9], "person", "existing", 0.9),
                (3, 1000, [0.2, 0.2, 0.6, 0.9], "person", "snapshot", 0.85),
            ]
        })
        tags, moments, _ = await worker._index_objects(job, FAKE_MP4, {}, "/export")
        assert mock_services.reid_calls == 0
        assert [e["trackerID"] for e in tags] == [1]
        assert "reidEmbed" not in tags[0]
        assert len(moments) == 1
    finally:
        await worker.stop()


async def test_retroactive_index_images_person_reid(mock_services, tmp_path):
    worker = JobProcessor(_worker_cfg(mock_services.origin), tmp_path)
    worker._clip = _FakeClip()
    await worker.start()
    try:
        from types import SimpleNamespace
        job = SimpleNamespace(
            job_id="retro-1",
            fingerprint="retro-fp",
            operation="indexImages",
            payload={"camera": CAMERA, "event": EVENT, "_crops": [(1, 1000), (2, 1000)],
                     "_crop_classes": ["person", "vehicle"]},
            media=[("image", mock_services.origin + "/internal/aiprocessors/image/c1"),
                   ("image", mock_services.origin + "/internal/aiprocessors/image/c2")],
            callback=mock_services.origin + "/internal/camera-upload/tok-retro-1",
            callback_kind="task",
            deadline=time.monotonic() + 30,
        )
        res = await worker._execute_index_images(job)
        assert res["status"] == "processed"
        assert mock_services.reid_calls == 1
        assert worker.status()["person_reid"]["embeddings"] == 1

        mock_services.reid_status = 503
        res2 = await worker._execute_index_images(job)
        assert res2["status"] == "processed"
        assert worker.status()["person_reid"]["embedding_failures"] == 1
    finally:
        await worker.stop()


async def test_segment_video_end_to_end_and_empty_and_failure(mock_services, tmp_path, monkeypatch):
    worker = JobProcessor(_worker_cfg(mock_services.origin, continuous=True), tmp_path,
                          camera_registry=_Registry())
    frame = _make_jpeg((640, 480))

    async def fake_frame(data, headers, url, job, *, timestamp=None):
        assert timestamp == 10000
        return frame

    monkeypatch.setattr(worker, "_video_frame", fake_frame)
    try:
        result = await worker.handle(_segment_command())
        assert result["result"] == {"segments": 2}
        assert mock_services.segment_calls == 1
        assert mock_services.reid_calls == 2
        assert len(mock_services.export_urls) == 1
        assert parse_qs(urlsplit(mock_services.export_urls[0]).query)["format"] == ["mp4"]
        path, body = mock_services.callbacks[-1]
        assert path == "/internal/camera-upload/tok-seg-1"
        assert set(body) == {"results"}
        assert len(body["results"]) == 2
        for entry in body["results"]:
            assert set(entry) == {"embedding", "bbox", "contour", "contours", "objectType"}
            assert entry["objectType"] == "person"
            assert len(entry["embedding"]) == 1024
            assert entry["contours"] == [entry["contour"]]
        assert worker.status()["person_reid"]["segments"] == 1

        # Empty results allowed
        mock_services.segments = []
        cmd_empty = _segment_command()
        cmd_empty["resUrl"] = "/internal/camera-upload/tok-seg-2"
        await worker.handle(cmd_empty)
        assert mock_services.callbacks[-1][1] == {"results": []}

        # Segmenter failure raises WorkerError and posts no callback
        before_cb = len(mock_services.callbacks)
        mock_services.segment_status = 503
        cmd_fail = _segment_command()
        cmd_fail["resUrl"] = "/internal/camera-upload/tok-seg-3"
        with pytest.raises(WorkerError):
            await worker.handle(cmd_fail)
        assert len(mock_services.callbacks) == before_cb
        assert worker.status()["person_reid"]["segment_failures"] == 1
    finally:
        await worker.stop()


def test_segment_video_validation_rejections(mock_services, tmp_path):
    worker = JobProcessor(_worker_cfg(mock_services.origin, continuous=True), tmp_path,
                          camera_registry=_Registry())
    # Wrong payload keys
    cmd = _segment_command()
    cmd["payload"]["extra"] = 1
    with pytest.raises(WorkerError):
        worker._normalize(cmd)
    # includeReidEmbedding must be True
    with pytest.raises(WorkerError):
        worker._normalize(_segment_command(includeReidEmbedding=False))
    # Bad callback route
    cmd = _segment_command()
    cmd["resUrl"] = "/internal/aiprocessors/embeddings/not-upload"
    with pytest.raises(WorkerError):
        worker._normalize(cmd)
    # Camera mismatch
    cmd = _segment_command()
    cmd["payload"]["cameraId"] = "other-camera"
    with pytest.raises(WorkerError):
        worker._normalize(cmd)
    # Timestamp outside export interval
    with pytest.raises(WorkerError):
        worker._normalize(_segment_command(timestamp=10000, videoUrl=(
            f"/internal/aiprocessors/video/export?camera={CAMERA}&channel=0"
            "&type=rotating&start=1000&end=5000&mute=true&format=ubv&createEvent=false"
        )))
    # Span > 30s
    with pytest.raises(WorkerError):
        worker._normalize(_segment_command(timestamp=20000, videoUrl=(
            f"/internal/aiprocessors/video/export?camera={CAMERA}&channel=0"
            "&type=rotating&start=0&end=35000&mute=true&format=ubv&createEvent=false"
        )))
    # UBV without request_mp4_exports rejected
    no_mp4 = JobProcessor(
        _worker_cfg(mock_services.origin, request_mp4_exports=False, continuous=True),
        tmp_path / "nomp4",
        camera_registry=_Registry(),
    )
    with pytest.raises(WorkerError):
        no_mp4._normalize(_segment_command())
    # Missing person_reid config rejected
    no_reid = JobProcessor(
        _worker_cfg(mock_services.origin, with_reid=False, continuous=True),
        tmp_path / "noreid",
        camera_registry=_Registry(),
    )
    with pytest.raises(WorkerError):
        no_reid._normalize(_segment_command())
