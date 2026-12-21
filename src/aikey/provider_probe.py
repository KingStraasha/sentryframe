"""One explicitly requested synthetic API probe; never camera data/activation."""

from __future__ import annotations

import asyncio
import copy
import hashlib
from io import BytesIO
import secrets
import time
import wave

import aiohttp
from PIL import Image, ImageDraw, ImageFont

from .protocol import _json_object
from .provider_network import ProviderAddressError, ProviderConnector

TOTAL_SECONDS = 20
MAX_REPLY_BYTES = 64 * 1024
MAX_PENDING = 64
GRANT_SECONDS = 120
COOLDOWN_SECONDS = 30


class ProbeError(ValueError):
    """Fixed probe failure without provider text, keys, endpoints or media."""


class ProbeGrants:
    """Ephemeral one-use form grants. Restart invalidates all outstanding forms."""

    def __init__(self, *, clock=time.monotonic):
        self.clock = clock
        self.pending = {}
        self.busy = False
        self.next_at = 0.0

    @staticmethod
    def _context(profile, role, revision, session):
        return profile, role, revision, hashlib.sha256(session.encode()).hexdigest()

    def issue(self, profile, role, revision, session) -> str | None:
        now = self.clock()
        self.pending = {k: v for k, v in self.pending.items() if v[0] > now}
        if len(self.pending) >= MAX_PENDING:
            return None
        token = secrets.token_urlsafe(24)
        self.pending[token] = (now + GRANT_SECONDS, self._context(profile, role, revision, session))
        return token

    def begin(self, token, profile, role, revision, session):
        now = self.clock()
        if self.busy or now < self.next_at:
            raise ProbeError("probe_busy")
        if not isinstance(token, str) or len(token) != 32:
            raise ProbeError("probe_grant_invalid")
        grant = self.pending.get(token)
        if (grant is None or grant[0] <= now
                or grant[1] != self._context(profile, role, revision, session)):
            raise ProbeError("probe_grant_invalid")
        del self.pending[token]  # Consume before credential read or any request.
        self.busy = True
        self.next_at = now + COOLDOWN_SECONDS

    def finish(self):
        self.busy = False


def _challenge() -> tuple[bytes, str]:
    answer = secrets.token_hex(4).upper()
    picture = Image.new("RGB", (320, 96), "white")
    draw = ImageDraw.Draw(picture)
    font = ImageFont.load_default(size=44)
    draw.text((20, 18), answer, fill="black", font=font)
    output = BytesIO()
    picture.save(output, format="PNG")
    return output.getvalue(), answer


async def _read_reply(response):
    if (response.status != 200 or response.headers.get("Content-Encoding", "identity") != "identity"
            or not (response.content_type == "application/json"
                    or response.content_type.endswith("+json"))):
        raise ProbeError("probe_unavailable")
    body = bytearray()
    async for chunk in response.content.iter_chunked(8192):
        body.extend(chunk)
        if len(body) > MAX_REPLY_BYTES:
            raise ProbeError("probe_unavailable")
    return _json_object(bytes(body))


def _silence() -> bytes:
    """One second of generated mono 16-bit/16-kHz PCM, no recorded audio."""
    output = BytesIO()
    with wave.open(output, "wb") as audio:
        audio.setnchannels(1)
        audio.setsampwidth(2)
        audio.setframerate(16000)
        audio.writeframes(bytes(32000))
    return output.getvalue()


async def probe_speech(provider) -> dict:
    """One silence upload with the saved role's adapter, no transcript returned.

    Empty parsed speech is a silence-path match, not a voice-recognition,
    general modality, quality, model identity or billing verification.
    """
    started = time.monotonic()
    deadline = started + TOTAL_SECONDS
    attempted = False
    try:
        async with asyncio.timeout(TOTAL_SECONDS):
            form = aiohttp.FormData()
            for name, value in provider.form_fields():
                form.add_field(name, value)
            form.add_field("file", _silence(), filename="synthetic-silence.wav",
                           content_type="audio/wav")
            async with aiohttp.ClientSession(connector=ProviderConnector(), trust_env=False,
                    cookie_jar=aiohttp.DummyCookieJar(), auto_decompress=False,
                    headers={"Accept-Encoding": "identity"},
                    timeout=aiohttp.ClientTimeout(total=TOTAL_SECONDS, connect=3)) as session:
                attempted = True
                async with session.post(provider.url, headers=provider.headers, data=form,
                                        allow_redirects=False) as response:
                    reply = await _read_reply(response)
                    if reply.get("error") is not None:
                        raise ProbeError("probe_unavailable")
                    segments = provider.parse(reply, 1000)
            finished = time.monotonic()
            if not started <= finished < deadline:
                raise ProbeError("probe_unavailable")
            return {"synthetic_silence_matched": not segments,
                    "elapsed_ms": round((finished - started) * 1000),
                    "model_identity_verified": False, "quality_verified": False}
    except ProbeError:
        raise
    except ProviderAddressError:
        raise ProbeError("probe_not_started") from None
    except Exception:
        raise ProbeError("probe_unavailable" if attempted else "probe_not_started") from None


async def probe_vision(provider) -> dict:
    """One small synthetic image, no retry/fallback and no returned model text.

    Matching this probe tests a single API path, not internal model identity,
    general modality, recognition quality, deployment or provider billing.
    """
    try:
        image, answer = _challenge()
    except Exception:
        raise ProbeError("probe_not_started") from None
    reply, reported, elapsed = await _vision_reply(provider, image,
        "Read the eight uppercase hexadecimal characters in the image. "
        "Return only those eight characters.")
    return {"synthetic_image_matched": reply == answer,
            "reported_model_matches_request": (reported == provider.model
                if isinstance(reported, str) and reported else None),
            "elapsed_ms": elapsed,
            "model_identity_verified": False, "quality_verified": False}


async def _vision_reply(provider, image, prompt):
    started = time.monotonic()
    deadline = started + TOTAL_SECONDS
    attempted = False
    try:
        async with asyncio.timeout(TOTAL_SECONDS):
            probe_provider = copy.copy(provider)
            probe_provider.max_output_tokens = 128  # A local adapter copy, never saved settings.
            url, headers, payload = probe_provider.build_request([image], prompt)
            async with aiohttp.ClientSession(connector=ProviderConnector(), trust_env=False,
                    cookie_jar=aiohttp.DummyCookieJar(), auto_decompress=False,
                    headers={"Accept-Encoding": "identity"},
                    timeout=aiohttp.ClientTimeout(total=TOTAL_SECONDS, connect=3)) as session:
                attempted = True
                async with session.post(url, headers=headers, json=payload,
                                        allow_redirects=False) as response:
                    body = await _read_reply(response)
                    reply = probe_provider.parse_response(body)
                    reported = body.get("model")
            finished = time.monotonic()
            if not started <= finished < deadline:
                raise ProbeError("probe_unavailable")
            return reply, reported, round((finished - started) * 1000)
    except ProbeError:
        raise
    except ProviderAddressError:
        raise ProbeError("probe_not_started") from None
    except Exception:
        # A request may already have been charged. Do not return provider
        # exceptions, automatically retry, or promise a no-charge outcome.
        raise ProbeError("probe_unavailable" if attempted else "probe_not_started") from None


async def compare_caption_reply(provider, image):
    """Bound display output and withhold either field if it echoes a credential."""
    reply, reported, elapsed = await _vision_reply(provider, image,
        "Describe the shapes, their colors and their relative positions in one sentence.")
    keys = [v.removeprefix("Bearer ") if k == "Authorization" else v
            for k, v in provider.headers.items() if k in {"Authorization", "x-api-key"}]

    def display(value, limit):
        if not isinstance(value, str) or not value.strip():
            return "Not reported"
        if any(key and key in value for key in keys):
            return "Withheld (credential)"
        try:
            value.encode("utf-8")
        except UnicodeEncodeError:
            return "Withheld (invalid Unicode)"
        return value[:limit] + ("…" if len(value) > limit else "")
    return display(reply, 1500), display(reported, 200), elapsed


def synthetic_caption_scene():
    picture = Image.new("RGB", (240, 120), "white")
    draw = ImageDraw.Draw(picture)
    draw.ellipse((18, 30, 78, 90), fill="red")
    draw.rectangle((148, 25, 218, 95), fill="blue")
    output = BytesIO()
    picture.save(output, format="PNG")
    return output.getvalue()
