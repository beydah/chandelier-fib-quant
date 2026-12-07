"""FastAPI application factory with CORS, Prometheus middleware, and /mcp StreamableHTTP mount."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager, suppress
import inspect
import json
import time
from typing import Any, AsyncIterator

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from mcp.server.transport_security import TransportSecuritySettings
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from bybit_scanner import __version__
from bybit_scanner.core import config as core_config
from bybit_scanner.core import database as db
from bybit_scanner.core import telemetry
from bybit_scanner.core.auth import is_valid_api_token
from bybit_scanner.interfaces.api import routes
from bybit_scanner.interfaces.mcp.server import mcp as mcp_server


class MCPAuthMiddleware:
    """ASGI middleware enforcing constant-time API key authentication on /mcp and /mcp/."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http":
            path = str(scope.get("path") or "")
            if path == "/mcp" or path == "/mcp/" or path.startswith("/mcp/"):
                headers = {
                    k.decode("latin-1").lower(): v.decode("latin-1")
                    for k, v in scope.get("headers", ())
                }
                if not is_valid_api_token(
                    x_api_key=headers.get("x-api-key"),
                    authorization=headers.get("authorization"),
                ):
                    body = json.dumps({"detail": "Invalid or missing API key."}).encode("utf-8")
                    await send(
                        {
                            "type": "http.response.start",
                            "status": 401,
                            "headers": [
                                (b"content-type", b"application/json"),
                                (b"content-length", str(len(body)).encode("ascii")),
                            ],
                        }
                    )
                    await send({"type": "http.response.body", "body": body})
                    return

        await self.app(scope, receive, send)


class PrometheusHTTPMiddleware:
    """Pure ASGI middleware recording request count and duration to Prometheus."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        method = str(scope.get("method") or "GET").upper()
        start_ts = time.perf_counter()
        status_code = 500

        async def _send_wrapper(message: Message) -> None:
            nonlocal status_code
            if message["type"] == "http.response.start":
                status_code = int(message.get("status", 200))
            await send(message)

        try:
            await self.app(scope, receive, _send_wrapper)
        finally:
            elapsed = max(0.0, time.perf_counter() - start_ts)
            matched_route = scope.get("route")
            route_path = getattr(matched_route, "path", None) or str(scope.get("path") or "/")
            telemetry.scanner_http_requests_total.labels(
                method=method,
                route=route_path,
                status_code=str(status_code),
            ).inc()
            telemetry.scanner_http_request_duration_seconds.labels(
                method=method,
                route=route_path,
            ).observe(elapsed)


class _MCPMountPathAdapter:
    """Normalize empty sub-path when mounted at /mcp to avoid trailing-slash 307 redirects."""

    def __init__(self, asgi_app: ASGIApp) -> None:
        self.asgi_app = asgi_app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and not scope.get("path"):
            patched = dict(scope)
            patched["path"] = "/"
            patched["raw_path"] = b"/"
            await self.asgi_app(patched, receive, send)
            return
        await self.asgi_app(scope, receive, send)


def create_app() -> FastAPI:
    """Construct and configure the FastAPI control plane with mounted MCP StreamableHTTP."""
    settings = core_config.get_settings()
    db.init_db()
    telemetry.init_telemetry(
        service_name=settings.otel_service_name,
        otel_enabled=settings.otel_enabled,
    )

    mcp_subapp = mcp_server.streamable_http_app(
        streamable_http_path="/",
        json_response=True,
        stateless_http=True,
        transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
    )
    session_manager = mcp_server.session_manager

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        db.init_db()
        reconciler_svc: Any = None
        with suppress(ImportError):
            from bybit_scanner.execution import reconciler as reconciler_mod  # type: ignore[attr-defined]

            accessor = getattr(reconciler_mod, "get_reconciliation_service", None) or getattr(
                reconciler_mod, "get_reconciler", None
            )
            if callable(accessor):
                reconciler_svc = accessor()
            else:
                cls = getattr(reconciler_mod, "OrderReconciliationService", None)
                if cls is not None:
                    reconciler_svc = cls()

        _app.state.reconciler = reconciler_svc
        if reconciler_svc is not None:
            start_fn = (
                getattr(reconciler_svc, "start_background_loop", None)
                or getattr(reconciler_svc, "start", None)
                or getattr(reconciler_svc, "start_background", None)
            )
            if callable(start_fn):
                with suppress(Exception):
                    res = start_fn()
                    if inspect.isawaitable(res):
                        await res

        try:
            async with session_manager.run():
                yield
        finally:
            if reconciler_svc is not None:
                stop_fn = (
                    getattr(reconciler_svc, "stop_background_loop", None)
                    or getattr(reconciler_svc, "stop", None)
                    or getattr(reconciler_svc, "stop_background", None)
                )
                if callable(stop_fn):
                    with suppress(asyncio.CancelledError, Exception):
                        res = stop_fn()
                        if inspect.isawaitable(res):
                            await res

    fastapi_app = FastAPI(
        title="Bybit ZigZag-Fibonacci Scanner Bot",
        version=__version__,
        description=(
            "Event-driven WebSocket + REST Bybit futures scanner, multi-exchange "
            "execution router, FastAPI SSE control plane, and MCP server."
        ),
        lifespan=lifespan,
    )

    # Last-added middleware runs outermost: CORS -> Prometheus -> MCPAuth -> Router.
    fastapi_app.add_middleware(MCPAuthMiddleware)
    fastapi_app.add_middleware(PrometheusHTTPMiddleware)
    fastapi_app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins_list,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
        allow_headers=["X-API-Key", "Authorization", "Content-Type", "Accept", "Cache-Control", "Last-Event-ID"],
    )

    fastapi_app.include_router(routes.router)
    fastapi_app.mount("/mcp", _MCPMountPathAdapter(mcp_subapp))
    fastapi_app.state.mcp_mounted = True
    return fastapi_app


app: Any = create_app()
