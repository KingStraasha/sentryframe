"""Query transport for Protect's search WebSocket and its embedding backends.

Two profiles answer ``NL_PARSE``: ``e5-session-v1`` (deep-mode session
queries, 384-value E5) and ``clip-basic-v1`` (basic Find Anything, 768-value
CLIP ViT-L/14 from the local ``aikey.clip_server``). One service runs one
profile, and its identity is pinned in ``search-profile.json``.
"""

from __future__ import annotations

import asyncio
import ipaddress
import json
import logging
import math
from pathlib import Path
import re
import ssl
import time
import unicodedata
from typing import Any
from urllib.parse import urlsplit
import uuid

import aiohttp

from . import clip
from .search_status import record_query, image_failure, rerank_status
from .providers import ProviderError, validate_inference_config
from .provider_network import ProviderAddressError, ProviderConnector, validate_provider_host
from .protocol import ContractError, decode_message, encode_message
from .device import VerifiedConnector
from .embedding_profile import EmbeddingProfileError, ensure_embedding_profile, pinned_value
from .encoding_identity import TEXT_ENCODING, UPGRADABLE_ENCODING
from .secret_files import SecretFileError, read_secret


LOG = logging.getLogger(__name__)
MODEL = "multilingual-e5-small"
DIMENSIONS = 384
PROFILE = "e5-session-v1"
MAX_RESPONSE_BYTES = 2 * 1024 * 1024


class EmbeddingError(RuntimeError):
    """A real compatible embedding could not be produced."""


def _loopback(host: str) -> bool:
    if host.lower() == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def normalize_embedding(values: Any) -> list[float]:
    if not isinstance(values, (list, tuple)) or len(values) != DIMENSIONS:
        raise EmbeddingError("E5 requires exactly 384 embedding values")
    try:
        if any(type(value) not in (int, float) or not math.isfinite(value) for value in values):
            raise EmbeddingError("Embedding contains non-finite or nonnumeric values")
        norm = math.hypot(*values)
    except OverflowError as exc:
        raise EmbeddingError("Embedding numeric values exceed supported range") from exc
    if not math.isfinite(norm) or norm <= 0:
        raise EmbeddingError("Embedding has zero or invalid norm")
    return [float(value / norm) for value in values]


def validate_embedding_settings(config: dict) -> None:
    """Refuse ignored provider parameters without loading any model or key."""
    if (not isinstance(config, dict) or set(config) - {
            "backend", "model", "base_url", "endpoint", "allow_remote", "allow_insecure_http",
            "bearer_token_file", "timeout_seconds", "model_path", "device", "revision"}):
        raise EmbeddingError("Unsupported embedding provider settings")


class EmbeddingService:
    """One encoder configuration shared by document and query inference.

    HTTP expects an OpenAI-compatible /v1/embeddings endpoint. The local backend
    loads only an existing checkpoint and never downloads models implicitly.
    """

    def __init__(self, config: dict[str, Any], *, expected_encoding=None):
        self.encoding_identity = dict(TEXT_ENCODING if expected_encoding is None else expected_encoding)
        if (set(self.encoding_identity) != set(TEXT_ENCODING)
                or self.encoding_identity.get('modality') != 'text'
                or self.encoding_identity.get('distance_metric') != 'cosine'
                or any(not isinstance(v, str) or not 1 <= len(v) <= 128 for v in self.encoding_identity.values())):
            raise EmbeddingError("The expected text encoding contract is invalid")
        validate_embedding_settings(config)
        self.config = dict(config)
        self.backend = self.config.get("backend", "disabled")
        self.model = self.config.get("model", MODEL)
        if self.model not in (MODEL, f"intfloat/{MODEL}"):
            raise EmbeddingError("Only multilingual-e5-small is supported by this profile")
        self._session: aiohttp.ClientSession | None = None
        self._model: Any = None
        self._lock = asyncio.Lock()

    @property
    def identity(self) -> dict[str, Any]:
        """Non-secret profile identity used to prevent accidental index mixing."""
        return {
            "profile": PROFILE, "model": self.model, "dimensions": DIMENSIONS,
            "prefixes": {"query": "query: ", "document": "passage: "},
            "backend": self.backend,
            "source": self.config.get("model_path") if self.backend == "sentence-transformers"
            else self._endpoint() if self.backend == "http" else None,
            "revision": self.config.get("revision"), **self.encoding_identity,
        }

    async def encode_documents(self, texts: list[str]) -> list[list[float]]:
        return await self._encode(texts, "passage: ")

    async def encode_queries(self, texts: list[str]) -> list[list[float]]:
        return await self._encode(texts, "query: ")

    async def embed(self, text: str, kind: str = "query") -> list[float]:
        if kind not in ("query", "document", "passage"):
            raise EmbeddingError("Unknown embedding kind")
        method = self.encode_queries if kind == "query" else self.encode_documents
        return (await method([text]))[0]

    async def _encode(self, texts: list[str], prefix: str) -> list[list[float]]:
        if not isinstance(texts, list) or not 1 <= len(texts) <= 32:
            raise EmbeddingError("Provide between 1 and 32 texts")
        if any(not isinstance(text, str) or not text.strip() or len(text) > 8192 for text in texts):
            raise EmbeddingError("Texts must be nonempty strings of at most 8192 characters")
        prepared = [prefix + text.strip() for text in texts]
        async with self._lock:
            try:
                if self.backend == "http":
                    vectors = await self._http_encode(prepared)
                elif self.backend == "sentence-transformers":
                    vectors = await asyncio.to_thread(self._local_encode, prepared)
                else:
                    raise EmbeddingError("No embedding backend is configured")
            except EmbeddingError:
                raise
            except (aiohttp.ClientError, asyncio.TimeoutError, OSError, ValueError, TypeError, RuntimeError) as exc:
                raise EmbeddingError(f"Embedding backend failed ({type(exc).__name__})") from exc
        if len(vectors) != len(texts):
            raise EmbeddingError("Embedding backend returned the wrong number of vectors")
        return [normalize_embedding(vector) for vector in vectors]

    def _endpoint(self) -> str:
        endpoint = self.config.get("endpoint")
        if not endpoint:
            base = str(self.config.get("base_url", "")).rstrip("/")
            endpoint = base + ("/embeddings" if base.endswith("/v1") else "/v1/embeddings")
        parsed = urlsplit(endpoint)
        try:
            validate_provider_host(parsed.hostname, authority=parsed.netloc)
        except ProviderAddressError as exc:
            raise EmbeddingError("Invalid embedding provider hostname") from exc
        if (parsed.scheme not in ("http", "https") or not parsed.hostname
                or parsed.username or parsed.password or parsed.fragment or parsed.query
                or any(char.isspace() for char in endpoint)
                or any(char in endpoint for char in "\\%")):
            raise EmbeddingError("Set a valid local embedding API URL without credentials")
        if not _loopback(parsed.hostname) and self.config.get("allow_remote") is not True:
            raise EmbeddingError("Remote embeddings require explicit embeddings.allow_remote=true")
        if (parsed.scheme == "http" and not _loopback(parsed.hostname)
                and self.config.get("allow_insecure_http") is not True):
            raise EmbeddingError(
                "Non-loopback embeddings require HTTPS or explicit allow_insecure_http"
            )
        return endpoint

    async def _http_encode(self, texts: list[str]) -> list[list[float]]:
        headers = {}
        token_file = self.config.get("bearer_token_file")
        if token_file:
            try:
                token = read_secret(token_file)
            except SecretFileError:
                raise EmbeddingError("Embedding token file is empty or invalid") from None
            if "\n" in token or "\r" in token:
                raise EmbeddingError("Embedding token file is empty or invalid")
            headers["Authorization"] = "Bearer " + token
        if self._session is None or self._session.closed:
            timeout = float(self.config.get("timeout_seconds", 8))
            if not math.isfinite(timeout) or timeout <= 0:
                raise EmbeddingError("Embedding timeout must be positive")
            self._session = aiohttp.ClientSession(
                connector=ProviderConnector(), timeout=aiohttp.ClientTimeout(total=timeout),
                trust_env=False, cookie_jar=aiohttp.DummyCookieJar()
            )
        payload = {"model": self.model, "input": texts, "encoding_format": "float"}
        async with self._session.post(self._endpoint(), json=payload, headers=headers, allow_redirects=False) as response:
            if response.status != 200:
                raise EmbeddingError(f"Embedding API returned HTTP {response.status}")
            data = bytearray()
            async for chunk in response.content.iter_chunked(65536):
                data.extend(chunk)
                if len(data) > MAX_RESPONSE_BYTES:
                    raise EmbeddingError("Embedding API response exceeds local size limit")
            try:
                result = json.loads(data)
                if not isinstance(result, dict):
                    raise ValueError("Expected an embedding result object")
                if result.get("model", self.model) not in (MODEL, f"intfloat/{MODEL}"):
                    raise EmbeddingError("Embedding API reported an incompatible model")
                if result.get("encoding") is not None and result["encoding"] != self.encoding_identity:
                    raise EmbeddingError("Embedding preprocessing or tokenizer contract differs")
                expected_revision = self.config.get("revision")
                if (isinstance(expected_revision, str) and re.fullmatch(r"[0-9a-f]{64}", expected_revision)
                        and (result.get("revision") != expected_revision or result.get("encoding") != self.encoding_identity)):
                    raise EmbeddingError("Embedding checkpoint identity differs from the pinned session index")
                rows = result["data"]
                if not isinstance(rows, list) or len(rows) != len(texts):
                    raise ValueError("Unexpected result count")
                indexes = [row["index"] for row in rows]
                if any(type(index) is not int for index in indexes) or sorted(indexes) != list(range(len(texts))):
                    raise ValueError("Invalid embedding indexes")
                return [row["embedding"] for row in sorted(rows, key=lambda row: row["index"])]
            except (ValueError, TypeError, KeyError) as exc:
                raise EmbeddingError("Embedding API returned an invalid response") from exc

    def _local_encode(self, texts: list[str]) -> list[list[float]]:
        if self._model is None:
            model_path = self.config.get("model_path")
            if not model_path or not Path(model_path).is_dir():
                raise EmbeddingError("sentence-transformers requires an existing local model_path")
            try:
                from sentence_transformers import SentenceTransformer
            except ImportError as exc:
                raise EmbeddingError("Install the optional sentence-transformers dependency in the project environment") from exc
            self._model = SentenceTransformer(
                str(model_path), device=self.config.get("device", "cpu"),
                local_files_only=True, trust_remote_code=False,
            )
            self._model.max_seq_length = 512
        vectors = self._model.encode(
            texts, normalize_embeddings=True, convert_to_numpy=True,
            show_progress_bar=False, prompt="",
        )
        return vectors.tolist()

    async def close(self) -> None:
        if self._session is not None:
            await self._session.close()
            self._session = None


def _png_to_jpeg(data: bytes) -> bytes:
    from io import BytesIO
    from PIL import Image
    try:
        with Image.open(BytesIO(data)) as picture:
            if picture.width * picture.height > 50_000_000:
                raise ImageSearchError("format")
            out = BytesIO()
            picture.convert("RGB").save(out, format="JPEG", quality=92)
    except (OSError, ValueError):
        raise ImageSearchError("format") from None
    return out.getvalue()


# Object words Protect can filter on: each objectType becomes the label
# smartDetectType:<type> in its vector search (7.3.60 buildVectorSearchFilters).
_OBJECT_WORDS = {
    "person": ("person", "persons", "people", "man", "men", "woman", "women", "child", "children",
               "kid", "kids", "someone", "somebody", "human", "pedestrian", "personen", "mensch",
               "menschen", "mann", "männer", "frau", "frauen", "kind", "kinder", "jemand", "leute",
               "fußgänger", "postman", "courier", "postbote", "paketbote", "bote", "zusteller",
               "kurier"),
    "vehicle": ("car", "cars", "vehicle", "vehicles", "truck", "trucks", "van", "vans", "bus", "suv",
                "motorcycle", "motorbike", "auto", "autos", "fahrzeug", "fahrzeuge", "wagen", "lkw",
                "lieferwagen", "transporter", "motorrad"),
    "animal": ("animal", "animals", "cat", "cats", "dog", "dogs", "bird", "birds", "deer", "fox",
               "horse", "horses", "rabbit", "rabbits", "hare", "hedgehog", "hedgehogs", "squirrel",
               "squirrels", "marten", "raccoon", "raccoons", "pet", "pets",
               "tier", "tiere", "katze", "katzen", "kater", "hund", "hunde", "vogel", "vögel", "reh", "fuchs",
               "pferd", "pferde", "hase", "hasen", "kaninchen", "igel", "eichhörnchen", "marder",
               "waschbär", "waschbären", "haustier", "haustiere"),
    "package": ("package", "packages", "parcel", "parcels", "delivery", "paket", "pakete",
                "päckchen", "lieferung"),
    "face": ("face", "faces", "gesicht", "gesichter"),
}
_OBJECT_PHRASES = {"licensePlate": ("license plate", "licence plate", "number plate", "kennzeichen",
                                    "nummernschild")}
_WORD = re.compile(r"[a-zäöüß]+")

# Spanish aliases belong to structured search. RAM tags also drive native alarms.
_ACUTE_VOWELS = str.maketrans("áéíóú", "aeiou")
_SPANISH_OBJECT_FILTERS = {
    kind: re.compile(r"\b(?:" + "|".join(re.escape(term.translate(_ACUTE_VOWELS)) for term in terms) + r")\b")
    for kind, terms in {
        "person": ("persona", "personas", "gente", "alguien", "hombre", "hombres", "mujer", "mujeres",
                   "niño", "niños", "niña", "niñas", "peatón", "peatones"),
        "vehicle": ("coche", "coches", "carro", "carros", "vehículo", "vehículos", "camión", "camiones",
                    "furgoneta", "furgonetas", "camioneta", "camionetas", "moto", "motos",
                    "motocicleta", "motocicletas", "autobús", "autobuses", "automóvil", "automóviles"),
        "animal": ("animales", "perro", "perros", "perra", "perras", "gato", "gatos", "gata", "gatas",
                   "pájaro", "pájaros", "mascota", "mascotas"),
        "package": ("paquete", "paquetes", "caja de cartón", "cajas de cartón"),
        "face": ("rostro", "rostros"),
        "licensePlate": ("matrícula", "matrículas"),
    }.items()
}


_KEY_TAG_KINDS = ("person", "vehicle", "animal", "package")


def key_tags(text: object) -> list[dict[str, Any]]:
    """RAM keyTags for the object words of a sentence (English/German), max 8.

    Each matched word maps to its class's RAM tag name, the same name the Key
    tags indexed objects with. Protect's AI Trigger alarms require at least
    one shared RAM tag before comparing embeddings (7.3.60 matchRules). Basic
    search applies keyTags as a filter only in exact mode, which this Key
    never reports, so Find Anything results are unchanged (#26).
    """
    if not isinstance(text, str):
        return []
    tags, seen = [], set()
    for word in _WORD.findall(text.lower()):
        kind = next((k for k in _KEY_TAG_KINDS if word in _OBJECT_WORDS[k]), None)
        if kind is not None and word not in seen:
            seen.add(word)
            tags.append({"matchedWord": word, "tags": [kind]})
    return tags[:8]


def parse_query_filters(text: str, now_ms: int, zone: str = "UTC") -> dict[str, Any]:
    """Object types and a time window stated in an English, German or Spanish search.

    Deterministic and local: no model is involved. Protect applies the
    object types as label filters (falling back to a pure vector search when
    they match nothing) and the window as a start/end bound.
    """
    from datetime import UTC, datetime, timedelta
    from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
    lowered = " ".join(unicodedata.normalize("NFC", text.lower()).split())
    # Keep accented words such as "carácter" whole when looking up object words.
    words = set(re.findall(r"[^\W\d_]+", lowered))
    spanish = lowered.translate(_ACUTE_VOWELS)
    spanish_types = {kind for kind, pattern in _SPANISH_OBJECT_FILTERS.items() if pattern.search(spanish)}
    types = [kind for kind, vocabulary in _OBJECT_WORDS.items()
             if kind in spanish_types or not words.isdisjoint(vocabulary)]
    types += [kind for kind, phrases in _OBJECT_PHRASES.items()
              if kind in spanish_types or any(re.search(rf"\b{re.escape(phrase)}\b", lowered) for phrase in phrases)]
    result: dict[str, Any] = {"objectTypes": types}
    # A qualified day can describe a different day or an open range.
    if re.search(r"\b(?:antes de|despu[eé]s de|desde|hasta|entre) (?:ayer|hoy)\b", lowered):
        return result
    try:
        tz = ZoneInfo(zone)
    except (ZoneInfoNotFoundError, ValueError):
        tz = ZoneInfo("UTC")
    # Relative hours measure elapsed time; calendar windows use local time.
    utc_now = datetime.fromtimestamp(now_ms / 1000, UTC)
    now = utc_now.astimezone(tz)
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)

    def at(day, hour):
        return day.replace(hour=hour)

    window = None
    hours = re.search(r"\b(?:last|past|letzten|vergangenen)\s+(\d{1,2})\s+(?:hours|stunden)\b", lowered)
    rules = [
        ("last_hour", r"\b(?:last|past) hour\b|\bletzten? stunde\b",
         lambda: (utc_now - timedelta(hours=1), utc_now)),
        ("last_night", r"\blast night\b|\bletzte nacht\b|\bheute nacht\b|\bvergangene nacht\b|\banoche\b",
         lambda: (at(midnight - timedelta(days=1), 18), at(midnight, 6))),
        ("this_morning", r"\bthis morning\b|\bheute (?:morgen|früh|vormittag)\b|\b(?:esta|hoy por la) mañana\b",
         lambda: (at(midnight, 5), at(midnight, 12))),
        ("this_afternoon", r"\bthis afternoon\b|\bheute nachmittag\b|\b(?:esta|hoy por la) tarde\b",
         lambda: (at(midnight, 12), at(midnight, 18))),
        ("this_evening", r"\bthis evening\b|\btonight\b|\bheute abend\b|\b(?:esta|hoy por la) noche\b",
         lambda: (at(midnight, 18), midnight + timedelta(days=1))),
        ("yesterday", r"\b(?:yesterday|gestern|ayer)\b", lambda: (midnight - timedelta(days=1), midnight)),
        ("today", r"\b(?:today|heute|hoy)\b", lambda: (midnight, now)),
        ("last_week", r"\blast week\b|\bletzte woche\b|\bvorige woche\b|\bsemana pasada\b",
         lambda: (midnight - timedelta(days=now.weekday() + 7), midnight - timedelta(days=now.weekday()))),
        ("this_week", r"\bthis week\b|\bdiese woche\b|\besta semana\b",
         lambda: (midnight - timedelta(days=now.weekday()), now)),
    ]
    if hours and 1 <= int(hours.group(1)) <= 72:
        window = ("last_hours", (utc_now - timedelta(hours=int(hours.group(1))), utc_now))
    else:
        for tag, pattern, compute in rules:
            if re.search(pattern, lowered):
                window = (tag, compute())
                break
    if window is not None:
        tag, (start, end) = window
        result.update(startTime=int(start.timestamp() * 1000), endTime=int(end.timestamp() * 1000),
                      timeTag=tag)
    return result


class ImageSearchError(RuntimeError):
    """An IMAGE_SEARCH request failed; ``category`` is a fixed reason code."""

    def __init__(self, category: str):
        super().__init__(category)
        self.category = category


_VALID_OBJECT_TYPES = frozenset((*_OBJECT_WORDS, *_OBJECT_PHRASES))
_VALID_KEY_TAG_KINDS = frozenset(_KEY_TAG_KINDS)
_NL_PARSER_CONFIG_FIELDS = frozenset({
    "provider", "model", "base_url", "api_key", "api_key_file",
    "timeout_seconds", "allow_remote", "allow_insecure_http",
})
_NL_PARSER_REPLY_FIELDS = frozenset({"objectTypes", "keyTags", "startTime", "endTime", "timeTag"})
_NL_PARSER_FALLBACK_REASONS = frozenset({
    "unreachable", "timeout", "http_error", "invalid_json", "invalid_schema", "unknown_atom",
})
_MAX_NL_PARSER_RESPONSE_BYTES = 65536
_MAX_TIME_WINDOW_MS = 366 * 86_400_000

def _nl_time_anchors(now_ms: int, zone: str) -> tuple[str, Any, dict[str, tuple[int, int]]]:
    """Compute canonical site-TZ epoch-ms anchors for the NL parser prompt and rules."""
    from datetime import UTC, datetime, timedelta
    from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
    try:
        tz = ZoneInfo(zone)
    except (ZoneInfoNotFoundError, ValueError):
        tz = ZoneInfo("UTC")
        zone = "UTC"
    utc_now = datetime.fromtimestamp(now_ms / 1000, UTC)
    local_now = utc_now.astimezone(tz)
    today = local_now.date()
    yesterday = today - timedelta(days=1)
    tomorrow = today + timedelta(days=1)
    day_after = today + timedelta(days=2)

    def ms(d, hour: int = 0, minute: int = 0) -> int:
        return int(datetime(d.year, d.month, d.day, hour, minute, tzinfo=tz).timestamp() * 1000)

    anchors = {
        "today": (ms(today, 0), ms(tomorrow, 0)),
        "yesterday": (ms(yesterday, 0), ms(today, 0)),
        "tomorrow": (ms(tomorrow, 0), ms(day_after, 0)),
        "this_morning": (ms(today, 0), ms(today, 12)),
        "this_afternoon": (ms(today, 12), ms(today, 18)),
        "this_evening": (ms(today, 18), ms(tomorrow, 0)),
        "last_night": (ms(yesterday, 20), ms(today, 6)),
    }
    return zone, local_now, anchors


def resolve_nl_time_window(text: str, now_ms: int, zone: str = "UTC") -> dict[str, Any] | None:
    """Deterministic time-window resolver for the NL parser's documented rules.

    Returns ``{"startTime", "endTime", "timeTag"}`` or ``None`` when no time
    expression is present. Uses site IANA timezone for calendar/time-of-day
    windows and elapsed UTC milliseconds for rolling hour/day windows.
    """
    from datetime import datetime, timedelta
    from zoneinfo import ZoneInfo

    if not isinstance(text, str) or not text.strip():
        return None
    lowered = " ".join(unicodedata.normalize("NFC", text.lower()).split())
    resolved_zone, local_now, anchors = _nl_time_anchors(now_ms, zone)
    tz = ZoneInfo(resolved_zone)
    today = local_now.date()

    # 1. Explicit time ("at 7pm", "at 7:30 pm", "at 19:00", "around 7pm") -> target +/- 30 min
    explicit = re.search(r"\b(?:at|around)\s+(\d{1,2})(?::(\d{2}))?\s*(am|pm)?\b", lowered)
    if explicit and (explicit.group(3) is not None or explicit.group(2) is not None):
        hour = int(explicit.group(1))
        minute = int(explicit.group(2) or "0")
        ampm = explicit.group(3)
        valid_time = 0 <= minute <= 59
        if ampm == "am":
            valid_time = valid_time and 1 <= hour <= 12
            hour = 0 if hour == 12 else hour
        elif ampm == "pm":
            valid_time = valid_time and 1 <= hour <= 12
            hour = 12 if hour == 12 else hour + 12
        else:
            valid_time = valid_time and 0 <= hour <= 23
        if valid_time:
            anchor_date = (
                today - timedelta(days=1) if re.search(r"\b(?:yesterday|gestern|ayer)\b", lowered)
                else today + timedelta(days=1) if re.search(r"\btomorrow\b", lowered)
                else today
            )
            target_ms = int(datetime(
                anchor_date.year, anchor_date.month, anchor_date.day, hour, minute, tzinfo=tz
            ).timestamp() * 1000)
            half_interval = 30 * 60_000
            return {
                "startTime": target_ms - half_interval,
                "endTime": target_ms + half_interval,
                "timeTag": "explicit_time",
            }

    # 2. Rolling hours ("2 hours ago", "last 3 hours", "past hour", "an hour ago")
    hours_match = (
        re.search(r"\b(\d{1,2})\s+hours?\s+ago\b", lowered)
        or re.search(r"\b(?:last|past)\s+(\d{1,2})\s+hours?\b", lowered)
        or re.search(r"\b(?:letzten|vergangenen)\s+(\d{1,2})\s+stunden\b", lowered)
    )
    if hours_match:
        n = int(hours_match.group(1))
        if 1 <= n <= 72:
            return {
                "startTime": now_ms - n * 3_600_000,
                "endTime": now_ms,
                "timeTag": "last_hours",
            }
    if re.search(r"\b(?:last|past|an?)\s+hour\b|\bhour ago\b|\bletzten?\s+stunde\b", lowered):
        return {
            "startTime": now_ms - 3_600_000,
            "endTime": now_ms,
            "timeTag": "last_hour",
        }

    # 3. Rolling days ("3 days ago", "last 2 days", "past day", "a day ago")
    days_match = (
        re.search(r"\b(\d{1,3})\s+days?\s+ago\b", lowered)
        or re.search(r"\b(?:last|past)\s+(\d{1,3})\s+days?\b", lowered)
        or re.search(r"\b(?:letzten|vergangenen)\s+(\d{1,3})\s+tagen?\b", lowered)
    )
    if days_match:
        n = int(days_match.group(1))
        if 1 <= n <= 365:
            return {
                "startTime": now_ms - n * 86_400_000,
                "endTime": now_ms,
                "timeTag": "last_days",
            }
    if re.search(r"\b(?:last|past|a)\s+day\b|\bday ago\b", lowered):
        return {
            "startTime": now_ms - 86_400_000,
            "endTime": now_ms,
            "timeTag": "last_days",
        }

    # 4. Time-of-day windows and calendar days in site TZ
    phrase_rules = (
        ("last_night", r"\blast night\b|\bletzte nacht\b|\bheute nacht\b|\bvergangene nacht\b|\banoche\b"),
        ("this_morning", r"\bthis morning\b|\bheute (?:morgen|früh|vormittag)\b|\b(?:esta|hoy por la) mañana\b"),
        ("this_afternoon", r"\bthis afternoon\b|\bheute nachmittag\b|\b(?:esta|hoy por la) tarde\b"),
        ("this_evening", r"\bthis evening\b|\btonight\b|\bheute abend\b|\b(?:esta|hoy por la) noche\b"),
        ("yesterday", r"\b(?:yesterday|gestern|ayer)\b"),
        ("tomorrow", r"\btomorrow\b"),
        ("today", r"\b(?:today|heute|hoy)\b"),
    )
    for tag, pattern in phrase_rules:
        if re.search(pattern, lowered):
            start_ms, end_ms = anchors[tag]
            return {"startTime": start_ms, "endTime": end_ms, "timeTag": tag}
    return None


def _build_nl_parser_system_prompt(now_ms: int, zone: str) -> str:
    resolved_zone, local_now, anchors = _nl_time_anchors(now_ms, zone)
    return (
        "Extract search filters from a security camera query and return ONLY a JSON object with no extra text. "
        f"Current time anchor: nowMs={now_ms}, localTime={local_now.isoformat()}, timezone={resolved_zone}. "
        "Allowed top-level keys: objectTypes (required array of strings from: person, vehicle, animal, package, "
        "face, licensePlate), keyTags (optional array of at most 8 objects {\"matchedWord\": string, \"tags\": "
        "[string]} where each tag is from: person, vehicle, animal, package), and optional time window fields "
        "startTime (epoch ms int), endTime (epoch ms int, > startTime), timeTag (short label string). "
        "Time resolution rules in site timezone "
        f"({resolved_zone}): "
        f"today={list(anchors['today'])}; "
        f"yesterday={list(anchors['yesterday'])}; "
        f"tomorrow={list(anchors['tomorrow'])}; "
        f"this morning (00:00-12:00)={list(anchors['this_morning'])}; "
        f"this afternoon (12:00-18:00)={list(anchors['this_afternoon'])}; "
        f"this evening/tonight (18:00-24:00)={list(anchors['this_evening'])}; "
        f"last night (prev day 20:00 to today 06:00)={list(anchors['last_night'])}; "
        "explicit time (e.g. 'at 7pm')=[target - 30 min, target + 30 min] in site timezone; "
        "N hours ago / last N hours=[nowMs - N*3600000, nowMs]; "
        "N days ago / last N days=[nowMs - N*86400000, nowMs]. "
        "Whenever the query contains a time expression, you MUST emit both startTime and endTime (and timeTag). "
        "Omit startTime, endTime and timeTag when no time expression is stated. Never invent other keys or values."
    )


class NLParseFallbackError(RuntimeError):
    """The configured NL parser could not produce a valid bounded filter reply."""

    def __init__(self, reason: str):
        if reason not in _NL_PARSER_FALLBACK_REASONS:
            raise ValueError("Unknown NL parser fallback reason")
        super().__init__(reason)
        self.reason = reason


def validate_nl_parser_config(config: Any, *, lab: bool = False,
                              require_api_key: bool = True) -> dict[str, Any]:
    """Validate optional ``search.nl_parser`` settings without network I/O."""
    if not isinstance(config, dict) or set(config) - _NL_PARSER_CONFIG_FIELDS:
        raise EmbeddingError("Unsupported search.nl_parser settings")
    timeout = config.get("timeout_seconds", 5.0)
    if (type(timeout) not in (int, float) or not math.isfinite(timeout)
            or not 0 < float(timeout) <= 30.0):
        raise EmbeddingError("search.nl_parser.timeout_seconds must be between 0 and 30")
    provider_config = {k: v for k, v in config.items() if k != "timeout_seconds"}
    try:
        validate_inference_config(provider_config, lab=lab, require_api_key=require_api_key)
    except ProviderError as exc:
        raise EmbeddingError(str(exc)) from None
    normalized = dict(provider_config)
    normalized["timeout_seconds"] = float(timeout)
    return normalized


def validate_nl_parser_output(raw: Any) -> dict[str, Any]:
    """Validate a model-generated NL filter object strictly against evidenced atoms."""
    if not isinstance(raw, dict) or set(raw) - _NL_PARSER_REPLY_FIELDS:
        raise NLParseFallbackError("invalid_schema")
    raw_types = raw.get("objectTypes")
    if not isinstance(raw_types, list) or len(raw_types) > len(_VALID_OBJECT_TYPES):
        raise NLParseFallbackError("invalid_schema")
    object_types: list[str] = []
    for item in raw_types:
        if not isinstance(item, str):
            raise NLParseFallbackError("invalid_schema")
        if item not in _VALID_OBJECT_TYPES:
            raise NLParseFallbackError("unknown_atom")
        if item not in object_types:
            object_types.append(item)

    raw_tags = raw.get("keyTags", [])
    if raw_tags is None:
        raw_tags = []
    if not isinstance(raw_tags, list) or len(raw_tags) > 8:
        raise NLParseFallbackError("invalid_schema")
    tags: list[dict[str, Any]] = []
    for entry in raw_tags:
        if not isinstance(entry, dict) or set(entry) != {"matchedWord", "tags"}:
            raise NLParseFallbackError("invalid_schema")
        word = entry["matchedWord"]
        entry_tags = entry["tags"]
        if (not isinstance(word, str) or not word.strip() or len(word) > 64 or not word.isprintable()
                or not isinstance(entry_tags, list) or not 1 <= len(entry_tags) <= 4):
            raise NLParseFallbackError("invalid_schema")
        clean_tags: list[str] = []
        for tag in entry_tags:
            if not isinstance(tag, str):
                raise NLParseFallbackError("invalid_schema")
            if tag not in _VALID_KEY_TAG_KINDS:
                raise NLParseFallbackError("unknown_atom")
            if tag not in clean_tags:
                clean_tags.append(tag)
        tags.append({"matchedWord": word.strip(), "tags": clean_tags})

    result: dict[str, Any] = {"objectTypes": object_types, "keyTags": tags}
    start = raw.get("startTime")
    end = raw.get("endTime")
    time_tag = raw.get("timeTag")
    if start is not None or end is not None:
        if (type(start) is not int or type(end) is not int
                or start <= 0 or end <= start or end - start > _MAX_TIME_WINDOW_MS):
            raise NLParseFallbackError("invalid_schema")
        result["startTime"] = start
        result["endTime"] = end
        if time_tag is not None:
            if (not isinstance(time_tag, str) or not time_tag.strip()
                    or len(time_tag) > 64 or not time_tag.isprintable()):
                raise NLParseFallbackError("invalid_schema")
            result["timeTag"] = time_tag.strip()
    elif time_tag is not None:
        raise NLParseFallbackError("invalid_schema")
    return result


class NLQueryParser:
    """Optional model-based NL filter parser; always degrades to phrase tables on failure."""

    def __init__(self, config: dict[str, Any], *, lab: bool = False):
        hydrated = dict(config)
        if hydrated.get("api_key_file") and not hydrated.get("api_key"):
            try:
                hydrated["api_key"] = read_secret(hydrated["api_key_file"])
            except SecretFileError as exc:
                raise EmbeddingError("search.nl_parser.api_key_file is empty or invalid") from exc
        validated = validate_nl_parser_config(hydrated, lab=lab, require_api_key=True)
        self.timeout_seconds = validated["timeout_seconds"]
        provider_config = {k: v for k, v in validated.items() if k != "timeout_seconds"}
        self._provider = validate_inference_config(provider_config, lab=lab, require_api_key=True)
        self._session: aiohttp.ClientSession | None = None

    def _build_request(self, sentence: str, now_ms: int, zone: str) -> tuple[str, dict[str, str], dict[str, Any]]:
        resolved_zone, local_now, _ = _nl_time_anchors(now_ms, zone)
        system_prompt = _build_nl_parser_system_prompt(now_ms, resolved_zone)
        user = json.dumps({
            "query": sentence,
            "nowMs": now_ms,
            "localTime": local_now.isoformat(),
            "timezone": resolved_zone,
        }, ensure_ascii=False)
        provider = self._provider.provider
        model = self._provider.model
        if provider == "openai":
            payload: dict[str, Any] = {
                "model": model,
                "input": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user},
                ],
                "store": False,
                "stream": False,
                "max_output_tokens": 256,
                "temperature": 0,
            }
        elif provider == "anthropic":
            payload = {
                "model": model,
                "system": system_prompt,
                "max_tokens": 256,
                "temperature": 0,
                "messages": [{"role": "user", "content": user}],
            }
        elif provider == "ollama":
            payload = {
                "model": model,
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user},
                ],
                "stream": False,
                "format": "json",
                "options": {"num_predict": 256, "temperature": 0},
            }
        else:
            payload = {
                "model": model,
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user},
                ],
                "max_tokens": 256,
                "temperature": 0,
                "stream": False,
                "response_format": {"type": "json_object"},
            }
        return self._provider.url, dict(self._provider.headers), payload

    async def parse(self, sentence: str, now_ms: int, zone: str = "UTC") -> dict[str, Any]:
        if not isinstance(sentence, str) or not sentence.strip() or len(sentence) > 1024:
            raise NLParseFallbackError("invalid_schema")
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession(
                connector=ProviderConnector(),
                timeout=aiohttp.ClientTimeout(total=self.timeout_seconds),
                trust_env=False,
                cookie_jar=aiohttp.DummyCookieJar(),
            )
        cleaned = sentence.strip()
        url, headers, payload = self._build_request(cleaned, now_ms, zone)
        try:
            async with self._session.post(url, json=payload, headers=headers,
                                          allow_redirects=False) as response:
                if response.status != 200:
                    raise NLParseFallbackError("http_error")
                raw = bytearray()
                async for chunk in response.content.iter_chunked(16384):
                    raw.extend(chunk)
                    if len(raw) > _MAX_NL_PARSER_RESPONSE_BYTES:
                        raise NLParseFallbackError("invalid_json")
        except NLParseFallbackError:
            raise
        except (asyncio.TimeoutError, TimeoutError):
            raise NLParseFallbackError("timeout") from None
        except (aiohttp.ClientError, OSError):
            raise NLParseFallbackError("unreachable") from None
        try:
            envelope = json.loads(raw)
            content = self._provider.parse_response(envelope)
            parsed = json.loads(content)
        except (ValueError, TypeError, ProviderError):
            raise NLParseFallbackError("invalid_json") from None
        validated = validate_nl_parser_output(parsed)
        canonical_window = resolve_nl_time_window(cleaned, now_ms, zone)
        if canonical_window is not None:
            validated.update(canonical_window)
        return validated

    async def close(self) -> None:
        if self._session is not None:
            await self._session.close()
            self._session = None


MAX_SEARCH_IMAGE_BYTES = 5 * 1024 * 1024 + 65536   # Protect's upload limit is 5 MB


class SearchService:
    """Connect an adopted emulator to Protect's UCP4 query WebSocket."""

    def __init__(self, config: dict[str, Any], state_dir: Path, ssl_context: ssl.SSLContext | None = None,
                 media_ssl_context: ssl.SSLContext | None = None):
        self.config = config
        self.state_dir = Path(state_dir)
        self.ssl_context = ssl_context
        # Protect serves search-by-image uploads on its cameraHttps port (7444),
        # with the control-port certificate, not the 7443 search certificate.
        self.media_ssl_context = media_ssl_context or ssl_context
        self._media_session: aiohttp.ClientSession | None = None
        self.profile = config.get("search", {}).get("profile", PROFILE)
        self.embeddings = EmbeddingService(config.get("embeddings", {}))
        self.clip: clip.ClipClient | None = None
        if self.profile == clip.PROFILE and config.get("search", {}).get("enabled") is True:
            try:
                if (config.get('find_anything', {}).get('text_policy', 'literal') != 'literal'
                        and (self.state_dir / 'search-profile.json').exists()
                        and pinned_value(self.state_dir, 'tokenizer') is None):
                    raise clip.ClipError('Text policy changes require an explicit index migration')
                self.clip = clip.ClipClient(config.get("find_anything"),
                    require_encoding=pinned_value(self.state_dir, "encoding_required") is True)
            except clip.ClipError as exc:
                raise EmbeddingError(str(exc)) from exc
        nl_parser_cfg = config.get("search", {}).get("nl_parser")
        self.nl_parser: NLQueryParser | None = (
            NLQueryParser(nl_parser_cfg, lab=config.get("runtime", {}).get("mode") == "lab")
            if nl_parser_cfg is not None else None
        )
        self._task: asyncio.Task | None = None
        self._session: aiohttp.ClientSession | None = None
        self._stopping = asyncio.Event()
        deep = config.get("deep_understanding") if isinstance(config.get("deep_understanding"), dict) else {}
        if deep.get("rerank_server"):
            initial_rerank = rerank_status(
                enabled=False,
                reason="disabled" if deep.get("rerank_enabled") is False else "disabled",
                server=deep.get("rerank_server"),
                model=deep.get("rerank_model"),
            )
        else:
            initial_rerank = rerank_status(
                enabled=False, reason="not_configured", server=None, model=deep.get("rerank_model"),
            )
        self.status: dict[str, Any] = {"connected": False, "profile": self.profile, "last_error": None,
                                       "queries": 0, "query_failures": 0, "ignored_frames": 0,
                                       "image_queries": 0, "image_failures": {},
                                       "object_filters": 0, "time_filters": 0,
                                       "nl_parser_queries": 0, "nl_parser_fallbacks": {},
                                       "last_parsed_window": None,
                                       "rerank": initial_rerank,
                                       "last_query": {"kind": None, "outcome": "not_observed", "failure": None}}

    def _url(self) -> str:
        controller = self.config.get("controller", {})
        host = controller.get("host", "")
        if not isinstance(host, str) or not host or any(char in host for char in "/?#@"):
            raise ValueError("controller.host must be a hostname or IP address")
        if ":" in host and not host.startswith("["):
            host = f"[{host}]"
        port = int(controller.get("search_port", 7443))
        if not 1 <= port <= 65535:
            raise ValueError("Invalid controller search port")
        return f"wss://{host}:{port}/wss/nl-search/v1"

    def _timezone(self) -> str:
        """The console's timezone, as Protect sent it with updateTimezone."""
        try:
            zone = json.loads((self.state_dir / "device-state.json").read_text()).get("timezone")
        except (OSError, ValueError, AttributeError):
            zone = None
        return zone if isinstance(zone, str) and re.fullmatch(r"[A-Za-z0-9_+\-/]{1,64}", zone) else "UTC"

    async def _image_embedding(self, uri: Any) -> list[float]:
        """CLIP embedding of an image Protect stored for search by image.

        Protect 7.3.60 ``requestImageToVector`` sends ``IMAGE_SEARCH`` with
        ``imgUri`` = ``https://<console>:<cameraHttps>/internal/files/<RECOGNIZE_IMAGE>/<name>``
        to an AI processor advertising ``supportImageSearch`` and expects
        ``{imgEmbed: 768 values}``. Only that console route is fetched, over
        the pinned search connection; the image goes only to the local CLIP
        server and is not kept.
        """
        controller = self.config.get("controller", {})
        parsed = urlsplit(uri) if isinstance(uri, str) and len(uri) <= 2048 else None
        try:
            port = parsed.port if parsed is not None else None
        except ValueError:
            port = None
        if (parsed is None or parsed.scheme != "https" or parsed.hostname != controller.get("host")
                or port != int(controller.get("media_port", 7444))
                or parsed.username or parsed.password or parsed.query or parsed.fragment
                or not parsed.path.startswith("/internal/files/") or ".." in parsed.path
                or any(char.isspace() for char in uri)):
            raise ImageSearchError("uri")
        if self._media_session is None or self._media_session.closed:
            self._media_session = aiohttp.ClientSession(connector=VerifiedConnector(
                ssl_context=self.media_ssl_context or ssl.create_default_context(),
                expected_fingerprint=controller.get("expected_fingerprint")))
        headers = {"x-ident": self._mac().upper(), "x-type": "UP-AI-KEY", "x-sysid": "0xa5f0"}
        try:
            async with self._media_session.get(uri, headers=headers, allow_redirects=False,
                                         timeout=aiohttp.ClientTimeout(total=20)) as response:
                if response.status != 200:
                    raise ImageSearchError(f"http_{response.status // 100}xx")
                data = bytearray()
                async for chunk in response.content.iter_chunked(65536):
                    data.extend(chunk)
                    if len(data) > MAX_SEARCH_IMAGE_BYTES:
                        raise ImageSearchError("too_large")
        except ImageSearchError:
            raise
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError):
            raise ImageSearchError("fetch") from None
        data = bytes(data)
        if not data.startswith(b"\xff\xd8\xff"):
            if not data.startswith(b"\x89PNG\r\n\x1a\n"):
                raise ImageSearchError("format")
            data = await asyncio.to_thread(_png_to_jpeg, data)
        try:
            [vector] = await self.clip.embed_regions(data, [[0.0, 0.0, 1.0, 1.0]])
        except clip.ClipError as exc:
            if "768" in str(exc):
                raise ImageSearchError("image_width") from None
            raise ImageSearchError("clip") from None
        if not isinstance(vector, (list, tuple)) or len(vector) != clip.DIMENSIONS:
            raise ImageSearchError("image_width")
        return vector

    def _fingerprint(self) -> str | None:
        controller = self.config.get("controller", {})
        return controller.get("search_expected_fingerprint") or controller.get("expected_fingerprint")

    def _mac(self) -> str:
        mac = re.sub(r"[:-]", "", str(self.config.get("device", {}).get("mac", ""))).lower()
        if not re.fullmatch(r"[0-9a-f]{12}", mac):
            raise ValueError("device.mac must contain 12 hexadecimal digits")
        return mac

    def _identity(self, revision: str | None = None) -> dict[str, Any]:
        if self.clip is not None:
            identity = {"profile": clip.PROFILE, "model": clip.MODEL, "dimensions": clip.DIMENSIONS,
                        "backend": "local-clip-onnx", "source": self.clip.base, **self.clip.expected_encoding}
            if pinned_value(self.state_dir, "encoding_required") is True:
                identity["encoding_required"] = True
            revision = revision or pinned_value(self.state_dir, "revision")
            if revision:
                identity["revision"] = revision
            return identity
        return self.embeddings.identity

    def _check_profile(self) -> None:
        try:
            ensure_embedding_profile(self.state_dir, self._identity(), upgradable=UPGRADABLE_ENCODING)
            from .embedding_profile import _with_fingerprint
            self.status["encoder_profile_fingerprint"] = _with_fingerprint(self._identity())["fingerprint"]
            if self.embeddings.backend in ("http", "sentence-transformers"):
                from .embedding_profile import ensure_session_embedding_profile
                ensure_session_embedding_profile(self.state_dir, self.embeddings.identity,
                                                 legacy_root=self.clip is None)
                self.status["session_encoder_revision"] = self.embeddings.identity.get("revision")
                from .embedding_profile import _with_fingerprint
                self.status["session_encoder_profile_fingerprint"] = _with_fingerprint(self.embeddings.identity)["fingerprint"]
                if self.clip is None:
                    self.status["encoder_revision"] = self.embeddings.identity.get("revision")
        except EmbeddingProfileError as exc:
            raise EmbeddingError(str(exc)) from exc

    async def pin_revision(self) -> None:
        """Pin the CLIP weights revision in the profile and enforce it (#18).

        A profile without a revision (written before pinning existed) records
        the server's current revision once. After that, replies from other
        weights are refused until the index is rebuilt for them.
        """
        if self.clip is None or self.clip.expected_revision is not None:
            return
        pinned = pinned_value(self.state_dir, "revision")
        if pinned is None:
            served = await self.clip.revision()
            if served is None:
                raise EmbeddingError("CLIP server does not report a weights revision")
            try:
                ensure_embedding_profile(self.state_dir, self._identity(served),
                                         upgradable=("revision", *UPGRADABLE_ENCODING))
            except EmbeddingProfileError as exc:
                raise EmbeddingError(str(exc)) from exc
            pinned = served
        self.clip.expected_revision = pinned
        self.status["revision"] = pinned[:12]
        self.status["encoder_revision"] = pinned
        from .embedding_profile import _with_fingerprint
        self.status["encoder_profile_fingerprint"] = _with_fingerprint(self._identity(pinned))["fingerprint"]

    def validate_configuration(self) -> None:
        """Validate the enabled query service before any controller connection."""
        if self.config.get("search", {}).get("enabled", False) is not True:
            return
        if self.profile not in (PROFILE, clip.PROFILE):
            raise EmbeddingError("Search profile must be e5-session-v1 or clip-basic-v1")
        if self.profile == PROFILE and self.embeddings.backend not in ("http", "sentence-transformers"):
            raise EmbeddingError("Search requires a real embedding backend")
        self._url()
        self._mac()
        if self.ssl_context is not None:
            if self.ssl_context.verify_mode != ssl.CERT_REQUIRED:
                raise EmbeddingError("Search controller TLS must verify certificates")
            if not self.ssl_context.check_hostname and not self._fingerprint():
                raise EmbeddingError("Search controller TLS requires hostname verification or an explicit pin")
        self._check_profile()

    async def start(self) -> None:
        if self._task and not self._task.done():
            return
        if self.config.get("search", {}).get("enabled", False) is not True:
            self.status["last_error"] = "disabled"
            return
        self.validate_configuration()
        self._stopping.clear()
        self._task = asyncio.create_task(self._run(), name="aikey-search")

    async def stop(self) -> None:
        self._stopping.set()
        if self._task:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
            self._task = None
        if self._session:
            await self._session.close()
            self._session = None
        if self._media_session is not None:
            await self._media_session.close()
            self._media_session = None
        await self.embeddings.close()
        if self.clip is not None:
            await self.clip.close()
        if self.nl_parser is not None:
            await self.nl_parser.close()
        self.status["connected"] = False

    async def _run(self) -> None:
        delay = float(self.config.get("search", {}).get("reconnect_seconds", 5))
        delay = min(max(delay, 1), 60)
        connector = VerifiedConnector(
            ssl_context=self.ssl_context or ssl.create_default_context(),
            expected_fingerprint=self._fingerprint(),
        )
        self._session = aiohttp.ClientSession(
            connector=connector, timeout=aiohttp.ClientTimeout(total=None, sock_connect=10),
        )
        try:
            while not self._stopping.is_set():
                try:
                    await self.pin_revision()
                    async with self._session.ws_connect(
                        self._url(), headers={"x-ident": self._mac()}, protocols=("ucp4",),
                        heartbeat=30, max_msg_size=MAX_RESPONSE_BYTES,
                    ) as websocket:
                        self.status.update(connected=True, last_error=None)
                        await websocket.send_bytes(encode_message(
                            {"id": uuid.uuid4().hex, "type": "request", "timestamp": int(time.time() * 1000), "action": "echo"},
                            {"event": "echo"},
                        ))
                        async for incoming in websocket:
                            if incoming.type == aiohttp.WSMsgType.BINARY:
                                try:
                                    reply = await self.handle_message(incoming.data)
                                except ContractError:
                                    # One undecodable frame must not drop the query channel.
                                    self.status["ignored_frames"] += 1
                                    continue
                                if reply is not None:
                                    await websocket.send_bytes(reply)
                            elif incoming.type == aiohttp.WSMsgType.ERROR:
                                raise ConnectionError("Search WebSocket failed")
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    self.status["last_error"] = type(exc).__name__
                    LOG.warning("Search connection failed: %s", type(exc).__name__)
                finally:
                    self.status["connected"] = False
                try:
                    await asyncio.wait_for(self._stopping.wait(), timeout=delay)
                except asyncio.TimeoutError:
                    pass
        finally:
            await self._session.close()

    async def handle_message(self, wire: bytes) -> bytes | None:
        message = decode_message(wire)
        header, body = message.header, message.body
        if header.get("type") != "request":
            return None
        request_id = header.get("id")
        if not isinstance(request_id, str) or not request_id:
            raise ContractError("Query request has no id")
        reply = {"id": request_id, "type": "response", "timestamp": int(time.time() * 1000), "error": None, "errorCode": 0}
        try:
            if header.get("action") == "echo":
                result = body
            elif self.clip is not None and header.get("action") == "IMAGE_SEARCH":
                result = {"imgEmbed": await self._image_embedding(body.get("imgUri"))}
                self.status["image_queries"] += 1
            elif (self.clip is not None and header.get("action") == "NL_PARSE"
                  and body.get("model") == MODEL
                  and self.embeddings.backend in ("http", "sentence-transformers")):
                # Deep-mode session search (7.3.70 encodeSessionSearchQuery)
                # asks for a 384-value E5 query vector next to basic CLIP.
                from .embedding_profile import ensure_session_embedding_profile
                ensure_session_embedding_profile(self.state_dir, self.embeddings.identity)
                self.status["session_encoder_revision"] = self.embeddings.identity.get("revision")
                from .embedding_profile import _with_fingerprint
                self.status["session_encoder_profile_fingerprint"] = _with_fingerprint(self.embeddings.identity)["fingerprint"]
                vector = (await self.embeddings.encode_queries([body.get("querySentence")]))[0]
                result = {"keyTags": [], "objectTypes": [], "txtEmbed": vector, "model": MODEL,
                          "dim": DIMENSIONS, "exact_match": False}
                self.status["queries"] += 1
                self.status["session_queries"] = self.status.get("session_queries", 0) + 1
            elif self.clip is not None:
                # Basic Find Anything: Protect defaults model to clip-ViT-L-14.
                if header.get("action") != "NL_PARSE" or body.get("model", clip.MODEL) != clip.MODEL:
                    raise EmbeddingError("Only clip-ViT-L-14 NL_PARSE is supported by this profile")
                sentence = body.get("querySentence")
                try:
                    vector = await self.clip.embed_text(sentence)
                except clip.ClipError as exc:
                    raise EmbeddingError(str(exc)) from exc
                now_ms = int(time.time() * 1000)
                zone = self._timezone()
                if self.nl_parser is not None:
                    try:
                        parsed = await self.nl_parser.parse(sentence, now_ms, zone)
                        tags = parsed.pop("keyTags")
                        filters = parsed
                        self.status["nl_parser_queries"] += 1
                    except NLParseFallbackError as exc:
                        fallbacks = self.status["nl_parser_fallbacks"]
                        fallbacks[exc.reason] = fallbacks.get(exc.reason, 0) + 1
                        filters = parse_query_filters(sentence, now_ms, zone)
                        tags = key_tags(sentence)
                else:
                    filters = parse_query_filters(sentence, now_ms, zone)
                    tags = key_tags(sentence)
                result = {"keyTags": tags, "txtEmbed": vector,
                          "model": clip.MODEL, "dim": clip.DIMENSIONS, "exact_match": False,
                          **filters}
                self.status["queries"] += 1
                self.status["object_filters"] += bool(filters["objectTypes"])
                self.status["time_filters"] += "startTime" in filters
                self.status["last_parsed_window"] = (
                    {"start": filters["startTime"], "end": filters["endTime"]}
                    if "startTime" in filters and "endTime" in filters else None
                )
            else:
                if header.get("action") != "NL_PARSE" or body.get("model") != MODEL:
                    raise EmbeddingError("Only explicit multilingual-e5-small NL_PARSE is supported")
                vector = (await self.embeddings.encode_queries([body.get("querySentence")]))[0]
                result = {"keyTags": [], "objectTypes": [], "txtEmbed": vector, "model": MODEL,
                          "dim": DIMENSIONS, "exact_match": False}
                self.status["queries"] += 1
        except ImageSearchError as exc:
            record_query(self.status, "image", image_failure(exc.category))
            failures = self.status["image_failures"]
            failures[exc.category] = failures.get(exc.category, 0) + 1
            reply.update(error="Image search failed", errorCode=1)
            result = {}
        except EmbeddingError as exc:
            record_query(self.status, "text", "text_failed")
            self.status["query_failures"] += 1
            reply.update(error=str(exc), errorCode=1)
            result = {}
        wire_reply = encode_message(reply, result)
        if reply["errorCode"] == 0 and header.get("action") in {"NL_PARSE", "IMAGE_SEARCH"}:
            record_query(self.status, "image" if header["action"] == "IMAGE_SEARCH" else "text")
        return wire_reply
