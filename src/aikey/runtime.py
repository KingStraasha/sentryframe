"""Assemble the device, job worker and optional search responder."""

import asyncio
import logging
from pathlib import Path

from aiohttp import web

from .camera_registry import CameraRegistry
from .device import DeviceService
from .deep_mode import validate_config as deep_config
from .discovery import DiscoveryService
from .search import SearchService
from .search_status import rerank_status
from .tls import client_context, server_context
from .worker import JobProcessor


class Application:
    def __init__(self, config: dict, *, startup_revision: str | None = None):
        from .startup_configuration import observation
        self._startup_configuration = observation(startup_revision)
        self.config = config
        self.state_dir = Path(config["runtime"]["state_dir"])
        outbound = client_context(config)
        continuous = config.get("worker", {}).get("continuous")
        self.camera_registry = (CameraRegistry(config["controller"]["host"], continuous,
                                              configured_version=config["controller"].get("protect_version"))
                                if continuous is not None else None)
        self.worker = JobProcessor(config, self.state_dir, ssl_context=outbound,
                                   camera_registry=self.camera_registry,
                                   continuous_controller_verified=lambda: self.device._continuous_controller_verified())
        self.credential_handler = None
        if config.get("database", {}).get("enabled") is True:
            from .database import PgCredentialRotator
            self.credential_handler = PgCredentialRotator(config, self.state_dir)
        self.device = DeviceService(config, self.state_dir, self.worker.submit,
                                    tls_context=outbound, queue_status=self.worker.status,
                                    credential_handler=self.credential_handler,
                                    camera_registry=self.camera_registry)
        search_ca = config["controller"].get("search_ca_file")
        search_trust = config["controller"].get("search_trust_ref")
        search_context=(client_context(config,ca_file=search_ca,channel='search') if search_trust else
                        client_context(config,ca_file=search_ca) if search_ca else outbound)
        self.search = SearchService(config, self.state_dir,
                                    ssl_context=search_context,
                                    media_ssl_context=outbound)
        self.discovery = DiscoveryService(config, info_provider=self.device.get_info,
                                           adopted_provider=lambda: self.device.status["adopted"])
        deep = deep_config(config.get("deep_understanding"))
        self.rerank = None
        self._rerank_server = deep.get("rerank_server") if deep else None
        self._rerank_model = deep.get("rerank_model") if deep else None
        self._rerank_db_connect = None
        if self._rerank_server is None:
            self.search.status["rerank"] = rerank_status(
                enabled=False, reason="not_configured", server=None, model=self._rerank_model)
        elif deep.get("rerank_enabled", True) is False:
            self.search.status["rerank"] = rerank_status(
                enabled=False, reason="disabled", server=self._rerank_server, model=self._rerank_model)
        else:
            from .rerank_relay import RerankRelay
            self.rerank = RerankRelay(self._rerank_server, model=self._rerank_model)
            self.search.status["rerank"] = rerank_status(
                enabled=False, reason="disabled", server=self._rerank_server, model=self._rerank_model)
        self.runner = None
        self.https_port = None
        self._index_authority = None

    async def start(self):
        # Runtime and migration share one stable state lock before any profile
        # initialization, listener, controller connection or indexing worker.
        from .index_authority import IndexAuthority
        self._index_authority = IndexAuthority(self.state_dir, runtime=True)
        try:
            self.search.validate_configuration()
            if self.camera_registry is not None:
                await self.camera_registry.start()
            # Worker startup validates document-only profiles and creates idle clients.
            # It does not fetch media or contact the inference service until a job arrives.
            await self.worker.start()
            app = self.device.create_app()
            app.router.add_get("/healthz", self._health)
            self.runner = web.AppRunner(app, access_log=None)
            await self.runner.setup()
            options = self.config["runtime"]
            site = web.TCPSite(self.runner, options["bind"], options["https_port"],
                               ssl_context=server_context(self.state_dir))
            await site.start()
            self.https_port = site._server.sockets[0].getsockname()[1]
            if options.get("enable_http", False):
                if options["mode"] != "lab":
                    raise ValueError("Plain HTTP management is restricted to the local lab")
                await web.TCPSite(self.runner, options["bind"], options["http_port"]).start()
            if self.rerank is not None:
                from .rerank_relay import check_hybrid_extensions
                ok, reason = await check_hybrid_extensions(
                    self.config, self.state_dir, connection_factory=self._rerank_db_connect)
                if ok:
                    await self.rerank.start()
                    self.search.status["rerank"] = rerank_status(
                        enabled=True, reason="ready", server=self._rerank_server,
                        model=self._rerank_model)
                else:
                    self.rerank = None
                    self.search.status["rerank"] = rerank_status(
                        enabled=False, reason=reason, server=self._rerank_server,
                        model=self._rerank_model)
            await self.discovery.start()
            await self.device.start()
            await self.search.start()
        except BaseException:
            await self.stop()
            raise

    async def _health(self, request):
        await self.worker.refresh_caption_budget_status()
        payload = {"service": "local-aikey", "version": "0.1.0",
            "startup_configuration": self._startup_configuration,
            "host_activation_schema": "aikey-host-activation/1",
            "device": self.device.status, "worker": self.worker.status(),
            "camera_registry": (self.camera_registry.status() if self.camera_registry is not None
                                else {"enabled": False}),
            "search": self.search.status, "discovery": self.discovery.status,
            "rerank": self.rerank.status if self.rerank is not None else {"enabled": False},
            "native_compatibility": "needs_evidence"}
        payload["device"] = {
            key: value for key, value in payload["device"].items()
            if key not in {"recognize_rejection_samples", "control_commands",
                           "sync_shapes", "unlisted"}
        }
        return web.json_response(payload)

    async def stop(self):
        # Finish accepted jobs while the controller link and callbacks still work.
        unfinished = await self.worker.drain()
        if unfinished:
            logging.getLogger("aikey").warning("Stopping with %d unfinished jobs", unfinished)
        outcomes = await asyncio.gather(self.device.stop(), self.search.stop(), self.discovery.stop(),
                                         self.worker.stop(),
                                         self.camera_registry.stop() if self.camera_registry is not None
                                         else asyncio.sleep(0),
                                         self.rerank.stop() if self.rerank is not None else asyncio.sleep(0),
                                         return_exceptions=True)
        if self.runner is not None:
            await self.runner.cleanup()
            self.runner = None
        errors = [outcome for outcome in outcomes if isinstance(outcome, Exception)]
        if errors:
            raise RuntimeError("A service failed to close cleanly") from errors[0]
        if self._index_authority is not None:
            self._index_authority.close()
            self._index_authority = None
