"""Local fixture tests. Synthetic vectors here are never production fallbacks."""

import asyncio
from datetime import datetime
import json
import math
from pathlib import Path
import subprocess
import sys
import ssl
from types import SimpleNamespace
from unittest.mock import AsyncMock

from aiohttp import web
import pytest

from aikey import clip, search
from aikey.protocol import decode_message, encode_message
from aikey.search import (
    EmbeddingError, EmbeddingService, NLQueryParser, SearchService, normalize_embedding,
    parse_query_filters, resolve_nl_time_window,
)
from aikey.tls import ensure_identity_certificate, server_context


@pytest.fixture
async def embedding_api():
    seen = []

    async def embeddings(request):
        payload = await request.json()
        seen.append(payload)
        return web.json_response({"data": [
            {"index": index, "embedding": [3.0, 4.0] + [0.0] * 382}
            for index in reversed(range(len(payload["input"])))
        ]})

    app = web.Application()
    app.router.add_post("/v1/embeddings", embeddings)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]
    try:
        yield f"http://127.0.0.1:{port}", seen
    finally:
        await runner.cleanup()


async def test_http_encoder_uses_e5_prefixes_and_normalizes(embedding_api):
    url, seen = embedding_api
    service = EmbeddingService({"backend": "http", "base_url": url})
    try:
        queries = await service.encode_queries(["a red car", "a dog"])
        documents = await service.encode_documents(["A red car drives away."])
    finally:
        await service.close()
    assert seen[0]["input"] == ["query: a red car", "query: a dog"]
    assert seen[1]["input"] == ["passage: A red car drives away."]
    assert seen[0]["model"] == "multilingual-e5-small"
    assert queries[0][:2] == [0.6, 0.8]
    assert math.hypot(*documents[0]) == pytest.approx(1)


@pytest.mark.parametrize("vector", [
    [0.0] * 384, [1.0] * 768, [float("nan")] + [1.0] * 383,
    [True] + [1.0] * 383, [float("inf")] + [1.0] * 383,
    [10 ** 500] + [1.0] * 383,
])
def test_invalid_vectors_are_never_padded_or_faked(vector):
    with pytest.raises(EmbeddingError):
        normalize_embedding(vector)


async def test_missing_backend_fails_instead_of_returning_vectors():
    with pytest.raises(EmbeddingError, match="No embedding backend"):
        await EmbeddingService({}).encode_queries(["person"])


async def test_search_does_not_start_without_explicit_boolean_enablement(tmp_path):
    service = SearchService({"search": {"enabled": "false"}}, tmp_path)
    await service.start()
    assert service._task is None
    assert not (tmp_path / "search-profile.json").exists()


@pytest.mark.parametrize("result", [[], {"data": []}, {"model": "another-model", "data": []}])
async def test_invalid_http_shapes_raise_embedding_error(result):
    class Response:
        status = 200

        async def chunks(self, size):
            yield json.dumps(result).encode()

        @property
        def content(self):
            return SimpleNamespace(iter_chunked=self.chunks)

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

    service = EmbeddingService({"backend": "http", "base_url": "http://localhost:9000"})
    service._session = SimpleNamespace(closed=False, post=lambda *args, **kwargs: Response())
    with pytest.raises(EmbeddingError):
        await service.encode_queries(["vehicle"])


async def test_session_response_uses_requested_id_and_explicit_profile(tmp_path, embedding_api):
    url, _ = embedding_api
    service = SearchService({"embeddings": {"backend": "http", "base_url": url}}, tmp_path)
    try:
        response = await service.handle_message(encode_message(
            {"id": "query-1", "type": "request", "timestamp": 1, "action": "NL_PARSE"},
            {"querySentence": "red car", "model": "multilingual-e5-small"},
        ))
        message = decode_message(response)
        assert message.header["id"] == "query-1"
        assert message.header["errorCode"] == 0
        assert message.body["model"] == "multilingual-e5-small"
        assert len(message.body["txtEmbed"]) == 384
        assert message.body["exact_match"] is False
        assert message.body["keyTags"] == []
    finally:
        await service.stop()


@pytest.mark.parametrize("spanish,reference", [
    ("¿Un coche azul ayer?", "a blue car yesterday"),
    ("NIÑAS y camiones hoy", "children and trucks today"),
    ("Vehi\u0301culos y peatones esta semana", "vehicles and a pedestrian this week"),
    ("alguien con dos paquetes esta mañana", "someone with parcels this morning"),
    ("un gato y perros anoche", "a cat and dogs last night"),
    ("autobuses y pájaros hoy por la tarde", "a bus and birds this afternoon"),
    ("dos cajas de cartón esta noche", "two parcels this evening"),
    ("rostros la semana pasada", "faces last week"),
    ("MATRÍCULAS de motos", "a motorcycle with a license plate"),
    ("vehiculos con matriculas", "vehicles with a license plate"),
    ("pájaros, coches y autos hoy", "Autos und Vögel heute"),
])
def test_spanish_search_filters_match_existing_contract(spanish, reference):
    now_ms = 1_790_442_000_000
    expected = parse_query_filters(reference, now_ms, "Europe/Madrid")
    assert expected["objectTypes"]
    assert parse_query_filters(spanish, now_ms, "Europe/Madrid") == expected


@pytest.mark.parametrize("sentence", [
    "el cochecito junto a la cochera", "un personaje con carácter",
    "la caja de música", "para mañana", "ayeres", "antes de ayer",
])
def test_spanish_search_avoids_partial_words_and_ambiguous_dates(sentence):
    assert parse_query_filters(sentence, 1_790_442_000_000, "Europe/Madrid") == {"objectTypes": []}


def test_spanish_explicit_range_retains_only_object_filter():
    assert parse_query_filters("coches desde ayer hasta hoy", 1_790_442_000_000) == {
        "objectTypes": ["vehicle"],
    }


@pytest.mark.parametrize("now_utc,start_utc,end_utc", [
    ("2025-03-31T10:00:00Z", "2025-03-29T23:00:00Z", "2025-03-30T22:00:00Z"),
    ("2025-10-27T10:00:00Z", "2025-10-25T22:00:00Z", "2025-10-26T23:00:00Z"),
])
def test_spanish_yesterday_uses_console_midnights(now_utc, start_utc, end_utc):
    now, start, end = (int(datetime.fromisoformat(s).timestamp() * 1000)
                       for s in (now_utc, start_utc, end_utc))
    assert parse_query_filters("ayer", now, "Europe/Madrid") == {
        "objectTypes": [], "timeTag": "yesterday", "startTime": start, "endTime": end,
    }


async def test_spanish_nl_parse_preserves_encoder_input_and_alarm_tags(tmp_path, monkeypatch):
    (tmp_path / "device-state.json").write_text('{"timezone":"Europe/Madrid"}')
    service = SearchService({"search": {"enabled": True, "profile": "clip-basic-v1"},
                             "find_anything": {"clip_server": "http://127.0.0.1:8180"}}, tmp_path)
    sentence = "¿Un COCHE azul ayer?"
    vector = [1.0] + [0.0] * 767
    encode = AsyncMock(return_value=vector)
    monkeypatch.setattr(service.clip, "embed_text", encode)
    monkeypatch.setattr("aikey.search.time", SimpleNamespace(time=lambda: 1_790_442_000))
    try:
        reply = decode_message(await service.handle_message(encode_message(
            {"id": "spanish-query", "type": "request", "action": "NL_PARSE"},
            {"querySentence": sentence})))
    finally:
        await service.stop()
    encode.assert_awaited_once_with(sentence)
    assert reply.header["errorCode"] == 0
    assert reply.body["objectTypes"] == ["vehicle"] and reply.body["timeTag"] == "yesterday"
    assert (reply.body["startTime"], reply.body["endTime"]) == (1_790_287_200_000, 1_790_373_600_000)
    assert reply.body["txtEmbed"] == vector and reply.body["keyTags"] == []


@pytest.mark.parametrize("body", [
    {"querySentence": "person"},
    {"querySentence": "person", "model": "clip-ViT-L-14"},
    {"querySentence": "", "model": "multilingual-e5-small"},
])
async def test_unsupported_queries_have_error_without_fake_success(tmp_path, body):
    service = SearchService({}, tmp_path)
    response = await service.handle_message(encode_message(
        {"id": "unsupported", "type": "request", "timestamp": 1, "action": "NL_PARSE"}, body,
    ))
    message = decode_message(response)
    assert message.header["errorCode"] != 0
    assert "txtEmbed" not in message.body


async def test_api_failure_and_redirect_are_not_followed(tmp_path):
    visited = []

    async def rejected(request):
        return web.Response(status=302, headers={"Location": "/secret"})

    async def secret(request):
        visited.append(True)
        return web.json_response({"data": []})

    app = web.Application()
    app.router.add_post("/v1/embeddings", rejected)
    app.router.add_route("*", "/secret", secret)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]
    service = EmbeddingService({"backend": "http", "base_url": f"http://127.0.0.1:{port}"})
    try:
        with pytest.raises(EmbeddingError, match="HTTP 302"):
            await service.encode_queries(["car"])
        assert not visited
    finally:
        await service.close()
        await runner.cleanup()


@pytest.mark.parametrize("url", [
    "https://user:secret@embeddings.example/v1",
    "https://embeddings.example/v1?token=secret",
    "https://embeddings.example/v1#fragment",
    "https://embeddings.example/v1%2fhidden",
    "https://embeddings.example/v1\\hidden",
])
def test_embedding_endpoint_rejects_credential_and_ambiguous_urls(url):
    service = EmbeddingService({"backend": "http", "endpoint": url, "allow_remote": True})
    with pytest.raises(EmbeddingError, match="valid local embedding API URL"):
        service.identity


def test_embedding_endpoint_requires_explicit_remote_and_plain_http_opt_ins():
    with pytest.raises(EmbeddingError, match="allow_remote"):
        EmbeddingService({
            "backend": "http", "base_url": "https://embeddings.example/v1"
        }).identity
    with pytest.raises(EmbeddingError, match="HTTPS"):
        EmbeddingService({
            "backend": "http", "base_url": "http://192.0.2.20:8080/v1",
            "allow_remote": True,
        }).identity
    identity = EmbeddingService({
        "backend": "http", "base_url": "http://192.0.2.20:8080/v1",
        "allow_remote": True, "allow_insecure_http": True,
    }).identity
    assert identity["source"] == "http://192.0.2.20:8080/v1/embeddings"


async def test_profile_change_requires_reconciliation(tmp_path):
    original = SearchService({"embeddings": {"backend": "http", "base_url": "http://localhost:9000"}}, tmp_path)
    original._check_profile()
    stored = json.loads((tmp_path / "search-profile.json").read_text())
    assert "fingerprint" in stored
    changed = SearchService({"embeddings": {"backend": "http", "base_url": "http://localhost:9001"}}, tmp_path)
    with pytest.raises(EmbeddingError, match="profile changed"):
        changed._check_profile()


async def test_local_encoder_is_lazy_local_only_and_uses_same_prefixes(tmp_path, monkeypatch):
    calls = []

    class LocalFixtureModel:
        def __init__(self, path, **kwargs):
            calls.append((path, kwargs))

        def encode(self, texts, **kwargs):
            calls.append((texts, kwargs))
            return SimpleNamespace(tolist=lambda: [[1.0] + [0.0] * 383 for _ in texts])

    monkeypatch.setitem(sys.modules, "sentence_transformers", SimpleNamespace(SentenceTransformer=LocalFixtureModel))
    service = EmbeddingService({"backend": "sentence-transformers", "model_path": str(tmp_path)})
    assert not calls
    result = await service.encode_documents(["person enters"])
    assert len(result[0]) == 384
    assert calls[0][1]["local_files_only"] is True
    assert calls[0][1]["trust_remote_code"] is False
    assert calls[1][0] == ["passage: person enters"]
    assert calls[1][1]["prompt"] == ""
    assert service._model.max_seq_length == 512


async def test_websocket_registration_and_real_http_adapter(tmp_path, embedding_api):
    url, seen = embedding_api
    received = asyncio.get_running_loop().create_future()

    async def handler(request):
        assert request.headers["x-ident"] == "020000000001"
        websocket = web.WebSocketResponse(protocols=("ucp4",))
        await websocket.prepare(request)
        registration = decode_message((await websocket.receive()).data)
        assert registration.header["action"] == "echo"
        await websocket.send_bytes(encode_message(
            {"id": "native-query", "type": "request", "timestamp": 1, "action": "NL_PARSE"},
            {"querySentence": "vehicle exits", "model": "multilingual-e5-small"},
        ))
        received.set_result(decode_message((await websocket.receive()).data))
        await websocket.close()
        return websocket

    app = web.Application()
    app.router.add_get("/wss/nl-search/v1", handler)
    runner = web.AppRunner(app)
    await runner.setup()
    cert, _ = ensure_identity_certificate(tmp_path, "020000000001")
    site = web.TCPSite(runner, "127.0.0.1", 0, ssl_context=server_context(tmp_path))
    await site.start()
    port = site._server.sockets[0].getsockname()[1]
    service = SearchService({"search": {"enabled": True}, "device": {"mac": "02:00:00:00:00:01"},
                             "controller": {"host": "127.0.0.1", "search_port": port},
                             "embeddings": {"backend": "http", "base_url": url}}, tmp_path,
                            ssl.create_default_context(cafile=cert))
    try:
        await service.start()
        reply = await asyncio.wait_for(received, timeout=3)
        assert reply.header["id"] == "native-query"
        assert len(reply.body["txtEmbed"]) == 384
        assert seen[0]["input"] == ["query: vehicle exits"]
    finally:
        await service.stop()
        await runner.cleanup()


def test_postgres_script_syntax_and_address_rejection(tmp_path):
    script = Path(__file__).resolve().parents[1] / "deployment/postgres/entrypoint.sh"
    assert subprocess.run(["bash", "-n", str(script)], capture_output=True).returncode == 0
    for address in ("0.0.0.0/0", "127.0.0.1\ntrust", "256.1.1.1", "192.168.001.1"):
        result = subprocess.run(["bash", str(script)], env={
            "PATH": "/usr/bin:/bin", "CONSOLE_IP": address,
            "POSTGRES_PASSWORD_FILE": "/missing", "POSTGRES_TLS_CERT_FILE": "/missing",
            "POSTGRES_TLS_KEY_FILE": "/missing",
        }, capture_output=True, text=True)
        assert result.returncode != 0
        assert "IPv4" in result.stderr or "CONSOLE_IP" in result.stderr


async def test_query_failure_is_visible_while_transport_connected_and_success_recovers(tmp_path, embedding_api):
    url, _ = embedding_api
    service = SearchService({'embeddings': {'backend': 'http', 'base_url': url}}, tmp_path)
    service.status['connected'] = True
    assert service.status['last_query']['outcome'] == 'not_observed'
    original = service.embeddings.encode_queries
    async def fail(_):
        raise EmbeddingError('CANARY-private-backend-detail')
    service.embeddings.encode_queries = fail
    def wire(action, body):
        return encode_message({'id': 'synthetic-status', 'type': 'request', 'timestamp': 1,
                               'action': action}, body)
    request = wire('NL_PARSE', {'querySentence': 'synthetic object', 'model': 'multilingual-e5-small'})
    try:
        failed = decode_message(await service.handle_message(request))
        assert failed.header['errorCode'] == 1 and failed.body == {}
        assert service.status['connected'] is True and service.status['last_error'] is None
        assert service.status['last_query'] == {'kind': 'text', 'outcome': 'failed', 'failure': 'text_failed'}
        assert 'CANARY' not in json.dumps(service.status)
        await service.handle_message(wire('echo', {'hello': 'synthetic'}))
        assert service.status['last_query']['outcome'] == 'failed'
        service.embeddings.encode_queries = original
        succeeded = decode_message(await service.handle_message(request))
        assert succeeded.header['errorCode'] == 0 and len(succeeded.body['txtEmbed']) == 384
        assert service.status['last_query'] == {'kind': 'text', 'outcome': 'succeeded', 'failure': None}
        assert service.status['query_failures'] == 1 and service.status['queries'] == 1
    finally:
        await service.stop()


@pytest.mark.parametrize("instant,query,tag,hours", [
    ("2026-03-29T01:30:00+00:00", "person last hour", "last_hour", 1),
    ("2026-03-29T01:30:00+00:00", "car in the past 3 hours", "last_hours", 3),
    ("2026-10-25T01:30:00+00:00", "person letzten Stunde", "last_hour", 1),
    ("2026-10-25T01:30:00+00:00", "car in the last 3 hours", "last_hours", 3),
])
async def test_nl_parse_relative_hours_cross_dst(tmp_path, monkeypatch, instant, query, tag, hours):
    from datetime import datetime
    from unittest.mock import AsyncMock

    from aikey import clip, search

    now = datetime.fromisoformat(instant).timestamp()
    monkeypatch.setattr(search, "time", SimpleNamespace(time=lambda: now))
    (tmp_path / "device-state.json").write_text(json.dumps({"timezone": "Europe/Berlin"}))
    options = {"search": {"enabled": True, "profile": clip.PROFILE},
               "find_anything": {"clip_server": "http://127.0.0.1:8180"}}
    service = SearchService(options, tmp_path)
    monkeypatch.setattr(service.clip, "embed_text", AsyncMock(return_value=[1.0] + [0.0] * 767))
    try:
        response = decode_message(await service.handle_message(encode_message(
            {"id": "q1", "type": "request", "action": "NL_PARSE", "timestamp": 1},
            {"querySentence": query, "model": clip.MODEL})))
    finally:
        await service.stop()
    assert response.header["errorCode"] == 0
    assert response.body["timeTag"] == tag
    assert response.body["endTime"] == int(now * 1000)
    assert response.body["endTime"] - response.body["startTime"] == hours * 3_600_000


async def test_nl_parser_derives_evidenced_filters_and_preserves_query(tmp_path, monkeypatch):
    from aikey import clip, search

    seen = []
    now_s = 1_790_442_000
    now_ms = int(now_s * 1000)

    async def completions(request):
        seen.append(await request.json())
        reply = {
            "objectTypes": ["vehicle", "person"],
            "keyTags": [{"matchedWord": "delivery", "tags": ["package"]}],
            "timeTag": "yesterday",
        }
        return web.json_response({"choices": [{
            "finish_reason": "stop",
            "message": {"content": json.dumps(reply)},
        }]})

    app = web.Application()
    app.router.add_post("/v1/chat/completions", completions)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]

    options = {
        "search": {
            "enabled": True,
            "profile": clip.PROFILE,
            "nl_parser": {
                "provider": "openai-compatible",
                "model": "synthetic-nl-model",
                "base_url": f"http://127.0.0.1:{port}/v1",
                "timeout_seconds": 3,
            },
        },
        "find_anything": {"clip_server": "http://127.0.0.1:8180"},
    }
    (tmp_path / "device-state.json").write_text('{"timezone":"Europe/Madrid"}')
    service = SearchService(options, tmp_path)
    vector = [1.0] + [0.0] * 767
    encode = AsyncMock(return_value=vector)
    monkeypatch.setattr(service.clip, "embed_text", encode)
    monkeypatch.setattr(search, "time", SimpleNamespace(time=lambda: now_s))
    expected_yesterday = parse_query_filters("yesterday", now_ms, "Europe/Madrid")
    try:
        response = decode_message(await service.handle_message(encode_message(
            {"id": "nl-1", "type": "request", "timestamp": 1, "action": "NL_PARSE"},
            {"querySentence": "delivery van yesterday"},
        )))
        assert response.header["errorCode"] == 0
        assert response.body["objectTypes"] == ["vehicle", "person"]
        assert response.body["keyTags"] == [{"matchedWord": "delivery", "tags": ["package"]}]
        assert (response.body["startTime"], response.body["endTime"]) == (
            expected_yesterday["startTime"],
            expected_yesterday["endTime"],
        )
        assert response.body["timeTag"] == "yesterday"
        assert response.body["txtEmbed"] == vector
        encode.assert_awaited_once_with("delivery van yesterday")
        assert len(seen) == 1 and seen[0]["model"] == "synthetic-nl-model"
        assert service.status["nl_parser_queries"] == 1
        assert service.status["nl_parser_fallbacks"] == {}
    finally:
        await service.stop()
        await runner.cleanup()


@pytest.mark.parametrize("mode,expected_reason", [
    ("http_500", "http_error"),
    ("bad_json", "invalid_json"),
    ("extra_field", "invalid_schema"),
    ("unknown_object", "unknown_atom"),
    ("unknown_tag", "unknown_atom"),
    ("bad_window", "invalid_schema"),
    ("timeout", "timeout"),
])
async def test_nl_parser_failures_degrade_to_phrase_tables(tmp_path, monkeypatch, mode, expected_reason):
    from aikey import clip, search

    async def completions(request):
        if mode == "http_500":
            return web.Response(status=500, text="boom")
        if mode == "timeout":
            await asyncio.sleep(0.5)
            return web.json_response({})
        if mode == "bad_json":
            content = "not json at all"
        elif mode == "extra_field":
            content = json.dumps({"objectTypes": ["vehicle"], "vehicleColor": "red"})
        elif mode == "unknown_object":
            content = json.dumps({"objectTypes": ["bicycle"]})
        elif mode == "unknown_tag":
            content = json.dumps({"objectTypes": ["vehicle"],
                                  "keyTags": [{"matchedWord": "red", "tags": ["red"]}]})
        else:
            content = json.dumps({"objectTypes": ["vehicle"], "startTime": 2000, "endTime": 1000})
        return web.json_response({"choices": [{
            "finish_reason": "stop",
            "message": {"content": content},
        }]})

    app = web.Application()
    app.router.add_post("/v1/chat/completions", completions)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]

    options = {
        "search": {
            "enabled": True,
            "profile": clip.PROFILE,
            "nl_parser": {
                "provider": "openai-compatible",
                "model": "synthetic-nl-model",
                "base_url": f"http://127.0.0.1:{port}/v1",
                "timeout_seconds": 0.1 if mode == "timeout" else 3,
            },
        },
        "find_anything": {"clip_server": "http://127.0.0.1:8180"},
    }
    service = SearchService(options, tmp_path)
    vector = [1.0] + [0.0] * 767
    monkeypatch.setattr(service.clip, "embed_text", AsyncMock(return_value=vector))
    monkeypatch.setattr(search, "time", SimpleNamespace(time=lambda: 1_790_442_000))
    try:
        response = decode_message(await service.handle_message(encode_message(
            {"id": f"fb-{mode}", "type": "request", "timestamp": 1, "action": "NL_PARSE"},
            {"querySentence": "a car yesterday"},
        )))
        assert response.header["errorCode"] == 0
        assert response.body["objectTypes"] == ["vehicle"]
        assert response.body["timeTag"] == "yesterday"
        assert response.body["txtEmbed"] == vector
        assert service.status["nl_parser_queries"] == 0
        assert service.status["nl_parser_fallbacks"] == {expected_reason: 1}
    finally:
        await service.stop()
        await runner.cleanup()


def test_nl_parser_openai_gpt6_luna_disables_reasoning():
    parser = NLQueryParser({"provider": "openai", "model": "gpt-6-luna",
                            "api_key": "synthetic-fixture-secret", "allow_remote": True})
    url, _, payload = parser._build_request("person on the driveway", 1766000000000,
                                            "America/New_York")
    assert url == "https://api.openai.com/v1/responses"
    assert payload["model"] == "gpt-6-luna"
    assert payload["max_output_tokens"] == 256
    assert payload["reasoning"] == {"effort": "none"}


def test_nl_parser_config_rejects_inline_key_and_bad_timeout(tmp_path):
    from aikey.config import ConfigError, defaults, validate_config

    cfg = defaults(tmp_path / "state", "020000000001")
    cfg["search"]["nl_parser"] = {
        "provider": "openai-compatible", "model": "m",
        "base_url": "http://127.0.0.1:11434/v1", "api_key": "inline-secret",
    }
    with pytest.raises(ConfigError, match="api_key_file"):
        validate_config(cfg)

    cfg["search"]["nl_parser"] = {
        "provider": "openai-compatible", "model": "m",
        "base_url": "http://127.0.0.1:11434/v1", "timeout_seconds": 0,
    }
    with pytest.raises(ConfigError, match="timeout_seconds"):
        validate_config(cfg)


async def test_image_search_instrumentation_success_fetch_width_and_non_image(tmp_path, monkeypatch):
    import aiohttp
    from aikey import clip

    options = {
        "search": {"enabled": True, "profile": clip.PROFILE},
        "find_anything": {"clip_server": "http://127.0.0.1:8180"},
        "controller": {"host": "10.77.0.1"},
        "device": {"mac": "02:00:00:00:00:a1"},
    }
    uri = "https://10.77.0.1:7444/internal/files/recognizeImage/synthetic.jpg"
    jpeg = b"\xff\xd8\xff\xe0" + b"\x00" * 16

    class FakeResponse:
        def __init__(self, body=jpeg, status=200):
            self.body = body
            self.status = status
            self.content = SimpleNamespace(iter_chunked=self._chunks)

        async def _chunks(self, size):
            yield self.body

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

    class FakeMediaSession:
        closed = False

        def __init__(self, *, fail_fetch=False):
            self.fail_fetch = fail_fetch

        def get(self, url, **kwargs):
            if self.fail_fetch:
                raise aiohttp.ClientConnectionError("unreachable")
            return FakeResponse()

        async def close(self):
            pass

    def image_req(req_id):
        return encode_message(
            {"id": req_id, "type": "request", "timestamp": 1, "action": "IMAGE_SEARCH"},
            {"imgUri": uri},
        )

    service = SearchService(options, tmp_path)
    try:
        # Non-image actions must not touch image counters
        await service.handle_message(encode_message(
            {"id": "echo-1", "type": "request", "timestamp": 1, "action": "echo"}, {"ok": True}))
        monkeypatch.setattr(service.clip, "embed_text", AsyncMock(return_value=[1.0] + [0.0] * 767))
        await service.handle_message(encode_message(
            {"id": "nl-1", "type": "request", "timestamp": 1, "action": "NL_PARSE"},
            {"querySentence": "a person"}))
        assert service.status["image_queries"] == 0 and service.status["image_failures"] == {}

        # Success: increments image_queries exactly once
        service._media_session = FakeMediaSession()
        monkeypatch.setattr(service.clip, "embed_regions",
                            AsyncMock(return_value=[[1.0] + [0.0] * 767]))
        ok = decode_message(await service.handle_message(image_req("img-ok")))
        assert ok.header["errorCode"] == 0 and len(ok.body["imgEmbed"]) == 768
        assert service.status["image_queries"] == 1 and service.status["image_failures"] == {}
        assert service.status["last_query"] == {"kind": "image", "outcome": "succeeded", "failure": None}

        # Fetch failure: fixed category, no URI leaked
        service._media_session = FakeMediaSession(fail_fetch=True)
        failed_fetch = decode_message(await service.handle_message(image_req("img-fetch")))
        assert failed_fetch.header["errorCode"] == 1 and failed_fetch.body == {}
        assert service.status["image_queries"] == 1
        assert service.status["image_failures"] == {"fetch": 1}
        assert service.status["last_query"] == {
            "kind": "image", "outcome": "failed", "failure": "image_fetch"}
        assert "synthetic.jpg" not in json.dumps(service.status)

        # Wrong-width embedding (ClipError from normalize and direct wrong-width vector) -> image_width
        service._media_session = FakeMediaSession()
        monkeypatch.setattr(
            service.clip, "embed_regions",
            AsyncMock(side_effect=clip.ClipError("CLIP ViT-L/14 embeddings have exactly 768 values")),
        )
        bad_w1 = decode_message(await service.handle_message(image_req("img-w1")))
        assert bad_w1.header["errorCode"] == 1 and bad_w1.body == {}
        monkeypatch.setattr(service.clip, "embed_regions", AsyncMock(return_value=[[1.0] * 384]))
        bad_w2 = decode_message(await service.handle_message(image_req("img-w2")))
        assert bad_w2.header["errorCode"] == 1 and bad_w2.body == {}
        assert service.status["image_queries"] == 1
        assert service.status["image_failures"] == {"fetch": 1, "image_width": 2}
        assert service.status["last_query"] == {
            "kind": "image", "outcome": "failed", "failure": "image_width"}
    finally:
        await service.stop()


@pytest.mark.parametrize("phrase,expected_start_iso,expected_end_iso,expected_tag", [
    ("person today", "2026-12-03T00:00:00-05:00", "2026-12-04T00:00:00-05:00", "today"),
    ("cars on the street yesterday", "2026-12-02T00:00:00-05:00", "2026-12-03T00:00:00-05:00", "yesterday"),
    ("delivery tomorrow", "2026-12-04T00:00:00-05:00", "2026-12-05T00:00:00-05:00", "tomorrow"),
    ("person this morning", "2026-12-03T00:00:00-05:00", "2026-12-03T12:00:00-05:00", "this_morning"),
    ("vehicle in the street this afternoon", "2026-12-03T12:00:00-05:00", "2026-12-03T18:00:00-05:00", "this_afternoon"),
    ("a person walking this evening", "2026-12-03T18:00:00-05:00", "2026-12-04T00:00:00-05:00", "this_evening"),
    ("vehicle last night", "2026-12-02T20:00:00-05:00", "2026-12-03T06:00:00-05:00", "last_night"),
    ("someone at the front door at 7pm", "2026-12-03T18:30:00-05:00", "2026-12-03T19:30:00-05:00", "explicit_time"),
    ("car at 7:30pm yesterday", "2026-12-02T19:00:00-05:00", "2026-12-02T20:00:00-05:00", "explicit_time"),
    ("person 2 hours ago", "2026-12-03T13:15:00-05:00", "2026-12-03T15:15:00-05:00", "last_hours"),
    ("vehicle 3 days ago", "2026-11-30T00:00:00-05:00", "2026-12-01T00:00:00-05:00", "days_ago"),
    ("parcel at the side door yesterday afternoon", "2026-12-02T12:00:00-05:00", "2026-12-02T18:00:00-05:00", "yesterday_afternoon"),
    ("a neighbour wheeling bins out yesterday evening", "2026-12-02T18:00:00-05:00", "2026-12-03T00:00:00-05:00", "yesterday_evening"),
    ("person around 8 in the evening", "2026-12-03T19:30:00-05:00", "2026-12-03T20:30:00-05:00", "explicit_time"),
    ("someone right before midnight", "2026-12-03T23:30:00-05:00", "2026-12-04T00:00:00-05:00", "midnight"),
    ("person after midnight", "2026-12-03T00:00:00-05:00", "2026-12-03T00:30:00-05:00", "after_midnight"),
    ("delivery at midday", "2026-12-03T11:00:00-05:00", "2026-12-03T13:00:00-05:00", "midday"),
    ("person at noon", "2026-12-03T11:00:00-05:00", "2026-12-03T13:00:00-05:00", "midday"),
    ("vehicle at dawn", "2026-12-03T05:00:00-05:00", "2026-12-03T07:00:00-05:00", "dawn"),
    ("person at sunrise", "2026-12-03T05:00:00-05:00", "2026-12-03T07:00:00-05:00", "dawn"),
    ("person at dusk", "2026-12-03T18:00:00-05:00", "2026-12-04T00:00:00-05:00", "evening"),
    ("car after dark", "2026-12-03T18:00:00-05:00", "2026-12-04T00:00:00-05:00", "evening"),
])
async def test_nl_parser_time_window_rules_and_prompt_anchor(
    tmp_path, monkeypatch, phrase, expected_start_iso, expected_end_iso, expected_tag,
):
    from aikey import clip, search

    frozen_now_s = datetime.fromisoformat("2026-12-03T15:15:00-05:00").timestamp()
    frozen_now_ms = int(frozen_now_s * 1000)
    expected_start = int(datetime.fromisoformat(expected_start_iso).timestamp() * 1000)
    expected_end = int(datetime.fromisoformat(expected_end_iso).timestamp() * 1000)
    seen = []

    async def completions(request):
        body = await request.json()
        seen.append(body)
        # Even if the model omits startTime/endTime, anchored resolution guarantees exact bounds.
        return web.json_response({"choices": [{
            "finish_reason": "stop",
            "message": {"content": json.dumps({"objectTypes": ["person"]})},
        }]})

    app = web.Application()
    app.router.add_post("/v1/chat/completions", completions)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]

    (tmp_path / "device-state.json").write_text(json.dumps({"timezone": "America/New_York"}))
    options = {
        "search": {
            "enabled": True,
            "profile": clip.PROFILE,
            "nl_parser": {
                "provider": "openai-compatible",
                "model": "synthetic-nl-model",
                "base_url": f"http://127.0.0.1:{port}/v1",
                "timeout_seconds": 3,
            },
        },
        "find_anything": {"clip_server": "http://127.0.0.1:8180"},
    }
    service = SearchService(options, tmp_path)
    monkeypatch.setattr(service.clip, "embed_text", AsyncMock(return_value=[1.0] + [0.0] * 767))
    monkeypatch.setattr(search, "time", SimpleNamespace(time=lambda: frozen_now_s))
    try:
        reply = decode_message(await service.handle_message(encode_message(
            {"id": "tw-1", "type": "request", "timestamp": 1, "action": "NL_PARSE"},
            {"querySentence": phrase},
        )))
        assert reply.header["errorCode"] == 0
        assert reply.body["startTime"] == expected_start
        assert reply.body["endTime"] == expected_end
        assert reply.body["timeTag"] == expected_tag
        assert set(reply.body) <= {
            "keyTags", "objectTypes", "txtEmbed", "model", "dim",
            "exact_match", "startTime", "endTime", "timeTag",
        }
        assert service.status["time_filters"] == 1
        assert service.status["last_parsed_window"] == {"start": expected_start, "end": expected_end}
        assert seen[0]["temperature"] == 0
        sys_prompt = seen[0]["messages"][0]["content"]
        assert str(frozen_now_ms) in sys_prompt and "America/New_York" in sys_prompt
    finally:
        await service.stop()
        await runner.cleanup()


async def test_nl_parser_determinism_no_time_and_out_of_bounds_fallback(tmp_path, monkeypatch):
    from aikey import clip, search

    frozen_now_s = datetime.fromisoformat("2026-12-03T15:15:00-05:00").timestamp()
    mode = {"reply": {"objectTypes": ["vehicle"]}}

    async def completions(request):
        return web.json_response({"choices": [{
            "finish_reason": "stop",
            "message": {"content": json.dumps(mode["reply"])},
        }]})

    app = web.Application()
    app.router.add_post("/v1/chat/completions", completions)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]

    (tmp_path / "device-state.json").write_text(json.dumps({"timezone": "America/New_York"}))
    options = {
        "search": {
            "enabled": True,
            "profile": clip.PROFILE,
            "nl_parser": {
                "provider": "openai-compatible",
                "model": "synthetic-nl-model",
                "base_url": f"http://127.0.0.1:{port}/v1",
                "timeout_seconds": 3,
            },
        },
        "find_anything": {"clip_server": "http://127.0.0.1:8180"},
    }
    service = SearchService(options, tmp_path)
    monkeypatch.setattr(service.clip, "embed_text", AsyncMock(return_value=[1.0] + [0.0] * 767))
    monkeypatch.setattr(search, "time", SimpleNamespace(time=lambda: frozen_now_s))
    try:
        # 1. Determinism: same input parsed 3x -> identical output
        replies = []
        for i in range(3):
            msg = decode_message(await service.handle_message(encode_message(
                {"id": f"det-{i}", "type": "request", "timestamp": 1, "action": "NL_PARSE"},
                {"querySentence": "vehicle last night"},
            )))
            replies.append(msg.body)
        assert replies[0] == replies[1] == replies[2]
        assert service.status["time_filters"] == 3
        assert service.status["last_parsed_window"] == {
            "start": replies[0]["startTime"], "end": replies[0]["endTime"],
        }

        # 2. No time expression -> no window, no timeTag, last_parsed_window is None
        no_time = decode_message(await service.handle_message(encode_message(
            {"id": "notime", "type": "request", "timestamp": 1, "action": "NL_PARSE"},
            {"querySentence": "a vehicle in the driveway"},
        )))
        assert no_time.header["errorCode"] == 0
        assert "startTime" not in no_time.body
        assert "endTime" not in no_time.body
        assert "timeTag" not in no_time.body
        assert service.status["last_parsed_window"] is None

        # 3. Out-of-bounds window (> _MAX_TIME_WINDOW_MS) -> invalid_schema fallback, query succeeds
        mode["reply"] = {
            "objectTypes": ["vehicle"],
            "startTime": 1_700_000_000_000,
            "endTime": 1_700_000_000_000 + search._MAX_TIME_WINDOW_MS + 1000,
        }
        oob = decode_message(await service.handle_message(encode_message(
            {"id": "oob", "type": "request", "timestamp": 1, "action": "NL_PARSE"},
            {"querySentence": "car yesterday"},
        )))
        assert oob.header["errorCode"] == 0 and oob.body["objectTypes"] == ["vehicle"]
        assert service.status["nl_parser_fallbacks"] == {"invalid_schema": 1}

        # 4. Inverted window (end <= start) -> invalid_schema fallback, query succeeds
        mode["reply"] = {
            "objectTypes": ["vehicle"],
            "startTime": 1_790_400_000_000,
            "endTime": 1_790_300_000_000,
        }
        inv = decode_message(await service.handle_message(encode_message(
            {"id": "inv", "type": "request", "timestamp": 1, "action": "NL_PARSE"},
            {"querySentence": "car yesterday"},
        )))
        assert inv.header["errorCode"] == 0 and inv.body["objectTypes"] == ["vehicle"]
        assert service.status["nl_parser_fallbacks"] == {"invalid_schema": 2}
    finally:
        await service.stop()
        await runner.cleanup()


async def test_nl_parser_rule_id_resolution_and_negative_precedence(tmp_path, monkeypatch):
    from aikey import clip, search

    frozen_now_s = datetime.fromisoformat("2026-12-03T15:15:00-05:00").timestamp()
    model_reply = {"objectTypes": ["person"], "timeTag": "midday"}

    async def completions(request):
        return web.json_response({"choices": [{
            "finish_reason": "stop",
            "message": {"content": json.dumps(model_reply)},
        }]})

    app = web.Application()
    app.router.add_post("/v1/chat/completions", completions)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]

    (tmp_path / "device-state.json").write_text(json.dumps({"timezone": "America/New_York"}))
    options = {
        "search": {
            "enabled": True,
            "profile": clip.PROFILE,
            "nl_parser": {
                "provider": "openai-compatible",
                "model": "synthetic-nl-model",
                "base_url": f"http://127.0.0.1:{port}/v1",
                "timeout_seconds": 3,
            },
        },
        "find_anything": {"clip_server": "http://127.0.0.1:8180"},
    }
    service = SearchService(options, tmp_path)
    monkeypatch.setattr(service.clip, "embed_text", AsyncMock(return_value=[1.0] + [0.0] * 767))
    monkeypatch.setattr(search, "time", SimpleNamespace(time=lambda: frozen_now_s))
    try:
        # 1. Model emits only rule id (no epoch arithmetic) -> code computes exact bounds
        lunch = decode_message(await service.handle_message(encode_message(
            {"id": "rule-id", "type": "request", "timestamp": 1, "action": "NL_PARSE"},
            {"querySentence": "someone around lunchtime"},
        )))
        assert lunch.header["errorCode"] == 0
        assert lunch.body["startTime"] == int(datetime.fromisoformat("2026-12-03T11:00:00-05:00").timestamp() * 1000)
        assert lunch.body["endTime"] == int(datetime.fromisoformat("2026-12-03T13:00:00-05:00").timestamp() * 1000)
        assert lunch.body["timeTag"] == "midday"

        # 2. Negative: "yesterday afternoon" must NOT equal the whole day
        model_reply.clear()
        model_reply.update({"objectTypes": ["package"], "timeTag": "yesterday"})
        yday_aft = decode_message(await service.handle_message(encode_message(
            {"id": "neg-yday", "type": "request", "timestamp": 1, "action": "NL_PARSE"},
            {"querySentence": "parcel at the side door yesterday afternoon"},
        )))
        whole_day = (
            int(datetime.fromisoformat("2026-12-02T00:00:00-05:00").timestamp() * 1000),
            int(datetime.fromisoformat("2026-12-03T00:00:00-05:00").timestamp() * 1000),
        )
        assert (yday_aft.body["startTime"], yday_aft.body["endTime"]) != whole_day
        assert (yday_aft.body["startTime"], yday_aft.body["endTime"]) == (
            int(datetime.fromisoformat("2026-12-02T12:00:00-05:00").timestamp() * 1000),
            int(datetime.fromisoformat("2026-12-02T18:00:00-05:00").timestamp() * 1000),
        )

        # 3. Negative: "around 8 in the evening" must NOT equal the evening bucket
        model_reply.clear()
        model_reply.update({"objectTypes": ["person"], "timeTag": "this_evening"})
        eight_pm = decode_message(await service.handle_message(encode_message(
            {"id": "neg-8pm", "type": "request", "timestamp": 1, "action": "NL_PARSE"},
            {"querySentence": "person around 8 in the evening"},
        )))
        evening_bucket = (
            int(datetime.fromisoformat("2026-12-03T18:00:00-05:00").timestamp() * 1000),
            int(datetime.fromisoformat("2026-12-04T00:00:00-05:00").timestamp() * 1000),
        )
        assert (eight_pm.body["startTime"], eight_pm.body["endTime"]) != evening_bucket
        assert (eight_pm.body["startTime"], eight_pm.body["endTime"]) == (
            int(datetime.fromisoformat("2026-12-03T19:30:00-05:00").timestamp() * 1000),
            int(datetime.fromisoformat("2026-12-03T20:30:00-05:00").timestamp() * 1000),
        )
    finally:
        await service.stop()
        await runner.cleanup()


@pytest.mark.parametrize("phrase,expected_start_iso,expected_end_iso,expected_tag", [
    ("12 at night", "2026-12-03T23:30:00-05:00", "2026-12-04T00:30:00-05:00", "midnight"),
    ("11 at night", "2026-12-03T22:30:00-05:00", "2026-12-03T23:30:00-05:00", "explicit_time"),
    ("1 at night", "2026-12-03T00:30:00-05:00", "2026-12-03T01:30:00-05:00", "explicit_time"),
    ("5 at night", "2026-12-03T04:30:00-05:00", "2026-12-03T05:30:00-05:00", "explicit_time"),
    ("6 at night", "2026-12-03T17:30:00-05:00", "2026-12-03T18:30:00-05:00", "explicit_time"),
    ("3 days ago", "2026-11-30T00:00:00-05:00", "2026-12-01T00:00:00-05:00", "days_ago"),
    ("a day ago", "2026-12-02T00:00:00-05:00", "2026-12-03T00:00:00-05:00", "days_ago"),
    ("day ago", "2026-12-02T00:00:00-05:00", "2026-12-03T00:00:00-05:00", "days_ago"),
    ("past 3 days", "2026-11-30T22:00:00-05:00", "2026-12-03T22:00:00-05:00", "last_days"),
    ("last 3 days", "2026-11-30T22:00:00-05:00", "2026-12-03T22:00:00-05:00", "last_days"),
    ("past day", "2026-12-02T22:00:00-05:00", "2026-12-03T22:00:00-05:00", "last_days"),
    ("last day", "2026-12-02T22:00:00-05:00", "2026-12-03T22:00:00-05:00", "last_days"),
    ("last night", "2026-12-02T20:00:00-05:00", "2026-12-03T06:00:00-05:00", "last_night"),
    ("yesterday", "2026-12-02T00:00:00-05:00", "2026-12-03T00:00:00-05:00", "yesterday"),
    ("this morning", "2026-12-03T00:00:00-05:00", "2026-12-03T12:00:00-05:00", "this_morning"),
    ("around 8 in the evening", "2026-12-03T19:30:00-05:00", "2026-12-03T20:30:00-05:00", "explicit_time"),
    ("about 2 people at 7pm", "2026-12-03T18:30:00-05:00", "2026-12-03T19:30:00-05:00", "explicit_time"),
    ("around 3 cars at 7:30pm", "2026-12-03T19:00:00-05:00", "2026-12-03T20:00:00-05:00", "explicit_time"),
    ("about 2 people yesterday at 7pm", "2026-12-02T18:30:00-05:00", "2026-12-02T19:30:00-05:00", "explicit_time"),
])
def test_resolve_nl_time_window_night_and_days_ago_fixed_clock(
    phrase, expected_start_iso, expected_end_iso, expected_tag,
):
    now_ms = int(datetime.fromisoformat("2026-12-03T22:00:00-05:00").timestamp() * 1000)
    expected_start = int(datetime.fromisoformat(expected_start_iso).timestamp() * 1000)
    expected_end = int(datetime.fromisoformat(expected_end_iso).timestamp() * 1000)
    assert resolve_nl_time_window(phrase, now_ms, zone="America/New_York") == {
        "startTime": expected_start,
        "endTime": expected_end,
        "timeTag": expected_tag,
    }


def test_resolve_nl_time_window_days_ago_dst_fall_back_25h():
    now_ms = int(datetime.fromisoformat("2026-11-02T12:00:00-05:00").timestamp() * 1000)
    expected_start = int(datetime.fromisoformat("2026-11-01T00:00:00-04:00").timestamp() * 1000)
    expected_end = int(datetime.fromisoformat("2026-11-02T00:00:00-05:00").timestamp() * 1000)
    assert expected_end - expected_start == 25 * 3_600_000
    assert resolve_nl_time_window("1 day ago", now_ms, zone="America/New_York") == {
        "startTime": expected_start,
        "endTime": expected_end,
        "timeTag": "days_ago",
    }


async def test_nl_parser_rejects_unexpected_timestamps_on_time_free_query(tmp_path, monkeypatch):
    from aikey import clip, search

    async def completions(request):
        reply = {
            "objectTypes": ["vehicle"],
            "startTime": 1_790_287_200_000,
            "endTime": 1_790_373_600_000,
        }
        return web.json_response({"choices": [{
            "finish_reason": "stop",
            "message": {"content": json.dumps(reply)},
        }]})

    app = web.Application()
    app.router.add_post("/v1/chat/completions", completions)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]

    options = {
        "search": {
            "enabled": True,
            "profile": clip.PROFILE,
            "nl_parser": {
                "provider": "openai-compatible",
                "model": "synthetic-nl-model",
                "base_url": f"http://127.0.0.1:{port}/v1",
                "timeout_seconds": 3,
            },
        },
        "find_anything": {"clip_server": "http://127.0.0.1:8180"},
    }
    service = SearchService(options, tmp_path)
    vector = [1.0] + [0.0] * 767
    monkeypatch.setattr(service.clip, "embed_text", AsyncMock(return_value=vector))
    monkeypatch.setattr(search, "time", SimpleNamespace(time=lambda: 1_790_442_000))
    try:
        response = decode_message(await service.handle_message(encode_message(
            {"id": "nl-no-ts", "type": "request", "timestamp": 1, "action": "NL_PARSE"},
            {"querySentence": "a vehicle in the driveway"},
        )))
        assert response.header["errorCode"] == 0
        assert "startTime" not in response.body
        assert "endTime" not in response.body
        assert "timeTag" not in response.body
        assert service.status["nl_parser_fallbacks"] == {"invalid_schema": 1}
    finally:
        await service.stop()
        await runner.cleanup()


def test_validate_nl_parser_output_rejects_model_timestamps():
    from aikey.search import NLParseFallbackError, resolve_time_rule_id, validate_nl_parser_output

    now_ms = 1_790_442_000_000
    zone = "Europe/Madrid"

    with pytest.raises(NLParseFallbackError) as exc_no_tag:
        validate_nl_parser_output(
            {"objectTypes": ["vehicle"], "startTime": 1_790_287_200_000, "endTime": 1_790_373_600_000},
            now_ms=now_ms,
            zone=zone,
        )
    assert exc_no_tag.value.reason == "invalid_schema"

    with pytest.raises(NLParseFallbackError) as exc_with_tag:
        validate_nl_parser_output(
            {
                "objectTypes": ["vehicle"],
                "startTime": 1_790_287_200_000,
                "endTime": 1_790_373_600_000,
                "timeTag": "yesterday",
            },
            now_ms=now_ms,
            zone=zone,
        )
    assert exc_with_tag.value.reason == "invalid_schema"

    validated = validate_nl_parser_output(
        {"objectTypes": ["vehicle"], "timeTag": "yesterday"},
        now_ms=now_ms,
        zone=zone,
    )
    expected_bounds = resolve_time_rule_id("yesterday", now_ms, zone)
    assert expected_bounds is not None
    assert validated == {"objectTypes": ["vehicle"], "keyTags": [], **expected_bounds}


def test_png_to_jpeg_turns_decompression_bomb_into_image_search_error():
    import struct
    import zlib
    from aikey.search import ImageSearchError, _png_to_jpeg

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", 20000, 20000, 8, 2, 0, 0, 0)
    bomb_png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IEND", b"")
    with pytest.raises(ImageSearchError, match="format"):
        _png_to_jpeg(bomb_png)


async def test_image_search_decompression_bomb_returns_error_code_1_without_ws_drop(tmp_path):
    import struct
    import zlib
    from types import SimpleNamespace
    from aikey import clip, search

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", 20000, 20000, 8, 2, 0, 0, 0)
    bomb_png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IEND", b"")

    class FakeResponse:
        status = 200

        def __init__(self):
            self.content = SimpleNamespace(iter_chunked=self._chunks)

        async def _chunks(self, _size):
            yield bomb_png

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

    class FakeMediaSession:
        closed = False

        def get(self, _url, **_kwargs):
            return FakeResponse()

        async def close(self):
            pass

    service = search.SearchService({
        "search": {"enabled": True, "profile": clip.PROFILE},
        "find_anything": {"clip_server": "http://127.0.0.1:8180"},
        "controller": {"host": "10.77.0.1", "media_port": 7444},
        "device": {"mac": "02:00:00:00:00:a1"},
    }, tmp_path)
    service._media_session = FakeMediaSession()
    try:
        reply = decode_message(await service.handle_message(encode_message(
            {"id": "image-bomb", "type": "request", "timestamp": 1, "action": "IMAGE_SEARCH"},
            {"imgUri": "https://10.77.0.1:7444/internal/files/recognizeImage/bomb.png"},
        )))
        assert reply.header["errorCode"] == 1
        assert service.status["image_failures"]["format"] == 1
    finally:
        await service.stop()


@pytest.mark.parametrize("provider,model", [
    ("openai", "gpt-6-luna"),
    ("openai", "o3-mini"),
    ("anthropic", "claude-sonnet-4-20250514"),
])
def test_nl_parser_build_request_omits_temperature_for_openai_and_anthropic(provider, model):
    from aikey.search import NLQueryParser

    parser = NLQueryParser({
        "provider": provider,
        "model": model,
        "api_key": "synthetic-key",
        "allow_remote": True,
    })
    _, _, payload = parser._build_request("person yesterday", 1_790_442_000_000, "UTC")
    assert "temperature" not in payload


@pytest.mark.parametrize("uri", [
    "https://10.77.0.1:7444/internal/files/%2e%2e/secret.jpg",
    "https://10.77.0.1:7444/internal/files/a%2fb.jpg",
    "https://10.77.0.1:7444/internal/files/a\\b.jpg",
    "https://@10.77.0.1:7444/internal/files/test.jpg",
    "https://:@10.77.0.1:7444/internal/files/test.jpg",
])
async def test_image_embedding_rejects_encoded_traversal_backslash_and_empty_userinfo(tmp_path, uri):
    service = search.SearchService({
        "search": {"enabled": True, "profile": clip.PROFILE},
        "find_anything": {"clip_server": "http://127.0.0.1:8180"},
        "controller": {"host": "10.77.0.1", "media_port": 7444},
        "device": {"mac": "02:00:00:00:00:a1"},
    }, tmp_path)
    try:
        with pytest.raises(search.ImageSearchError, match="uri"):
            await service._image_embedding(uri)
    finally:
        await service.stop()


def test_validate_configuration_checks_media_ssl_context(tmp_path):
    import ssl

    unverified = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    unverified.check_hostname = False
    unverified.verify_mode = ssl.CERT_NONE
    service = search.SearchService({
        "search": {"enabled": True, "profile": clip.PROFILE},
        "find_anything": {"clip_server": "http://127.0.0.1:8180"},
        "controller": {"host": "10.77.0.1", "media_port": 7444, "search_port": 7443},
        "device": {"mac": "02:00:00:00:00:a1"},
    }, tmp_path, media_ssl_context=unverified)
    with pytest.raises(search.EmbeddingError, match="media TLS must verify"):
        service.validate_configuration()

    no_hostname = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    no_hostname.check_hostname = False
    no_hostname.verify_mode = ssl.CERT_REQUIRED
    service2 = search.SearchService({
        "search": {"enabled": True, "profile": clip.PROFILE},
        "find_anything": {"clip_server": "http://127.0.0.1:8180"},
        "controller": {"host": "10.77.0.1", "media_port": 7444, "search_port": 7443},
        "device": {"mac": "02:00:00:00:00:a1"},
    }, tmp_path, media_ssl_context=no_hostname)
    with pytest.raises(search.EmbeddingError, match="hostname verification or an explicit pin"):
        service2.validate_configuration()


async def test_search_sessions_disable_trust_env_and_cookies(tmp_path, monkeypatch):
    import aiohttp

    created = []
    real_session = aiohttp.ClientSession

    def spy_session(*args, **kwargs):
        created.append((kwargs.get("trust_env"), isinstance(kwargs.get("cookie_jar"), aiohttp.DummyCookieJar)))
        raise asyncio.CancelledError

    monkeypatch.setattr(aiohttp, "ClientSession", spy_session)
    service = search.SearchService({
        "search": {"enabled": True, "profile": clip.PROFILE},
        "find_anything": {"clip_server": "http://127.0.0.1:8180"},
        "controller": {"host": "10.77.0.1", "media_port": 7444},
        "device": {"mac": "02:00:00:00:00:a1"},
    }, tmp_path)
    with pytest.raises(asyncio.CancelledError):
        await service._image_embedding("https://10.77.0.1:7444/internal/files/test.jpg")
    with pytest.raises(asyncio.CancelledError):
        await service._run()
    assert created == [(False, True), (False, True)]
    assert real_session is not None


async def test_handle_message_catches_embedding_profile_error(tmp_path, monkeypatch):
    from aikey import embedding_profile

    service = search.SearchService({
        "search": {"enabled": True, "profile": clip.PROFILE},
        "find_anything": {"clip_server": "http://127.0.0.1:8180"},
        "embeddings": {"backend": "http", "base_url": "http://127.0.0.1:8081/v1",
                       "model": search.MODEL},
        "controller": {"host": "10.77.0.1", "media_port": 7444, "search_port": 7443},
        "device": {"mac": "02:00:00:00:00:a1"},
    }, tmp_path)

    def raise_profile_error(*_args, **_kwargs):
        raise embedding_profile.EmbeddingProfileError("synthetic profile mismatch")

    monkeypatch.setattr(embedding_profile, "ensure_session_embedding_profile", raise_profile_error)
    try:
        reply = decode_message(await service.handle_message(encode_message(
            {"id": "profile-err", "type": "request", "timestamp": 1, "action": "NL_PARSE"},
            {"querySentence": "person", "model": search.MODEL},
        )))
        assert reply.header["errorCode"] == 1
        assert "synthetic profile mismatch" in reply.header["error"]
    finally:
        await service.stop()
