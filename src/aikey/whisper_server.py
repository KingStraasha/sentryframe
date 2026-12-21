"""Local speech-to-text server for the AI Key's ``speech_to_text`` backend.

Serves the OpenAI-compatible ``POST /v1/audio/transcriptions`` route (the
subset ``aikey.speech`` uses) with a local whisper.cpp model through
``pywhispercpp``. Audio never leaves the machine. The server accepts only
bounded 16 kHz mono 16-bit PCM WAV, runs one transcription at a time and
never logs or stores audio or text; it keeps only request counters.
"""

from __future__ import annotations

import argparse
import asyncio
import io
import ipaddress
import json
import math
import re
import time
import wave
from typing import Callable

from aiohttp import ClientPayloadError, web


_MAX_AUDIO_BYTES = 32 * 120_000 + 4096     # 120 s of 16 kHz 16-bit mono, plus header
_MAX_WAITING = 4
_MAX_SEGMENTS = 200
_MAX_SEGMENT_TEXT = 1000
_MAX_TOTAL_TEXT = 100_000
_LANGUAGE = re.compile(r"[a-z]{2}\Z")
_PRIVATE_NETWORKS = tuple(ipaddress.ip_network(value) for value in (
    "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "100.64.0.0/10", "fc00::/7"))


def _bind_host_allowed(host: str, allow_private: bool) -> bool:
    if host == "localhost":
        return True
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return False
    if address.is_loopback:
        return True
    return (allow_private and address.version in (4, 6)
            and any(address.version == network.version and address in network
                    for network in _PRIVATE_NETWORKS))

# (samples as float32 array, language or "auto") -> [(start_s, end_s, text)], language
Transcriber = Callable[[object, str], tuple[list[tuple[float, float, str]], str | None]]


class AudioError(ValueError):
    """The upload is not bounded 16 kHz mono PCM WAV."""


def read_wav(data: bytes):
    import numpy
    try:
        with wave.open(io.BytesIO(data)) as audio:
            if (audio.getnchannels() != 1 or audio.getsampwidth() != 2
                    or audio.getframerate() != 16000 or audio.getcomptype() != "NONE"):
                raise AudioError("Expected 16 kHz mono 16-bit PCM WAV")
            frames = audio.readframes(audio.getnframes())
    except (wave.Error, EOFError) as exc:
        raise AudioError("Unreadable WAV") from exc
    if not frames:
        raise AudioError("Empty audio")
    return numpy.frombuffer(frames, dtype="<i2").astype("float32") / 32768.0


def whisper_cpp_transcriber(model_path: str, threads: int, *, fallback: bool = True) -> Transcriber:
    from pywhispercpp.model import Model
    # Temperature fallback re-decodes an uncertain segment up to five times,
    # hotter each time; on TV or music audio it multiplies the cost (#15).
    extra = {} if fallback else {"temperature_inc": 0.0}
    model = Model(model_path, n_threads=threads, print_progress=False,
                  print_realtime=False, print_timestamps=False,
                  redirect_whispercpp_logs_to=None, **extra)

    def transcribe(samples, language):
        segments = model.transcribe(samples, language=language, translate=False)
        # pywhispercpp times are in 10 ms units.
        return ([(s.t0 / 100, s.t1 / 100, s.text) for s in segments],
                None if language == "auto" else language)
    return transcribe


def openvino_transcriber(model_dir: str, device: str, cache_dir: str | None = None) -> Transcriber:
    """The same Whisper model through OpenVINO GenAI, e.g. on an Intel NPU.

    On the NAS NPU (Core Ultra 7 255H) large-v3-turbo INT8 transcribed 34.5 s
    of speech in 4.2 s against about 31 s for whisper.cpp on five cores, with
    an identical transcript (30 Sep 2026). The first NPU compile takes about
    two minutes; ``cache_dir`` keeps the compiled model for later starts.
    """
    import openvino_genai
    options = {"CACHE_DIR": cache_dir} if cache_dir else {}
    pipeline = openvino_genai.WhisperPipeline(model_dir, device, **options)

    def transcribe(samples, language):
        config = pipeline.get_generation_config()
        config.task = "transcribe"
        config.return_timestamps = True
        config.language = None if language == "auto" else f"<|{language}|>"
        result = pipeline.generate(list(map(float, samples)), config)
        return ([(chunk.start_ts, chunk.end_ts, chunk.text) for chunk in result.chunks],
                None if language == "auto" else language)
    return transcribe


def build_app(transcribe: Transcriber, *, default_language: str = "auto",
              voice_activity: Callable[[object], bool] | None = None) -> web.Application:
    lock = asyncio.Lock()
    waiting = 0
    in_flight = 0
    counters = {"requests": 0, "transcribed": 0, "rejected": 0, "failed": 0, "abandoned": 0,
                "audio_seconds": 0.0, "processing_seconds": 0.0}
    vad_counts = {"checked": 0, "no_speech": 0}

    def recognize(samples, language):
        if voice_activity is not None:
            has_speech = voice_activity(samples)
            if type(has_speech) is not bool:
                raise ValueError("invalid_voice_activity_result")
            vad_counts["checked"] += 1
            if not has_speech:
                vad_counts["no_speech"] += 1
                return [], None if language == "auto" else language
        return transcribe(samples, language)

    @web.middleware
    async def limit_requests(request: web.Request, handler):
        nonlocal in_flight
        if request.path != "/v1/audio/transcriptions":
            return await handler(request)
        if in_flight >= _MAX_WAITING + 1:
            return web.json_response({"error": "server_busy"}, status=429)
        in_flight += 1
        try:
            return await handler(request)
        finally:
            in_flight -= 1

    async def transcriptions(request: web.Request) -> web.Response:
        nonlocal waiting
        counters["requests"] += 1
        if request.content_type != "multipart/form-data":
            counters["rejected"] += 1
            return web.json_response({"error": "multipart_required"}, status=400)
        fields, audio = {}, None
        try:
            reader = await request.multipart()
            seen_parts = set()
            while (part := await reader.next()) is not None:
                if part.name in seen_parts:
                    raise AudioError("Repeated part")
                seen_parts.add(part.name)
                if part.name == "file":
                    audio = await part.read(decode=False)
                    if len(audio) > _MAX_AUDIO_BYTES:
                        raise AudioError("Audio too long")
                elif part.name in {"model", "response_format", "language", "temperature",
                                   "timestamp_granularities[]"}:
                    fields[part.name] = (await part.read(decode=False))[:64].decode("ascii", "replace")
            if audio is None:
                raise AudioError("Missing file")
            samples = read_wav(audio)
            del audio
        except (AudioError, ValueError, ClientPayloadError):
            counters["rejected"] += 1
            return web.json_response({"error": "invalid_audio"}, status=400)
        language = fields.get("language") or default_language
        if language != "auto" and not _LANGUAGE.fullmatch(language):
            counters["rejected"] += 1
            return web.json_response({"error": "invalid_language"}, status=400)
        if waiting >= _MAX_WAITING:
            return web.json_response({"error": "server_busy"}, status=429)
        waiting += 1
        try:
            await lock.acquire()
        except asyncio.CancelledError:
            # Servers that cancel handlers on disconnect end the wait here.
            waiting -= 1
            counters["abandoned"] += 1
            raise
        waiting -= 1
        try:
            if request.transport is None or request.transport.is_closing():
                # The client gave up while this request waited for the model.
                # Transcribing it anyway only delays every request behind it,
                # until each one times out (30 Sep: 36 in 20 minutes).
                counters["abandoned"] += 1
                return web.Response(status=499)
            started = time.monotonic()
            work = asyncio.ensure_future(asyncio.to_thread(recognize, samples, language))
            try:
                segments, detected = await asyncio.shield(work)
            except asyncio.CancelledError:
                # The model thread cannot be stopped; keep the lock until it
                # ends so the next request never shares the model with it.
                counters["abandoned"] += 1
                await asyncio.gather(work, return_exceptions=True)
                raise
            except Exception:
                counters["failed"] += 1
                return web.json_response({"error": "transcription_failed"}, status=500)
            counters["processing_seconds"] = round(counters["processing_seconds"]
                                                   + time.monotonic() - started, 1)
        finally:
            lock.release()
        try:
            if not isinstance(segments, list) or len(segments) > _MAX_SEGMENTS:
                raise ValueError
            normalized = []
            total_text = 0
            for start, end, text in segments:
                if (not isinstance(text, str)
                        or type(start) not in (int, float) or type(end) not in (int, float)
                        or not math.isfinite(start) or not math.isfinite(end)
                        or start < 0 or end < start or len(text) > _MAX_SEGMENT_TEXT):
                    raise ValueError
                total_text += len(text)
                if total_text > _MAX_TOTAL_TEXT:
                    raise ValueError
                normalized.append({"start": start, "end": end, "text": text})
            body = {"text": " ".join(text.strip() for _, _, text in segments).strip(),
                    "segments": normalized,
                    "duration": len(samples) / 16000}
            if not math.isfinite(body["duration"]):
                raise ValueError
        except (TypeError, ValueError):
            counters["failed"] += 1
            return web.json_response({"error": "transcription_failed"}, status=500)
        counters["transcribed"] += 1
        counters["audio_seconds"] = round(counters["audio_seconds"] + len(samples) / 16000, 1)
        if detected:
            body["language"] = detected
        return web.json_response(body, dumps=lambda value: json.dumps(value, allow_nan=False))

    async def health(_request: web.Request) -> web.Response:
        return web.json_response({"status": "ok", **counters,
                                  "voice_activity": {"enabled": voice_activity is not None,
                                                     **vad_counts}})

    app = web.Application(client_max_size=_MAX_AUDIO_BYTES + 65536,
                          middlewares=[limit_requests])
    app.router.add_post("/v1/audio/transcriptions", transcriptions)
    app.router.add_get("/healthz", health)
    return app


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="local-whisper-server")
    parser.add_argument("--model", required=True)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--allow-private-network", action="store_true",
                        help="allow binding a literal private-network address instead of loopback")
    parser.add_argument("--port", type=int, default=8178)
    parser.add_argument("--threads", type=int, default=4)
    parser.add_argument("--language", default="auto")
    parser.add_argument("--no-fallback", action="store_true",
                        help="decode once at temperature 0 (no temperature fallback)")
    parser.add_argument("--backend", choices=("whispercpp", "openvino"), default="whispercpp",
                        help="openvino: --model is an OpenVINO model directory")
    parser.add_argument("--device", default="NPU", help="OpenVINO device (NPU, GPU or CPU)")
    parser.add_argument("--cache-dir", help="OpenVINO compiled-model cache (writable)")
    parser.add_argument("--vad-model", help="verified local Silero ONNX model; rejects non-speech before Whisper")
    args = parser.parse_args(argv)
    if not _bind_host_allowed(args.host, args.allow_private_network):
        parser.error("--host must be loopback, or a literal private-network address with --allow-private-network")
    if not 1 <= args.port <= 65535:
        parser.error("--port must be 1..65535")
    if not 1 <= args.threads <= 256:
        parser.error("--threads must be 1..256")
    if args.language != "auto" and not _LANGUAGE.fullmatch(args.language):
        parser.error("--language must be auto or a two-letter code")
    if args.device not in {"NPU", "GPU", "CPU"}:
        parser.error("--device must be NPU, GPU or CPU")
    voice_activity = None
    if args.vad_model:
        from .voice_activity import SileroVoiceActivity, VoiceActivityError
        try:
            voice_activity = SileroVoiceActivity(args.vad_model)
        except (VoiceActivityError, ImportError):
            parser.error("voice activity initialization failed; install speech-vad and verify the pinned model")
    transcriber = (openvino_transcriber(args.model, args.device, args.cache_dir)
                   if args.backend == "openvino" else
                   whisper_cpp_transcriber(args.model, args.threads, fallback=not args.no_fallback))
    app = build_app(transcriber, default_language=args.language, voice_activity=voice_activity)
    web.run_app(app, host=args.host, port=args.port, access_log=None, print=None)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
