"""FastAPI control-plane application factory with MCP mount, telemetry, CORS, and ASGI auth."""

from contextlib import asynccontextmanager
import os
import time
from typing import Any, AsyncIterator, Callable, Dict, List

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from mcp.server.transport_security import TransportSecuritySettings
from starlette.datastructures import Headers
from starlette.types import Receive, Scope, Send

from backend.api import routes
from backend.core import config as M_Bybit
from backend.core import telemetry
from backend.mcp.server import mcp


class MCPAuthMiddleware:
    """Pure ASGI middleware enforcing constant-time API key auth on the /mcp mount."""

    def __init__(self, app_provider: Callable[[], Any]) -> None:
        self._app_provider = app_provider

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope.get("type") == "http":
            headers = Headers(scope=scope)
            if not routes.is_valid_api_token(
                x_api_key=headers.get("x-api-key"),
                authorization=headers.get("authorization"),
            ):
                resp = JSONResponse(
                    status_code=401,
                    content={"detail": "Invalid or missing API key."},
                    headers={"WWW-Authenticate": "Bearer"},
                )
                await resp(scope, receive, send)
                return

        target_app = self._app_provider()
        await target_app(scope, receive, send)


class _ASGIDelegateResponse(Response):
    """Delegate ASGI response execution without emitting a duplicate status line."""

    def __init__(self, asgi_app: Callable[..., Any], patched_scope: Scope) -> None:
        super().__init__()
        self._asgi_app = asgi_app
        self._patched_scope = patched_scope

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        await self._asgi_app(self._patched_scope, receive, send)


def _resolve_cors_origins(settings: M_Bybit.Settings) -> List[str]:
    raw_env = os.getenv("CORS_ORIGINS") or os.getenv("API_CORS_ORIGINS")
    if raw_env is not None:
        return [item.strip() for item in raw_env.split(",") if item.strip()]
    return settings.cors_origins_list


def create_app() -> FastAPI:
    """Construct and configure the FastAPI control plane with mounted MCP server."""
    settings = M_Bybit.get_settings()
    telemetry.init_telemetry(
        service_name=settings.otel_service_name,
        otel_enabled=settings.otel_enabled,
    )

    transport_security = TransportSecuritySettings(enable_dns_rebinding_protection=False)
    mcp_state: Dict[str, Any] = {
        "app": mcp.streamable_http_app(
            streamable_http_path="/",
            stateless_http=True,
            transport_security=transport_security,
        ),
        "session_manager": mcp.session_manager,
    }

    @asynccontextmanager
    async def lifespan(_fastapi_app: FastAPI) -> AsyncIterator[None]:
        if getattr(mcp_state["session_manager"], "_has_started", False):
            mcp_state["app"] = mcp.streamable_http_app(
                streamable_http_path="/",
                stateless_http=True,
                transport_security=transport_security,
            )
            mcp_state["session_manager"] = mcp.session_manager

        async with mcp_state["session_manager"].run():
            yield

    fastapi_app = FastAPI(
        title="Bybit Scanner Bot Control Plane",
        version="0.2.0",
        description="FastAPI + MCP + Gemini 3.8 Flash control plane for Bybit Futures ZigZag-Fibonacci scanning.",
        lifespan=lifespan,
    )

    origins = _resolve_cors_origins(settings)
    fastapi_app.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_credentials=("*" not in origins),
        allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "X-API-Key"],
    )

    @fastapi_app.middleware("http")
    async def prometheus_http_middleware(request: Request, call_next: Callable[..., Any]) -> Response:
        start_ts = time.perf_counter()
        status_code = 500
        try:
            response = await call_next(request)
            status_code = response.status_code
            return response
        finally:
            elapsed = time.perf_counter() - start_ts
            route_obj = request.scope.get("route")
            route_label = getattr(route_obj, "path", None) or "unmatched"
            method_label = request.method.upper()
            telemetry.scanner_http_requests_total.labels(
                method=method_label,
                route=route_label,
                status_code=str(status_code),
            ).inc()
            telemetry.scanner_http_request_duration_seconds.labels(
                method=method_label,
                route=route_label,
            ).observe(elapsed)

    mcp_guard = MCPAuthMiddleware(lambda: mcp_state["app"])

    @fastapi_app.api_route("/mcp", methods=["GET", "POST", "DELETE", "OPTIONS"], include_in_schema=False)
    async def mcp_root_dispatch(request: Request) -> Response:
        patched_scope = {**request.scope, "path": "/"}
        return _ASGIDelegateResponse(mcp_guard, patched_scope)

    fastapi_app.include_router(routes.public_router)
    fastapi_app.include_router(routes.api_router)
    fastapi_app.mount("/mcp", mcp_guard)

    return fastapi_app


app = create_app()
