"""Protect's hybrid-search rerank sidecar on loopback, relayed to the vision server (synthetic texts)."""

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
import pytest
import pytest_asyncio

from aikey.rerank_relay import RerankRelay


class Vision:
    def __init__(self):
        self.reply, self.requests = None, []

    async def rerank(self, request):
        body = await request.json()
        self.requests.append(body)
        if self.reply is not None:
            return self.reply
        return web.json_response({"scores": [float(len(d)) for d in body["documents"]], "model": "m"})


@pytest_asyncio.fixture
async def vision():
    service = Vision()
    app = web.Application()
    app.router.add_post("/v1/rerank", service.rerank)
    async with TestServer(app) as server:
        service.origin = str(server.make_url("")).rstrip("/")
        yield service


@pytest_asyncio.fixture
async def relay(vision):
    relay = RerankRelay(vision.origin, port=0)
    import aiohttp
    relay._session = aiohttp.ClientSession()
    async with TestClient(TestServer(relay.app())) as client:
        yield relay, client
    await relay._session.close()


async def test_protects_request_is_relayed_and_scores_come_back_in_order(relay, vision):
    relay, client = relay
    response = await client.post("/rerank", json={"query": "cat", "documents": ["a cat", ""]})
    assert response.status == 200 and await response.json() == {"scores": [5.0, 0.0]}
    assert vision.requests == [{"query": "cat", "documents": ["a cat", ""]}]
    assert relay.status["requests"] == 1 and relay.status["documents"] == 2


@pytest.mark.parametrize("body", [{"query": "", "documents": ["a"]}, {"query": "q", "documents": []},
                                  {"query": "q", "documents": ["a"] * 33}, {"query": "q", "documents": [1]},
                                  {"query": "q", "documents": ["a"], "x": 1}, ["q"]])
async def test_malformed_requests_never_reach_the_vision_server(relay, vision, body):
    relay, client = relay
    assert (await client.post("/rerank", json=body)).status == 400
    assert vision.requests == [] and relay.status["rejected"] == 1


@pytest.mark.parametrize("reply", [web.json_response({"scores": [1.0]}),          # wrong count
                                   web.json_response({"scores": [1.0, "x"]}),
                                   web.json_response({"error": "x"}, status=500),
                                   web.Response(body=b"not json")])
async def test_a_bad_vision_reply_fails_closed_with_503(relay, vision, reply):
    relay, client = relay
    vision.reply = reply
    response = await client.post("/rerank", json={"query": "q", "documents": ["a", "b"]})
    assert response.status == 503 and relay.status["failed"] == 1


async def test_the_relay_binds_loopback_on_protects_port():
    relay = RerankRelay("http://10.88.0.14:8190/")
    assert (relay.host, relay.port, relay.url) == ("127.0.0.1", 8123, "http://10.88.0.14:8190/v1/rerank")


async def test_rerank_model_mismatch_fails_closed_without_fallback(vision):
    import aiohttp

    relay = RerankRelay(vision.origin, port=0, model="cross-encoder/expected-v1")
    relay._session = aiohttp.ClientSession()
    try:
        async with TestClient(TestServer(relay.app())) as client:
            vision.reply = web.json_response({"scores": [0.9], "model": "cross-encoder/other-v2"})
            response = await client.post("/rerank", json={"query": "q", "documents": ["doc"]})
            assert response.status == 503 and relay.status["failed"] == 1
            vision.reply = web.json_response({"scores": [0.9], "model": "cross-encoder/expected-v1"})
            ok = await client.post("/rerank", json={"query": "q", "documents": ["doc"]})
            assert ok.status == 200 and await ok.json() == {"scores": [0.9]}
    finally:
        await relay._session.close()


async def test_check_hybrid_extensions_runs_once_and_classifies_outcomes(tmp_path):
    from aikey.rerank_relay import check_hybrid_extensions

    pw = tmp_path / "database-password"
    pw.write_text("synthetic-password\n")
    pw.chmod(0o600)
    ca = tmp_path / "ca.pem"
    ca.write_text("synthetic-ca\n")
    base_cfg = {"database": {"enabled": True, "host": "127.0.0.1", "port": 5432,
                             "dbname": "unifi-protect", "user": "unifi-protect",
                             "password_file": str(pw), "sslrootcert": str(ca)}}

    assert await check_hybrid_extensions({"database": {"enabled": False}}, tmp_path) == (
        False, "extensions_missing")

    calls = []

    class FakeCursor:
        def __init__(self, rows):
            self._rows = rows

        async def fetchall(self):
            return self._rows

    class FakeConn:
        def __init__(self, rows):
            self._rows = rows
            self.closed = False

        async def execute(self, sql):
            calls.append(sql)
            return FakeCursor(self._rows)

        async def close(self):
            self.closed = True

    conn_missing = FakeConn([("pg_tokenizer",)])
    async def factory_missing(**kwargs):
        return conn_missing

    assert await check_hybrid_extensions(base_cfg, tmp_path, connection_factory=factory_missing) == (
        False, "extensions_missing")
    assert len(calls) == 1 and conn_missing.closed is True

    conn_ready = FakeConn([("pg_tokenizer",), ("vchord_bm25",)])
    async def factory_ready(**kwargs):
        return conn_ready

    assert await check_hybrid_extensions(base_cfg, tmp_path, connection_factory=factory_ready) == (
        True, "ready")
    assert len(calls) == 2 and conn_ready.closed is True

    async def factory_down(**kwargs):
        raise OSError("connection refused")

    assert await check_hybrid_extensions(base_cfg, tmp_path, connection_factory=factory_down) == (
        False, "database_unavailable")


async def test_application_rerank_status_mirror_and_degradation(tmp_path):
    from aikey.config import defaults, hydrate_secrets, validate_config
    from aikey.runtime import Application
    from aikey.tls import ensure_identity_certificate

    state = tmp_path / "state"
    state.mkdir(mode=0o700)
    (state / "management-password").write_text("synthetic-management-password-0123456789\n")
    (state / "management-password").chmod(0o600)
    (state / "database-password").write_text("synthetic-database-password-0123456789\n")
    (state / "database-password").chmod(0o600)
    cert, _ = ensure_identity_certificate(state, "020000000001")
    (state / "controller-ca.pem").write_bytes(cert.read_bytes())

    base = defaults(state, "020000000001")
    base["runtime"].update(mode="lab", bind="127.0.0.1", https_port=8443)
    base["controller"]["host"] = "127.0.0.1"
    base["inference"]["model"] = "synthetic-model"

    def validated_lab(cfg):
        out = hydrate_secrets(validate_config(cfg))
        out["runtime"]["https_port"] = 0
        return out

    # 1. Not configured
    app_none = Application(validated_lab(base))
    assert app_none.rerank is None
    assert app_none.search.status["rerank"] == {
        "enabled": False, "reason": "not_configured", "server": None, "model": None}

    # 2. Explicitly disabled
    cfg_disabled = {**base, "deep_understanding": {
        "reid_server": "http://127.0.0.1:8190",
        "rerank_server": "http://127.0.0.1:8191",
        "rerank_enabled": False,
        "rerank_model": "cross-encoder/synthetic-v1",
    }}
    app_disabled = Application(validated_lab(cfg_disabled))
    assert app_disabled.rerank is None
    assert app_disabled.search.status["rerank"] == {
        "enabled": False, "reason": "disabled",
        "server": "http://127.0.0.1:8191", "model": "cross-encoder/synthetic-v1"}

    # 3. Configured and enabled, but DB extensions missing -> degrades gracefully once at startup
    cfg_enabled = {**base, "database": {**base["database"], "enabled": True},
                   "deep_understanding": {
                       "reid_server": "http://127.0.0.1:8190",
                       "rerank_server": "http://127.0.0.1:8191",
                       "rerank_enabled": True,
                       "rerank_model": "cross-encoder/synthetic-v1",
                   }}
    app_missing = Application(validated_lab(cfg_enabled))
    connect_attempts = []

    class MissingConn:
        async def execute(self, sql):
            connect_attempts.append(sql)
            return type("C", (), {"fetchall": staticmethod(lambda: _async_val([]))})()

        async def close(self):
            pass

    async def _async_val(v):
        return v

    async def fake_connect(**kwargs):
        return MissingConn()

    app_missing._rerank_db_connect = fake_connect
    try:
        await app_missing.start()
        assert len(connect_attempts) == 1
        assert app_missing.rerank is None
        assert app_missing.search.status["rerank"] == {
            "enabled": False, "reason": "extensions_missing",
            "server": "http://127.0.0.1:8191", "model": "cross-encoder/synthetic-v1"}
    finally:
        await app_missing.stop()


async def test_rerank_only_deep_understanding_validates_starts_and_guards_reid(tmp_path):
    from aikey import deep_mode, model_roles
    from aikey.config import defaults, hydrate_secrets, validate_config
    from aikey.runtime import Application
    from aikey.tls import ensure_identity_certificate
    from aikey.worker import WorkerError

    # Validation: rerank-only accepted; empty, unknown keys, and enabled-without-server rejected
    assert deep_mode.validate_config({
        "rerank_server": "http://127.0.0.1:8191/",
        "rerank_enabled": True,
        "rerank_model": "cross-encoder/synthetic-v1",
    }) == {
        "rerank_server": "http://127.0.0.1:8191",
        "rerank_enabled": True,
        "rerank_model": "cross-encoder/synthetic-v1",
    }
    for bad in ({}, {"rerank_server": "http://127.0.0.1:8191", "unknown": 1}, {"rerank_enabled": True}):
        with pytest.raises(deep_mode.DeepModeError):
            deep_mode.validate_config(bad)

    state = tmp_path / "state"
    state.mkdir(mode=0o700)
    (state / "management-password").write_text("synthetic-management-password-0123456789\n")
    (state / "management-password").chmod(0o600)
    (state / "database-password").write_text("synthetic-database-password-0123456789\n")
    (state / "database-password").chmod(0o600)
    cert, _ = ensure_identity_certificate(state, "020000000001")
    (state / "controller-ca.pem").write_bytes(cert.read_bytes())

    cfg = defaults(state, "020000000001")
    cfg["runtime"].update(mode="lab", bind="127.0.0.1", https_port=8443)
    cfg["controller"]["host"] = "127.0.0.1"
    cfg["inference"]["model"] = "synthetic-model"
    cfg["deep_understanding"] = {
        "rerank_server": "http://127.0.0.1:8191",
        "rerank_enabled": True,
        "rerank_model": "cross-encoder/synthetic-v1",
    }
    validated = validate_config(cfg)
    roles = {r["role"]: r for r in model_roles.key_roles(validated, "a" * 64)["roles"]}
    assert roles["reidentification"]["configured"] is False
    assert roles["reranking"]["configured"] is True and roles["reranking"]["model"] == "cross-encoder/synthetic-v1"

    hydrated = hydrate_secrets(validated)
    hydrated["runtime"]["https_port"] = 0
    app = Application(hydrated)
    # Worker reid call site must fail with a fixed reason instead of KeyError
    with pytest.raises(WorkerError, match="reid_not_configured"):
        await app.worker._reid_vector(b"\xff\xd8\xff\xe0")
    try:
        await app.start()
        assert app.search.status["rerank"] == {
            "enabled": False, "reason": "extensions_missing",
            "server": "http://127.0.0.1:8191", "model": "cross-encoder/synthetic-v1"}
    finally:
        await app.stop()

    # Both reid_server and rerank_server present: both roles configured as before
    cfg_both = {**cfg, "deep_understanding": {
        "reid_server": "http://127.0.0.1:8190",
        "rerank_server": "http://127.0.0.1:8191",
        "rerank_model": "cross-encoder/synthetic-v1",
    }}
    roles_both = {r["role"]: r for r in model_roles.key_roles(validate_config(cfg_both), "b" * 64)["roles"]}
    assert roles_both["reidentification"]["configured"] is True
    assert roles_both["reranking"]["configured"] is True
