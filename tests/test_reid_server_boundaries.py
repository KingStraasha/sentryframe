"""Boundary and concurrency regression tests for the standalone ReID server."""

from __future__ import annotations

import asyncio
import gzip
import io
import struct
import threading
from types import SimpleNamespace

from aiohttp import FormData
from aiohttp.test_utils import TestClient, TestServer
from PIL import Image
import pytest

from aikey import reid_server


VECTOR = [0.6, 0.8] + [0.0] * (reid_server.REID_DIMENSIONS - 2)


def _make_jpeg(size=(32, 32), color=(40, 120, 200)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, format="JPEG")
    return buf.getvalue()


def _fake_jpeg_header(width: int, height: int) -> bytes:
    """Minimal synthetic JPEG header declaring arbitrary SOF0 dimensions."""
    sof0_payload = struct.pack(">BHHB", 8, height, width, 3) + b"\x01\x11\x00\x02\x11\x00\x03\x11\x00"
    return (
        b"\xff\xd8"
        b"\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00"
        + b"\xff\xc0"
        + struct.pack(">H", len(sof0_payload) + 2)
        + sof0_payload
        + b"\xff\xd9"
    )


def _form(*fields) -> FormData:
    data = FormData()
    for name, value in fields or (("image", _make_jpeg()),):
        data.add_field(
            name,
            value,
            filename="fixture.jpg" if isinstance(value, (bytes, bytearray)) else None,
            content_type="image/jpeg" if isinstance(value, (bytes, bytearray)) else None,
        )
    return data


class _FakeModels:
    def __init__(self, reidentify_fn=None, segment_fn=None):
        self.reid = object()
        self.segmenter = object()
        self._reidentify_fn = reidentify_fn or (lambda _jpeg: list(VECTOR))
        self._segment_fn = segment_fn or (lambda _jpeg: [])

    def reidentify(self, jpeg: bytes) -> list[float]:
        return self._reidentify_fn(jpeg)

    def segment(self, jpeg: bytes) -> list[dict]:
        return self._segment_fn(jpeg)


# --- max_pending validation & admission saturation ---------------------------


@pytest.mark.parametrize("bad", [0, -1, True, False, 1.5, "2"])
def test_build_app_rejects_invalid_max_pending(bad):
    with pytest.raises(ValueError):
        reid_server.build_app(_FakeModels(), max_pending=bad)


async def test_admission_saturation_returns_503_before_parsing_and_recovers(monkeypatch):
    entered = threading.Event()
    release = threading.Event()
    read_calls = 0
    real_read_image = reid_server.read_image

    async def spy_read_image(request):
        nonlocal read_calls
        read_calls += 1
        return await real_read_image(request)

    def blocking_reid(_jpeg):
        entered.set()
        release.wait(timeout=5)
        return list(VECTOR)

    monkeypatch.setattr(reid_server, "read_image", spy_read_image)
    app = reid_server.build_app(_FakeModels(reidentify_fn=blocking_reid), max_pending=1)
    async with TestClient(TestServer(app)) as client:
        first = asyncio.create_task(client.post("/v1/reid", data=_form()))
        try:
            await asyncio.to_thread(entered.wait, 2)
            second = await client.post("/v1/segment", data=_form())
            assert second.status == 503
            assert await second.json() == {"error": "server_busy"}
            # Second request was rejected synchronously before read_image() ran.
            assert read_calls == 1
        finally:
            release.set()
        first_resp = await asyncio.wait_for(first, timeout=5)
        assert first_resp.status == 200
        assert (await first_resp.json())["dim"] == reid_server.REID_DIMENSIONS

        # Slot is released after the first request finishes.
        third = await client.post("/v1/reid", data=_form())
        assert third.status == 200


# --- cancellation ownership --------------------------------------------------


async def test_cancellation_holds_lock_and_slot_until_thread_finishes():
    entered = threading.Event()
    release = threading.Event()
    active = 0
    max_active = 0
    state_lock = threading.Lock()
    calls = 0

    def tracked_reid(_jpeg):
        nonlocal active, max_active, calls
        with state_lock:
            calls += 1
            active += 1
            max_active = max(max_active, active)
            first_call = calls == 1
        try:
            if first_call:
                entered.set()
                release.wait(timeout=5)
            return list(VECTOR)
        finally:
            with state_lock:
                active -= 1

    app = reid_server.build_app(_FakeModels(reidentify_fn=tracked_reid), max_pending=1)
    async with TestClient(TestServer(app)) as client:
        waiter = asyncio.create_task(client.post("/v1/reid", data=_form()))
        await asyncio.to_thread(entered.wait, 2)

        waiter.cancel()
        with pytest.raises(asyncio.CancelledError):
            await waiter

        # While the detached worker thread is still running, slot and lock stay held.
        busy_resp = await client.post("/v1/reid", data=_form())
        assert busy_resp.status == 503
        assert await busy_resp.json() == {"error": "server_busy"}
        assert max_active == 1

        release.set()
        # Poll briefly for the detached task's done-callback to release the slot.
        for _ in range(50):
            after = await client.post("/v1/reid", data=_form())
            if after.status == 200:
                break
            assert after.status == 503
            await asyncio.sleep(0.02)
        else:
            pytest.fail("admission slot was not released after owned inference finished")
        assert max_active == 1


# --- JPEG header/dimension validation ----------------------------------------


@pytest.mark.parametrize(
    "payload",
    [
        _fake_jpeg_header(20000, 20000),  # decompression bomb / exceeds pixels & side
        _fake_jpeg_header(9000, 100),     # side > 8192
        _fake_jpeg_header(7000, 7000),    # 49M > 40M pixels
        b"\xff\xd8\xff\xe0corrupt-jpeg-bytes",
        b"not-a-jpeg",
    ],
)
def test_open_jpeg_rejects_oversized_and_corrupt_inputs(payload):
    with pytest.raises(reid_server.InputError):
        reid_server._open_jpeg(payload)


def test_models_reject_oversized_jpeg_before_model_invocation():
    called = []

    def compiled_fail(_inputs):
        called.append(True)
        raise AssertionError("compiled model must not be called for invalid JPEG")

    fake_models = reid_server.Models.__new__(reid_server.Models)
    fake_models.reid = compiled_fail
    fake_models.reid_input = "input"
    fake_models.reid_w = 128
    fake_models.reid_h = 256
    fake_models.segmenter = compiled_fail
    fake_models.segmenter_input = "input"
    fake_models.seg_w = reid_server.SEGMENT_INPUT_W
    fake_models.seg_h = reid_server.SEGMENT_INPUT_H

    oversized = _fake_jpeg_header(20000, 20000)
    with pytest.raises(reid_server.InputError):
        fake_models.reidentify(oversized)
    with pytest.raises(reid_server.InputError):
        fake_models.segment(oversized)
    assert called == []


async def test_handler_maps_input_error_to_400_invalid_input():
    def bad_reid(jpeg):
        reid_server._open_jpeg(jpeg)
        raise AssertionError("unreachable")

    app = reid_server.build_app(_FakeModels(reidentify_fn=bad_reid))
    async with TestClient(TestServer(app)) as client:
        resp = await client.post("/v1/reid", data=_form(("image", _fake_jpeg_header(20000, 20000))))
        assert resp.status == 400
        assert await resp.json() == {"error": "invalid_input"}


# --- multipart & Content-Length bounds ---------------------------------------


@pytest.mark.parametrize(
    "fields",
    [
        (("image", _make_jpeg()), ("image", _make_jpeg())),
        (("image", _make_jpeg()), ("extra", "ignored")),
        (("image", _make_jpeg()), ("extra", "x" * 200_000)),
        (("extra", "x" * 200_000), ("image", _make_jpeg())),
    ],
)
async def test_unexpected_duplicate_or_large_non_image_part_rejected_without_inference(fields):
    called = []
    app = reid_server.build_app(_FakeModels(reidentify_fn=lambda _j: (called.append(1) or list(VECTOR))))
    async with TestClient(TestServer(app)) as client:
        resp = await client.post("/v1/reid", data=_form(*fields))
        assert resp.status == 400
        assert await resp.json() == {"error": "invalid_request"}
        assert called == []


@pytest.mark.parametrize(
    "header_line",
    [
        b"Content-Transfer-Encoding: base64",
        b"Content-Encoding: gzip",
    ],
)
async def test_unsupported_part_encodings_rejected(header_line):
    called = []
    app = reid_server.build_app(_FakeModels(reidentify_fn=lambda _j: (called.append(1) or list(VECTOR))))

    async def body():
        yield (
            b'--b\r\nContent-Disposition: form-data; name="image"; filename="f.jpg"\r\n'
            + header_line
            + b"\r\n\r\n"
        )
        yield _make_jpeg()
        yield b"\r\n--b--\r\n"

    async with TestClient(TestServer(app)) as client:
        resp = await client.post(
            "/v1/reid",
            data=body(),
            headers={"Content-Type": "multipart/form-data; boundary=b"},
        )
        assert resp.status == 400
        assert await resp.json() == {"error": "invalid_request"}
        assert called == []


async def test_read_image_rejects_oversized_content_length_and_non_multipart():
    oversized_req = SimpleNamespace(
        content_length=reid_server._MAX_REQUEST_BYTES + 1,
        content_type="multipart/form-data",
    )
    with pytest.raises(reid_server.InputError):
        await reid_server.read_image(oversized_req)

    json_req = SimpleNamespace(
        content_length=10,
        content_type="application/json",
    )
    with pytest.raises(reid_server.InputError):
        await reid_server.read_image(json_req)


async def test_streaming_oversized_image_rejected_without_inference(monkeypatch):
    monkeypatch.setattr(reid_server, "_MAX_IMAGE_BYTES", 512)
    called = []
    app = reid_server.build_app(_FakeModels(reidentify_fn=lambda _j: (called.append(1) or list(VECTOR))))

    async def body():
        yield b'--b\r\nContent-Disposition: form-data; name="image"; filename="f.jpg"\r\n\r\n'
        yield b"\xff\xd8\xff" + b"x" * 2048
        yield b"\r\n--b--\r\n"

    async with TestClient(TestServer(app)) as client:
        resp = await client.post(
            "/v1/reid",
            data=body(),
            headers={"Content-Type": "multipart/form-data; boundary=b"},
        )
        assert resp.status == 400
        assert await resp.json() == {"error": "invalid_request"}
        assert called == []


@pytest.mark.parametrize("route", ["/v1/reid", "/v1/segment"])
async def test_image_upload_requires_a_fixed_uncompressed_length(route):
    app = reid_server.build_app(_FakeModels())
    headers = {"Content-Type": "multipart/form-data; boundary=b"}
    body = (
        b'--b\r\nContent-Disposition: form-data; name="image"; filename="f.jpg"\r\n\r\n'
        + _make_jpeg()
        + b"\r\n--b--\r\n"
    )

    async def stream():
        yield body

    async with TestClient(TestServer(app)) as client:
        for response in (
            await client.post(route, data=stream(), headers=headers),
            await client.post(
                route, data=gzip.compress(body), headers={**headers, "Content-Encoding": "gzip"}
            ),
        ):
            assert response.status == 400
            assert await response.json() == {"error": "invalid_request"}
        response = await client.post(route, data=_form())
        assert response.status == 200


# --- bind host policy --------------------------------------------------------


@pytest.mark.parametrize(
    "host,allow_private,expected",
    [
        ("127.0.0.1", False, True),
        ("::1", False, True),
        ("localhost", False, True),
        ("LOCALHOST", False, True),
        ("10.0.0.5", False, False),
        ("10.0.0.5", True, True),
        ("172.16.1.2", False, False),
        ("172.16.1.2", True, True),
        ("192.168.1.10", False, False),
        ("192.168.1.10", True, True),
        ("100.64.0.1", False, False),
        ("100.64.0.1", True, True),
        ("fd00::1", False, False),
        ("fd00::1", True, True),
        ("0.0.0.0", False, False),
        ("0.0.0.0", True, False),
        ("::", False, False),
        ("::", True, False),
        ("8.8.8.8", True, False),
        ("example.com", True, False),
        ("", True, False),
    ],
)
def test_bind_host_allowed_policy(host, allow_private, expected):
    assert reid_server._bind_host_allowed(host, allow_private=allow_private) is expected


def test_main_rejects_non_loopback_without_opt_in_and_wildcard_always(monkeypatch):
    def fail_models(*_args, **_kwargs):
        raise AssertionError("Models must not be constructed for disallowed host")

    monkeypatch.setattr(reid_server, "Models", fail_models)
    with pytest.raises(SystemExit) as exc_private:
        reid_server.main(["--models", "/nonexistent", "--host", "192.168.1.10"])
    assert exc_private.value.code == 2

    with pytest.raises(SystemExit) as exc_wildcard:
        reid_server.main([
            "--models", "/nonexistent", "--host", "0.0.0.0", "--allow-private-network"
        ])
    assert exc_wildcard.value.code == 2
