"""Protect's hybrid session-search rerank sidecar, relayed to the local vision server.

Protect 7.3.70 provisions a ``plpython3u`` function ``rerank(qtext, ids,
texts)`` on an external search host. It posts ``{"query", "documents"}`` to
``http://127.0.0.1:8123/rerank`` inside the PostgreSQL network namespace and
expects ``{"scores"}``, one cross-encoder logit per document. The search host's
PostgreSQL shares the Key's namespace, so the Key answers on loopback and
relays to the vision server's ``/v1/rerank``.

Any failure answers 503: Protect's function then returns NULL scores and its
read SQL drops those rows (fail closed). Texts are never logged or stored.
"""

from __future__ import annotations

import asyncio
import math
from pathlib import Path
from typing import Any, Awaitable, Callable

import aiohttp

from .provider_network import ProviderConnector
from aiohttp import web

PORT = 8123
MAX_BODY_BYTES = 1024 * 1024
MAX_DOCUMENTS = 32
TIMEOUT_S = 4                 # Protect's function gives up after 5 s per socket operation
REQUIRED_EXTENSIONS = ("pg_tokenizer", "vchord_bm25")


async def check_hybrid_extensions(
    config: dict[str, Any],
    state_dir: Path,
    *,
    connection_factory: Callable[..., Awaitable[Any]] | None = None,
) -> tuple[bool, str]:
    """Run one read-only catalog check for hybrid-search PostgreSQL extensions.

    Returns ``(True, "ready")`` when both ``pg_tokenizer`` and ``vchord_bm25``
    are installed, ``(False, "extensions_missing")`` when either is absent or
    database access is disabled, or ``(False, "database_unavailable")`` when the
    catalog cannot be queried. Never retries and never mutates the schema.
    """
    db = config.get("database")
    if not isinstance(db, dict) or db.get("enabled") is not True:
        return False, "extensions_missing"
    from .database import DatabaseRotationError, PgCredentialRotator, _default_connect, _read_secret
    rotator = PgCredentialRotator(config, Path(state_dir), connection_factory=connection_factory)
    try:
        options = rotator._connection_options()
        options["application_name"] = "local-aikey-rerank-check"
        options["autocommit"] = True
        password = _read_secret(rotator.password_path)
    except (DatabaseRotationError, OSError):
        return False, "database_unavailable"
    connect = connection_factory or _default_connect
    connection = None
    try:
        connection = await connect(**options, password=password)
        cursor = await connection.execute(
            "SELECT extname FROM pg_extension WHERE extname IN ('pg_tokenizer', 'vchord_bm25')"
        )
        rows = await cursor.fetchall()
        installed = {row[0] for row in rows if row and isinstance(row[0], str)}
        if all(ext in installed for ext in REQUIRED_EXTENSIONS):
            return True, "ready"
        return False, "extensions_missing"
    except asyncio.CancelledError:
        raise
    except Exception:
        return False, "database_unavailable"
    finally:
        if connection is not None:
            try:
                await connection.close()
            except Exception:
                pass


def valid_request(body) -> bool:
    return (isinstance(body, dict) and set(body) == {"query", "documents"}
            and isinstance(body["query"], str) and body["query"].strip() != ""
            and isinstance(body["documents"], list) and 1 <= len(body["documents"]) <= MAX_DOCUMENTS
            and all(isinstance(document, str) for document in body["documents"]))


class RerankRelay:
    def __init__(self, server: str, *, host: str = "127.0.0.1", port: int = PORT,
                 model: str | None = None):
        self.server = server.rstrip("/")
        self.url = self.server + "/v1/rerank"
        self.host, self.port = host, port
        self.model = model
        self.status = {"enabled": True, "requests": 0, "documents": 0, "rejected": 0, "failed": 0}
        self.runner: web.AppRunner | None = None
        self._session: aiohttp.ClientSession | None = None

    def app(self) -> web.Application:
        app = web.Application(client_max_size=MAX_BODY_BYTES)
        app.router.add_post("/rerank", self.rerank)
        return app

    async def rerank(self, request: web.Request) -> web.Response:
        self.status["requests"] += 1
        try:
            body = await request.json()
        except ValueError:
            body = None
        if not valid_request(body):
            self.status["rejected"] += 1
            return web.json_response({"error": "invalid_request"}, status=400)
        try:
            async with self._session.post(self.url, json=body, allow_redirects=False) as response:
                reply = await response.json() if response.status == 200 else None
        except (aiohttp.ClientError, TimeoutError, ValueError):
            reply = None
        if (self.model is not None and isinstance(reply, dict)
                and reply.get("model") is not None and reply.get("model") != self.model):
            self.status["failed"] += 1
            return web.json_response({"error": "rerank_unavailable"}, status=503)
        scores = reply.get("scores") if isinstance(reply, dict) else None
        if (not isinstance(scores, list) or len(scores) != len(body["documents"])
                or any(type(s) not in (int, float) or not math.isfinite(s) for s in scores)):
            self.status["failed"] += 1
            return web.json_response({"error": "rerank_unavailable"}, status=503)
        self.status["documents"] += len(scores)
        return web.json_response({"scores": scores})

    async def start(self) -> None:
        self._session = aiohttp.ClientSession(connector=ProviderConnector(),
            timeout=aiohttp.ClientTimeout(total=TIMEOUT_S), trust_env=False,
            cookie_jar=aiohttp.DummyCookieJar())
        self.runner = web.AppRunner(self.app(), access_log=None)
        await self.runner.setup()
        await web.TCPSite(self.runner, self.host, self.port).start()

    async def stop(self) -> None:
        if self.runner is not None:
            await self.runner.cleanup()
            self.runner = None
        if self._session is not None:
            await self._session.close()
            self._session = None
