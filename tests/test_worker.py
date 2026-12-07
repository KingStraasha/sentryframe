"""Local HTTP integration fixtures. No controller or model is contacted."""

import asyncio
import base64
import hashlib
import json
import math
import shutil
import ssl

from urllib.parse import parse_qsl

from aiohttp import web
import pytest
import pytest_asyncio

from aikey.worker import JobProcessor, WorkerError, _mp4_export_interval


PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aWioAAAAASUVORK5CYII="
)
DESCRIPTION = "Synthetic local test response. No production footage was analyzed."


class LocalServices:
    def __init__(self):
        self.requests = []
        self.embedding_requests = []
        self.callbacks = []
        self.media_requests = []
        self.video_queries = []
        self.media = PNG
        self.media_status = 200
        self.truncate = False
        self.model_status = 200
        self.callback_status = 200
        self.model_metadata = {}
        self.model_content = DESCRIPTION
        self.finish_reason = "stop"
        self.redirect = None
        self.entered = asyncio.Event()
        self.release = asyncio.Event()
        self.release.set()
        self.video = b"unsupported UBV fixture"
        self.video_responder = None

    async def image(self, request):
        self.media_requests.append(dict(request.headers))
        if self.redirect:
            raise web.HTTPFound(self.redirect)
        return web.Response(status=self.media_status, body=self.media, content_type="image/png")

    async def video_handler(self, request):
        self.media_requests.append(dict(request.headers))
        self.video_queries.append(request.query_string)
        if self.video_responder is not None:
            return await self.video_responder(request)
        return web.Response(body=self.video, content_type="video/mp4", headers={"x-start-timestamp": "1000"})

    async def model(self, request):
        self.requests.append(await request.json())
        self.entered.set()
        await self.release.wait()
        if self.truncate == "before_headers":
            request.transport.close()
            return web.Response()
        if self.truncate:
            response = web.StreamResponse(headers={"Content-Length": "500"})
            await response.prepare(request)
            await response.write(b'{"choices":[')
            request.transport.close()
            return response
        return web.json_response({**self.model_metadata, "choices": [{"finish_reason": self.finish_reason,
                                              "message": {"content": self.model_content}}]},
                                 status=self.model_status)

    async def embeddings(self, request):
        self.embedding_requests.append(await request.json())
        return web.json_response({"data": [{"index": 0, "embedding": [1.0] + [0.0] * 383}]})

    async def callback(self, request):
        if request.content_type == "multipart/form-data":
            reader = await request.multipart()
            part = await reader.next()
            data = {"name": part.name, "filename": part.filename,
                    "content_type": part.headers["Content-Type"],
                    "payload": json.loads(await part.read()), "extra": await reader.next()}
        else:
            data = await request.json()
        self.callbacks.append({"path": request.path, "payload": data, "headers": dict(request.headers)})
        if self.redirect:
            raise web.HTTPFound(self.redirect)
        return web.json_response({"received": True}, status=self.callback_status)


@pytest_asyncio.fixture
async def services():
    services = LocalServices()
    app = web.Application()
    app.router.add_get("/internal/aiprocessors/image/{image}", services.image)
    app.router.add_get("/internal/aiprocessors/snapshot/generate", services.image)
    # A reachable fake endpoint must not bypass the retired-route admission guard.
    app.router.add_get("/internal/aiprocessors/snapshot/export-from-camera", services.image)
    app.router.add_get("/internal/aiprocessors/video/export", services.video_handler)
    app.router.add_post("/v1/chat/completions", services.model)
    app.router.add_post("/v1/embeddings", services.embeddings)
    app.router.add_post("/internal/aiprocessors/descriptions/{task}", services.callback)
    app.router.add_post("/internal/aiprocessors/recognize-anything", services.callback)
    app.router.add_post("/internal/camera-upload/{token}", services.callback)
    runner = web.AppRunner(app, shutdown_timeout=1)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    services.origin = f"http://127.0.0.1:{site._server.sockets[0].getsockname()[1]}"
    try:
        yield services
    finally:
        services.release.set()
        await runner.cleanup()


def configuration(services):
    return {"runtime": {"mode": "lab"}, "controller_origins": [services.origin],
            "device": {"mac": "02:00:00:00:00:99"},
            "inference": {"base_url": services.origin + "/v1", "model": "synthetic-test-only"},
            "worker": {"max_queue": 2, "max_concurrency": 1, "timeout_s": 5,
                       "legacy_profile": "protect-7.2.105"}}


@pytest.fixture
def forbidden_video_decoder(tmp_path, monkeypatch):
    """Invalid media must be rejected before any decoder is launched."""
    decoder = tmp_path / "decoder-must-not-run"
    decoder.write_text("Synthetic placeholder, not an executable.\n")

    async def refuse_execution(*args, **kwargs):
        raise AssertionError("Decoder must not run for unsupported media")

    monkeypatch.setattr(asyncio, "create_subprocess_exec", refuse_execution)
    return str(decoder)


def command(task="task-1"):
    return {"targetUri": ":7968/describe", "timeoutMs": 5000,
            "resUrl": f"/internal/aiprocessors/descriptions/{task}",
            "payload": {"camera": "camera-fixture", "event": "event-fixture", "pass": "initial",
                        "images": [{"reqUrl": "/internal/aiprocessors/image/image-fixture"}]}}


@pytest.mark.asyncio
async def test_real_http_media_model_callback_and_persistent_dedup(services, tmp_path):
    config = configuration(services)
    processor = JobProcessor(config, tmp_path)
    try:
        assert processor.status()["last_caption_model"] == {"observation": "not_observed", "model": None}
        services.model_metadata = {"model": "fixture/served-v2:quant"}
        result = await processor.handle(command())
        assert processor.status()["last_caption_model"] == {
            "observation": "reported", "model": "fixture/served-v2:quant"}
        assert result["callback"] == "http_accepted"
        assert services.callbacks[0]["path"].endswith("/task-1")
        assert services.callbacks[0]["payload"] == {
            "camera": "camera-fixture", "event": "event-fixture", "pass": "initial",
            "description": DESCRIPTION, "model": "synthetic-test-only"}
        sent_image = services.requests[0]["messages"][0]["content"][1]["image_url"]["url"]
        assert sent_image == "data:image/png;base64," + base64.b64encode(PNG).decode()
        assert services.requests[0]["model"] == "synthetic-test-only"
        assert services.media_requests[0]["x-ident"] == "020000000099"
        assert services.callbacks[0]["headers"]["x-type"] == "UP-AI-KEY"
        assert (await processor.submit(command()))["duplicate"] is True
    finally:
        await processor.stop()
    restarted = JobProcessor(config, tmp_path)
    try:
        assert await restarted.handle(command()) == result
        assert restarted.status()["last_caption_model"]["observation"] == "not_observed"
        assert len(services.requests) == len(services.callbacks) == 1
        changed = command()
        changed["payload"]["event"] = "different-event"
        with pytest.raises(WorkerError, match="different input"):
            await restarted.submit(changed)
    finally:
        await restarted.stop()


async def test_last_caption_tracks_finish_order_even_when_callback_fails(services, tmp_path, monkeypatch):
    config = configuration(services)
    config["worker"]["max_concurrency"] = 2
    processor = JobProcessor(config, tmp_path)
    waiting, release = asyncio.Event(), asyncio.Event()
    post = processor._post_callback

    async def hold_first(job, *args, **kwargs):
        if job.callback.endswith("/task-A"):
            waiting.set()
            await release.wait()
        return await post(job, *args, **kwargs)

    monkeypatch.setattr(processor, "_post_callback", hold_first)
    services.model_metadata = {"model": "model-A"}
    first = asyncio.create_task(processor.handle(command("task-A")))
    try:
        await asyncio.wait_for(waiting.wait(), 2)
        services.model_metadata = {"model": "model-B"}
        await processor.handle(command("task-B"))
        assert processor.status()["last_caption_model"] == {"observation": "reported", "model": "model-B"}
        services.callback_status = 503
        release.set()
        with pytest.raises(WorkerError):
            await first
        assert processor.status()["last_caption_model"] == {"observation": "reported", "model": "model-A"}
    finally:
        release.set()
        await asyncio.gather(first, return_exceptions=True)
        await processor.stop()


async def test_player_summary_preserves_caption_model(services, tmp_path, monkeypatch):
    async def frame(*args, **kwargs):
        return PNG

    processor = JobProcessor(configuration(services), tmp_path)
    monkeypatch.setattr(processor, "_video_frame", frame)
    try:
        services.model_metadata = {"model": "captioner"}
        await processor.handle(command())
        services.model_metadata = {"model": "player-only"}
        await processor.handle({"targetUri": ":7968/on_demand_inference",
                                "resUrl": "/internal/camera-upload/player-fixture",
                                "payload": {"cameraId": "c", "eventId": "e", "timestamp": 1000,
                                            "videoUrl": "/internal/aiprocessors/video/export?start=1000"}})
        assert services.callbacks[-1]["payload"] == {"description": DESCRIPTION}
        assert processor.status()["last_caption_model"] == {"observation": "reported", "model": "captioner"}
    finally:
        await processor.stop()


async def test_synthetic_comparison_cannot_replace_worker_observation(services, tmp_path):
    from aikey.provider_probe import compare_caption_reply
    from aikey.providers import VisionProvider

    config = configuration(services)
    processor = JobProcessor(config, tmp_path)
    try:
        services.model_metadata = {"model": "worker-reply"}
        await processor.handle(command())
        services.model_metadata = {"model": "probe-only"}
        probe = VisionProvider(config["inference"], lab=True)
        _, reported, _ = await compare_caption_reply(probe, PNG)
        assert reported == "probe-only"
        assert processor.status()["last_caption_model"] == {
            "observation": "reported", "model": "worker-reply"}
    finally:
        await processor.stop()


@pytest.mark.parametrize("replacement", [{}, {"model": "a" * 201}, {"model": {"secret": 1}},
                                       {"model": "https://private.example"}, {"model": "key-fixture"},
                                       {"model": "incomplete-response"}])
async def test_last_caption_without_usable_report_replaces_previous_job(services, tmp_path, replacement):
    config = configuration(services)
    config["inference"]["api_key"] = "key-fixture"
    processor = JobProcessor(config, tmp_path)
    try:
        services.model_metadata = {"model": "served"}
        await processor.handle(command())
        assert processor.status()["last_caption_model"]["model"] == "served"
        services.model_metadata = replacement
        if replacement.get("model") == "incomplete-response":
            services.finish_reason = "length"
            with pytest.raises(WorkerError):
                await processor.handle(command("task-2"))
        else:
            await processor.handle(command("task-2"))
        assert processor.status()["last_caption_model"] == {"observation": "unavailable", "model": None}
    finally:
        await processor.stop()


@pytest.mark.asyncio
async def test_submit_returns_before_inference_and_queue_is_bounded(services, tmp_path):
    services.release.clear()
    config = configuration(services)
    config["worker"]["max_queue"] = 1
    processor = JobProcessor(config, tmp_path)
    try:
        admission = await asyncio.wait_for(processor.submit(command()), timeout=0.3)
        await asyncio.wait_for(services.entered.wait(), timeout=1)
        assert admission["accepted"] is True
        assert (await processor.submit(command()))["duplicate"] is True
        await processor.submit(command("task-2"))
        with pytest.raises(WorkerError, match="queue is full"):
            await processor.submit(command("task-3"))
        assert services.callbacks == []
        services.release.set()
        await processor.wait_for_idle()
        assert processor.get_status(admission["jobId"])["state"] == "completed"
        assert len(services.requests) == len(services.callbacks) == 2
    finally:
        services.release.set()
        await processor.stop()


@pytest.mark.asyncio
@pytest.mark.parametrize("change", [
    lambda c, s: c.update(resUrl="http://localhost:1/internal/aiprocessors/descriptions/t"),
    lambda c, s: c.update(resUrl=s.origin + "/api/settings"),
    lambda c, s: c["payload"]["images"][0].update(reqUrl="https://untrusted.invalid/image"),
    lambda c, s: c["payload"]["images"][0].update(reqUrl=s.origin + "/api/keys"),
    lambda c, s: c["payload"]["images"][0].update(reqUrl=s.origin + "/internal/aiprocessors/image/%2e%2e"),
    lambda c, s: c.update(targetUri=":22/arbitrary-command"),
])
async def test_untrusted_origins_and_unsupported_paths_rejected_before_io(services, tmp_path, change):
    processor = JobProcessor(configuration(services), tmp_path)
    try:
        request = command()
        change(request, services)
        with pytest.raises(WorkerError):
            await processor.submit(request)
        assert services.requests == services.callbacks == services.media_requests == []
    finally:
        await processor.stop()


@pytest.mark.asyncio
@pytest.mark.parametrize("absolute", [False, True])
async def test_retired_snapshot_alias_rejected_before_media_model_or_callback(
        services, tmp_path, absolute):
    processor = JobProcessor(configuration(services), tmp_path)
    try:
        request = command()
        path = "/internal/aiprocessors/snapshot/export-from-camera?camera=synthetic"
        request["payload"]["images"][0]["reqUrl"] = (services.origin if absolute else "") + path
        with pytest.raises(WorkerError, match="Unsupported controller media path"):
            await processor.submit(request)
        assert services.requests == services.callbacks == services.media_requests == []
    finally:
        await processor.stop()


@pytest.mark.asyncio
@pytest.mark.parametrize("absolute", [False, True])
async def test_supported_snapshot_generate_still_completes_local_pipeline(
        services, tmp_path, absolute):
    processor = JobProcessor(configuration(services), tmp_path)
    try:
        request = command()
        path = "/internal/aiprocessors/snapshot/generate?camera=synthetic"
        request["payload"]["images"][0]["reqUrl"] = (services.origin if absolute else "") + path
        result = await processor.handle(request)
        assert result["callback"] == "http_accepted"
        assert len(services.media_requests) == len(services.requests) == len(services.callbacks) == 1
        assert services.callbacks[0]["payload"]["description"] == DESCRIPTION
    finally:
        await processor.stop()


@pytest.mark.asyncio
async def test_redirect_is_never_followed(services, tmp_path):
    services.redirect = services.origin + "/api/private"
    processor = JobProcessor(configuration(services), tmp_path)
    try:
        with pytest.raises(WorkerError, match="HTTP 302"):
            await processor.handle(command())
        assert services.requests == services.callbacks == []
        assert len(services.media_requests) == 1
    finally:
        await processor.stop()


@pytest.mark.asyncio
async def test_media_byte_limit_prevents_inference(services, tmp_path):
    services.media = PNG + b"x" * 1000
    config = configuration(services)
    config["worker"]["max_media_bytes"] = 100
    processor = JobProcessor(config, tmp_path)
    try:
        with pytest.raises(WorkerError, match="byte limit"):
            await processor.handle(command())
        assert services.requests == services.callbacks == []
    finally:
        await processor.stop()


@pytest.mark.asyncio
@pytest.mark.parametrize("invalid", ["empty", "length", "http_error"])
async def test_model_failures_do_not_fabricate_or_callback(services, tmp_path, invalid):
    if invalid == "empty":
        services.model_content = ""
    elif invalid == "length":
        services.finish_reason = "length"
    else:
        services.model_status = 503
    processor = JobProcessor(configuration(services), tmp_path)
    try:
        with pytest.raises(WorkerError, match="Inference"):
            await processor.handle(command())
        assert services.callbacks == []
    finally:
        await processor.stop()


@pytest.mark.asyncio
async def test_deadline_prevents_late_callback(services, tmp_path):
    services.release.clear()
    processor = JobProcessor(configuration(services), tmp_path)
    request = command()
    request["timeoutMs"] = 100
    try:
        with pytest.raises(WorkerError, match="timed out"):
            await processor.handle(request)
        services.release.set()
        await processor.wait_for_idle()
        assert services.callbacks == []
    finally:
        services.release.set()
        await processor.stop()


@pytest.mark.asyncio
async def test_uncertain_callback_is_not_replayed_after_restart(services, tmp_path):
    services.callback_status = 500
    config = configuration(services)
    processor = JobProcessor(config, tmp_path)
    try:
        with pytest.raises(WorkerError, match="callback returned HTTP 500"):
            await processor.handle(command())
        assert len(services.callbacks) == 1
    finally:
        await processor.stop()
    services.callback_status = 200
    restarted = JobProcessor(config, tmp_path)
    try:
        with pytest.raises(WorkerError, match="uncertain"):
            await restarted.handle(command())
        assert len(services.callbacks) == len(services.requests) == 1
    finally:
        await restarted.stop()


@pytest.mark.asyncio
@pytest.mark.parametrize("profile", ["key-2.2.8", "protect-7.2.105"])
async def test_explicit_legacy_multipart_profiles(services, tmp_path, profile):
    config = configuration(services)
    config["worker"]["legacy_profile"] = profile
    request = command()
    request["resUrl"] = "/internal/aiprocessors/recognize-anything"
    processor = JobProcessor(config, tmp_path)
    try:
        await processor.handle(request)
        received = services.callbacks[0]["payload"]
        assert received["name"] == "ram"
        assert received["content_type"] == "application/json"
        assert received["extra"] is None
        expected = {"eventId": "event-fixture", "status": "success", "description": DESCRIPTION}
        if profile == "protect-7.2.105":
            expected["cameraId"] = "camera-fixture"
        assert received["payload"] == expected
    finally:
        await processor.stop()


@pytest.mark.asyncio
async def test_callback_disabled_is_explicit_and_does_not_write_controller(services, tmp_path):
    config = configuration(services)
    config["worker"]["callback_mode"] = "disabled"
    processor = JobProcessor(config, tmp_path)
    try:
        result = await processor.handle(command())
        assert result["callback"] == "disabled"
        assert result["result"]["description"] == DESCRIPTION
        assert services.callbacks == []
    finally:
        await processor.stop()


@pytest.mark.asyncio
async def test_stop_cancels_queued_and_running_work_without_callback(services, tmp_path):
    services.release.clear()
    processor = JobProcessor(configuration(services), tmp_path)
    await processor.submit(command())
    await asyncio.wait_for(services.entered.wait(), timeout=1)
    await processor.submit(command("task-2"))
    await processor.stop()
    services.release.set()
    await asyncio.wait_for(processor.wait_for_idle(), timeout=1)
    assert services.callbacks == []


@pytest.mark.asyncio
async def test_ubv_rejected_without_vendor_program_execution(
        services, tmp_path, forbidden_video_decoder):
    config = configuration(services)
    config["worker"]["ffmpeg_path"] = forbidden_video_decoder
    request = command()
    request["payload"].pop("images")
    request["payload"]["videos"] = [{"reqUrl": "/internal/aiprocessors/video/export?start=1000"}]
    processor = JobProcessor(config, tmp_path)
    try:
        with pytest.raises(WorkerError, match="UBV"):
            await processor.handle(request)
        assert services.requests == services.callbacks == []
    finally:
        await processor.stop()


@pytest.mark.asyncio
async def test_on_demand_failure_callback_is_explicit_and_not_replayed(
        services, tmp_path, forbidden_video_decoder):
    config = configuration(services)
    config["worker"]["ffmpeg_path"] = forbidden_video_decoder
    request = {"targetUri": ":7968/on_demand_inference", "resUrl": "/internal/camera-upload/failure",
               "payload": {"cameraId": "c", "eventId": "e", "timestamp": 1000,
                           "videoUrl": "/internal/aiprocessors/video/export?start=1000"}}
    processor = JobProcessor(config, tmp_path)
    try:
        with pytest.raises(WorkerError, match="UBV"):
            await processor.handle(request)
        assert set(services.callbacks[0]["payload"]) == {"error"}
        assert "UBV" in services.callbacks[0]["payload"]["error"]
        with pytest.raises(WorkerError, match="UBV"):
            await processor.handle(request)
        assert len(services.callbacks) == 1
        assert services.requests == []
    finally:
        await processor.stop()


@pytest.mark.asyncio
async def test_real_ffmpeg_on_demand_frame_and_exact_callback(services, tmp_path):
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        pytest.skip("Real ffmpeg executable unavailable")
    video_path = tmp_path / "synthetic.mp4"
    process = await asyncio.create_subprocess_exec(ffmpeg, "-hide_banner", "-loglevel", "error",
        "-f", "lavfi", "-i", "color=c=blue:s=32x32:r=2:d=1", "-c:v", "mpeg4", "-y", str(video_path))
    assert await process.wait() == 0
    services.video = video_path.read_bytes()
    config = configuration(services)
    config["worker"]["ffmpeg_path"] = ffmpeg
    config["worker"]["request_mp4_exports"] = True
    request = {"targetUri": ":7968/on_demand_inference", "timeoutMs": 5000,
               "resUrl": "/internal/camera-upload/synthetic-token",
               "payload": {"cameraId": "camera-fixture", "eventId": "event-fixture", "timestamp": 1000,
                           "videoUrl": "/internal/aiprocessors/video/export?camera=camera-fixture&start=1000&end=2000&format=ubv&event=event-fixture"}}
    processor = JobProcessor(config, tmp_path)
    try:
        await processor.handle(request)
        assert services.callbacks[0]["payload"] == {"description": DESCRIPTION}
        image_url = services.requests[0]["messages"][0]["content"][1]["image_url"]["url"]
        assert image_url.startswith("data:image/jpeg;base64,")
        assert services.video_queries == ["camera=camera-fixture&start=1000&end=2000&format=mp4&event=event-fixture"]
        assert not list((tmp_path / "worker-jobs").glob("aikey-video-*"))
    finally:
        await processor.stop()


@pytest.mark.asyncio
@pytest.mark.parametrize("video_url", [
    "/internal/aiprocessors/video/export?start=1000&end=2000&format=ubv&token=signed",
    "/internal/aiprocessors/video/export?start=1000&end=2000&format=ubv&format=ubv",
    "/internal/aiprocessors/video/export?start=2000&end=1000&format=ubv",
    "/internal/aiprocessors/video/export?start=0&end=999999999&format=ubv",
    "/internal/video/export?start=1000&end=2000&format=ubv",
])
async def test_mp4_adaptation_rejects_signed_ambiguous_or_unverified_urls(services, tmp_path, video_url):
    config = configuration(services)
    config["worker"]["request_mp4_exports"] = True
    processor = JobProcessor(config, tmp_path)
    request = {"targetUri": ":7968/on_demand_inference", "resUrl": "/internal/camera-upload/token",
               "payload": {"cameraId": "c", "eventId": "e", "timestamp": 1000, "videoUrl": video_url}}
    try:
        with pytest.raises(WorkerError, match="MP4 adaptation"):
            await processor.submit(request)
        assert services.media_requests == services.callbacks == []
    finally:
        await processor.stop()


def test_requires_explicit_inference_and_verified_tls(services, tmp_path):
    config = configuration(services)
    config["inference"].pop("model")
    with pytest.raises(WorkerError, match="inference.model"):
        JobProcessor(config, tmp_path)
    config = configuration(services)
    config["inference"]["base_url"] = "https://unconfigured-model.invalid/v1"
    with pytest.raises(WorkerError, match="Remote inference"):
        JobProcessor(config, tmp_path)
    context = ssl._create_unverified_context()
    with pytest.raises(WorkerError, match="verify certificates"):
        JobProcessor(configuration(services), tmp_path, context)


def test_plain_controller_http_requires_explicit_lab(services, tmp_path):
    config = configuration(services)
    config["runtime"]["mode"] = "device"
    with pytest.raises(WorkerError, match="Controller HTTP"):
        JobProcessor(config, tmp_path)


@pytest.mark.asyncio
async def test_missing_embeddings_fails_explicitly_when_requested(services, tmp_path):
    config = configuration(services)
    config["worker"]["description_embeddings"] = True
    config["embeddings"] = {"backend": "disabled"}
    processor = JobProcessor(config, tmp_path)
    try:
        with pytest.raises(WorkerError, match="embedding backend"):
            await processor.handle(command())
        assert services.callbacks == []
    finally:
        await processor.stop()


@pytest.mark.asyncio
async def test_real_embedding_http_is_used_for_optional_description_vector(services, tmp_path):
    config = configuration(services)
    config["worker"]["description_embeddings"] = True
    config["embeddings"] = {"backend": "http", "base_url": services.origin + "/v1",
                            "model": "intfloat/multilingual-e5-small"}
    processor = JobProcessor(config, tmp_path)
    try:
        await processor.handle(command())
        assert services.embedding_requests[0]["input"] == ["passage: " + DESCRIPTION]
        vector = services.callbacks[0]["payload"]["descEmbedding"]
        assert len(vector) == 384 and math.isclose(math.hypot(*vector), 1)
    finally:
        await processor.stop()


@pytest.mark.asyncio
async def test_worker_mtls_and_pin_checked_before_controller_headers(services, tmp_path):
    from aikey.tls import ensure_identity_certificate

    controller_cert, controller_key = ensure_identity_certificate(tmp_path / "controller", "020000000001")
    client_cert, client_key = ensure_identity_certificate(tmp_path / "client", "020000000002")
    server_tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server_tls.load_cert_chain(controller_cert, controller_key)
    server_tls.load_verify_locations(cafile=client_cert)
    server_tls.verify_mode = ssl.CERT_REQUIRED
    client_tls = ssl.create_default_context(cafile=controller_cert)
    client_tls.load_cert_chain(client_cert, client_key)
    app = web.Application()
    app.router.add_get("/internal/aiprocessors/image/{image}", services.image)
    app.router.add_post("/internal/aiprocessors/descriptions/{task}", services.callback)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0, ssl_context=server_tls)
    await site.start()
    origin = f"https://127.0.0.1:{site._server.sockets[0].getsockname()[1]}"
    config = configuration(services)
    config["runtime"]["mode"] = "device"
    config["controller_origins"] = [origin]
    config["controller"] = {"expected_fingerprint": "00" * 32}
    bad = JobProcessor(config, tmp_path / "bad", client_tls)
    try:
        with pytest.raises(WorkerError, match="fingerprint mismatch"):
            await bad.handle(command())
        assert services.media_requests == services.requests == services.callbacks == []
    finally:
        await bad.stop()
    der = ssl.PEM_cert_to_DER_cert(controller_cert.read_text())
    config["controller"]["expected_fingerprint"] = hashlib.sha256(der).hexdigest()
    client_tls.check_hostname = False  # Explicit pin still precedes HTTP writes.
    good = JobProcessor(config, tmp_path / "good", client_tls)
    try:
        result = await good.handle(command())
        assert result["callback"] == "http_accepted"
        assert len(services.media_requests) == len(services.callbacks) == 1
    finally:
        await good.stop()
        await runner.cleanup()


@pytest.mark.asyncio
@pytest.mark.parametrize("truncated", [True, "before_headers", False])
async def test_replay_after_truncated_success_or_http_rejection(services, tmp_path, truncated):
    services.truncate = truncated
    services.model_status = 200 if truncated else 503
    worker = JobProcessor(configuration(services), tmp_path)
    try:
        with pytest.raises(WorkerError):
            await worker.handle(command())
        assert len(services.requests) == 1
        assert not services.callbacks
    finally:
        await worker.stop()
    services.truncate = False
    services.model_status = 200
    worker = JobProcessor(configuration(services), tmp_path)
    try:
        if truncated:
            with pytest.raises(WorkerError, match="uncertain"):
                await worker.handle(command())
            assert len(services.requests) == 1
            assert not services.callbacks
        else:
            assert (await worker.handle(command()))["callback"] == "http_accepted"
            assert len(services.requests) == 2
            assert len(services.callbacks) == 1
    finally:
        await worker.stop()


@pytest.mark.asyncio
async def test_job_deadline_with_inflight_post_does_not_authorize_replay(services, tmp_path):
    services.release.clear()
    request = {**command(), "timeoutMs": 500}
    cfg = configuration(services)
    worker = JobProcessor(cfg, tmp_path)
    try:
        with pytest.raises(WorkerError, match="timed out"):
            await worker.handle(request)
        assert services.entered.is_set() and len(services.requests) == 1
    finally:
        services.release.set()
        await worker.stop()
    restarted = JobProcessor(cfg, tmp_path)
    try:
        with pytest.raises(WorkerError, match="uncertain"):
            await restarted.handle(request)
        assert len(services.requests) == 1 and not services.callbacks
    finally:
        await restarted.stop()


@pytest.mark.asyncio
@pytest.mark.parametrize("oversized", [False, True], ids=["token-limit", "response-byte-limit"])
async def test_incomplete_success_does_not_authorize_replay(services, tmp_path, oversized):
    if oversized:
        services.model_content = "a" * (1024 * 1024)
    else:
        services.finish_reason = "length"
    worker = JobProcessor(configuration(services), tmp_path)
    try:
        with pytest.raises(WorkerError, match="byte limit" if oversized else "complete, nonempty"):
            await worker.handle(command())
    finally:
        await worker.stop()
    services.model_content = DESCRIPTION
    services.finish_reason = "stop"
    worker = JobProcessor(configuration(services), tmp_path)
    try:
        with pytest.raises(WorkerError, match="uncertain"):
            await worker.handle(command())
    finally:
        await worker.stop()
    assert len(services.requests) == 1
    assert not services.callbacks


def _recognize_command(start=1000, end=63000, moments=(1000, 10000, 50000),
                       event="event-fixture", fmt="mp4"):
    query = (f"camera=camera-fixture&event={event}&channel=0&start={start}&end={end}"
             f"&type=rotating&mute=true&format={fmt}&createEvent=false")
    return {
        "command": "recognizeKeyFrames",
        "payload": {
            "reqUrl": f"/internal/aiprocessors/video/export?{query}",
            "resUrl": "/internal/aiprocessors/recognize-anything",
            "ramType": "video",
            "camera": "camera-fixture",
            "event": event,
            "channel": 0,
            "start": start,
            "end": end,
            "type": "rotating",
            "mute": True,
            "format": fmt,
            "createEvent": False,
            "keyMoments": list(moments),
            "postVLM": True,
        },
    }


def _recognize_config(services, ffmpeg, *, max_video_bytes=100 * 1024 * 1024):
    config = configuration(services)
    config["worker"]["ffmpeg_path"] = ffmpeg
    config["worker"]["request_mp4_exports"] = True
    config["worker"]["max_video_bytes"] = max_video_bytes
    config["worker"]["test_scope"] = {
        "permit_id": "permit-adaptive-window",
        "camera_id": "camera-fixture",
        "kind": "recognizeKeyFrames",
    }
    return config


async def _synthetic_mp4(ffmpeg, path, duration_s=12):
    process = await asyncio.create_subprocess_exec(
        ffmpeg, "-hide_banner", "-loglevel", "error", "-f", "lavfi",
        "-i", f"color=c=blue:s=32x32:r=1:d={duration_s}", "-c:v", "mpeg4", "-y", str(path))
    assert await process.wait() == 0
    return path.read_bytes()


def _query_without_interval(query_string):
    return [(k, v) for k, v in parse_qsl(query_string, keep_blank_values=True)
            if k not in ("start", "end")]


def _query_interval(query_string):
    values = dict(parse_qsl(query_string, keep_blank_values=True))
    return int(values["start"]), int(values["end"])


@pytest.mark.asyncio
async def test_adaptive_media_window_narrows_over_cap_video_and_completes(services, tmp_path):
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        pytest.skip("Real ffmpeg executable unavailable")
    video = await _synthetic_mp4(ffmpeg, tmp_path / "narrowed.mp4", duration_s=32)
    cap = len(video) + 1024
    oversized = b"\x00" * (cap + 512)

    async def responder(request):
        start, end = int(request.query["start"]), int(request.query["end"])
        body = oversized if end - start > 35000 else video
        return web.Response(body=body, content_type="video/mp4",
                            headers={"x-start-timestamp": str(start)})

    services.video_responder = responder
    processor = JobProcessor(_recognize_config(services, ffmpeg, max_video_bytes=cap), tmp_path)
    try:
        result = await processor.handle(
            _recognize_command(start=1000, end=63000, moments=(1000, 10000)))
        assert result["callback"] == "http_accepted"
        assert len(services.video_queries) == 2
        first_q, second_q = services.video_queries
        assert _query_without_interval(first_q) == _query_without_interval(second_q)
        orig_start, orig_end = _query_interval(first_q)
        new_start, new_end = _query_interval(second_q)
        assert orig_start <= new_start < new_end <= orig_end
        assert (new_start, new_end) != (orig_start, orig_end)
        assert (new_start, new_end) == (1000, 32000)
        assert processor.status()["media_window"] == {
            "narrowed": 1, "exhausted": 0, "skipped_moments": 0}
    finally:
        await processor.stop()


@pytest.mark.asyncio
async def test_adaptive_media_window_exhaustion_is_bounded_and_preserves_error(
        services, tmp_path, forbidden_video_decoder):
    cap = 512
    oversized = b"\x00" * (cap + 256)

    async def responder(request):
        return web.Response(body=oversized, content_type="video/mp4",
                            headers={"x-start-timestamp": request.query["start"]})

    services.video_responder = responder
    processor = JobProcessor(
        _recognize_config(services, forbidden_video_decoder, max_video_bytes=cap), tmp_path)
    try:
        with pytest.raises(WorkerError, match="^HTTP response exceeds configured byte limit$"):
            await processor.handle(
                _recognize_command(start=1000, end=63000, moments=(1000, 10000, 50000)))
        assert len(services.video_queries) == 4  # 1 original + 3 narrowed attempts
        intervals = [_query_interval(q) for q in services.video_queries]
        orig_start, orig_end = intervals[0]
        base_other = _query_without_interval(services.video_queries[0])
        prev_span = orig_end - orig_start
        for query, (start, end) in zip(services.video_queries[1:], intervals[1:]):
            assert _query_without_interval(query) == base_other
            assert orig_start <= start < end <= orig_end
            span = end - start
            assert 5000 <= span < prev_span
            prev_span = span
        assert services.requests == services.callbacks == []
        assert processor.status()["media_window"] == {
            "narrowed": 0, "exhausted": 1, "skipped_moments": 0}
    finally:
        await processor.stop()


@pytest.mark.asyncio
async def test_adaptive_media_window_does_not_narrow_non_video_kinds(services, tmp_path):
    services.media = PNG + b"x" * 1000
    config = configuration(services)
    config["worker"]["max_media_bytes"] = 100
    processor = JobProcessor(config, tmp_path)
    try:
        with pytest.raises(WorkerError, match="^HTTP response exceeds configured byte limit$"):
            await processor.handle(command())
        assert len(services.media_requests) == 1

        # Audio kind over cap must also fail without narrowing even on an mp4 export URL.
        services.video = b"\x00" * 500
        audio_url = (services.origin
                     + "/internal/aiprocessors/video/export?camera=c&start=1000&end=63000&format=mp4")
        await processor.start()
        with pytest.raises(WorkerError, match="^HTTP response exceeds configured byte limit$"):
            await processor._fetch_adaptive(audio_url, "audio", anchors=[1000, 10000])
        assert len(services.video_queries) == 1
        assert processor.status()["media_window"] == {
            "narrowed": 0, "exhausted": 0, "skipped_moments": 0}
    finally:
        await processor.stop()


@pytest.mark.asyncio
async def test_adaptive_media_window_success_path_makes_single_request(services, tmp_path):
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        pytest.skip("Real ffmpeg executable unavailable")
    video = await _synthetic_mp4(ffmpeg, tmp_path / "fits.mp4", duration_s=12)

    async def responder(request):
        return web.Response(body=video, content_type="video/mp4",
                            headers={"x-start-timestamp": request.query["start"]})

    services.video_responder = responder
    processor = JobProcessor(_recognize_config(services, ffmpeg), tmp_path)
    try:
        result = await processor.handle(
            _recognize_command(start=1000, end=11000, moments=(1000, 5000)))
        assert result["callback"] == "http_accepted"
        assert len(services.video_queries) == 1
        assert len(services.media_requests) == 1
        assert processor.status()["media_window"] == {
            "narrowed": 0, "exhausted": 0, "skipped_moments": 0}
    finally:
        await processor.stop()


@pytest.mark.asyncio
async def test_adaptive_media_window_without_anchors_does_not_narrow(
        services, tmp_path, forbidden_video_decoder):
    config = configuration(services)
    config["worker"]["ffmpeg_path"] = forbidden_video_decoder
    config["worker"]["max_video_bytes"] = 100
    services.video = b"\x00" * 500
    request = command()
    request["payload"].pop("images")
    request["payload"]["videos"] = [
        {"reqUrl": "/internal/aiprocessors/video/export?camera=c&start=1000&end=63000&format=mp4"}]
    processor = JobProcessor(config, tmp_path)
    try:
        with pytest.raises(WorkerError, match="^HTTP response exceeds configured byte limit$"):
            await processor.handle(request)
        assert len(services.video_queries) == 1
        assert processor.status()["media_window"] == {
            "narrowed": 0, "exhausted": 0, "skipped_moments": 0}
    finally:
        await processor.stop()


@pytest.mark.asyncio
async def test_adaptive_media_window_skips_out_of_span_moments_and_counts_them(
        services, tmp_path, monkeypatch):
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        pytest.skip("Real ffmpeg executable unavailable")
    video = await _synthetic_mp4(ffmpeg, tmp_path / "skip.mp4", duration_s=32)
    cap = len(video) + 1024
    oversized = b"\x00" * (cap + 512)

    async def responder(request):
        start, end = int(request.query["start"]), int(request.query["end"])
        body = oversized if end - start > 35000 else video
        return web.Response(body=body, content_type="video/mp4",
                            headers={"x-start-timestamp": str(start)})

    services.video_responder = responder
    processor = JobProcessor(_recognize_config(services, ffmpeg, max_video_bytes=cap), tmp_path)
    decoded_timestamps = []
    original_video_frame = processor._video_frame

    async def spy_video_frame(data, headers, url, job, *, timestamp=None):
        decoded_timestamps.append(timestamp)
        return await original_video_frame(data, headers, url, job, timestamp=timestamp)

    monkeypatch.setattr(processor, "_video_frame", spy_video_frame)
    try:
        result = await processor.handle(
            _recognize_command(start=1000, end=63000, moments=(1000, 10000, 50000, 60000)))
        assert result["callback"] == "http_accepted"
        assert len(services.video_queries) == 2
        new_start, new_end = _query_interval(services.video_queries[1])
        assert (new_start, new_end) == (1000, 32000)
        assert decoded_timestamps == [1000, 10000]
        assert all(new_start <= ts <= new_end for ts in decoded_timestamps)
        content = services.requests[0]["messages"][0]["content"]
        image_parts = [part for part in content if part.get("type") == "image_url"]
        assert len(image_parts) == 2
        assert processor.status()["media_window"] == {
            "narrowed": 1, "exhausted": 0, "skipped_moments": 2}
    finally:
        await processor.stop()


@pytest.mark.asyncio
async def test_adaptive_media_window_raises_when_zero_moments_survive(
        services, tmp_path, forbidden_video_decoder):
    cap = 512
    oversized = b"\x00" * (cap + 256)
    small_mp4_stub = b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 64

    async def responder(request):
        start, end = int(request.query["start"]), int(request.query["end"])
        if end - start > 35000:
            return web.Response(body=oversized, content_type="video/mp4",
                                headers={"x-start-timestamp": str(start)})
        # Controller export snapped its first keyframe past the only in-window moment.
        return web.Response(body=small_mp4_stub, content_type="video/mp4",
                            headers={"x-start-timestamp": "15000"})

    services.video_responder = responder
    processor = JobProcessor(
        _recognize_config(services, forbidden_video_decoder, max_video_bytes=cap), tmp_path)
    try:
        with pytest.raises(WorkerError, match="No key moments remain"):
            await processor.handle(
                _recognize_command(start=1000, end=63000, moments=(1000, 50000)))
        assert len(services.video_queries) == 2
        assert services.requests == services.callbacks == []
        assert processor.status()["media_window"] == {
            "narrowed": 1, "exhausted": 0, "skipped_moments": 2}
    finally:
        await processor.stop()


@pytest.mark.asyncio
async def test_adaptive_export_end_is_not_the_original_task_end(services, tmp_path):
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        pytest.skip("Real ffmpeg executable unavailable")
    video = await _synthetic_mp4(ffmpeg, tmp_path / "short.mp4", duration_s=11)
    cap = len(video) + 128

    async def responder(request):
        start, end = _query_interval(request.query_string)
        if end - start > 35000:
            return web.Response(body=bytes(cap + 1))
        return web.Response(body=video, content_type="video/mp4",
                            headers={"x-start-timestamp": "6000"})

    services.video_responder = responder
    processor = JobProcessor(_recognize_config(services, ffmpeg, max_video_bytes=cap), tmp_path)
    try:
        # The retry asks through 32000, but the supplied media ends before 17000.
        # Only the original task end (63000) may use the last-frame fallback.
        with pytest.raises(WorkerError, match="extract a bounded video frame"):
            await processor.handle(_recognize_command(moments=(1000, 7000, 32000, 50000)))
        assert [_query_interval(q) for q in services.video_queries] == [(1000, 63000), (1000, 32000)]
        assert services.requests == services.callbacks == []
    finally:
        await processor.stop()


@pytest.mark.asyncio
async def test_adaptive_media_window_rejects_duplicate_query_params(
        services, tmp_path, forbidden_video_decoder):
    # _recognize_media rejects duplicate query keys during command normalization,
    # so exercise _mp4_export_interval and _fetch_adaptive directly.
    base = "http://h/internal/aiprocessors/video/export?camera=c"
    assert _mp4_export_interval(
        f"{base}&st%61rt=1000&start=1000&end=2000&format=mp4") is None
    assert _mp4_export_interval(
        f"{base}&start=1000&e%6ed=2000&end=2000&format=mp4") is None
    assert _mp4_export_interval(
        f"{base}&start=1000&end=2000&form%61t=mp4&format=mp4") is None

    cap = 512
    services.video = b"\x00" * (cap + 256)
    processor = JobProcessor(
        _recognize_config(services, forbidden_video_decoder, max_video_bytes=cap), tmp_path)
    try:
        await processor.start()
        url = (f"{services.origin}/internal/aiprocessors/video/export"
               "?camera=c&st%61rt=1000&start=1000&end=63000&format=mp4")
        with pytest.raises(WorkerError, match="^HTTP response exceeds configured byte limit$"):
            await processor._fetch_adaptive(url, "video", anchors=[1000, 10000])
        assert len(services.video_queries) == 1
        assert processor.status()["media_window"] == {
            "narrowed": 0, "exhausted": 0, "skipped_moments": 0}
    finally:
        await processor.stop()
