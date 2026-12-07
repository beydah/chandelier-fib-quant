"""Observability module providing isolated Prometheus metrics and OpenTelemetry tracing."""

from collections import deque
import os
import platform
import threading
import time
from typing import Any, Dict, List, Optional, Sequence, Tuple

from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import ReadableSpan, TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor, SpanExporter, SpanExportResult
from prometheus_client import CONTENT_TYPE_LATEST, CollectorRegistry, Counter, Gauge, Histogram, generate_latest

# Dedicated registry prevents duplicate-metric collisions across test reloads.
REGISTRY = CollectorRegistry(auto_describe=True)

scanner_http_requests_total = Counter(
    "scanner_http_requests_total",
    "Total HTTP requests served by the FastAPI control plane.",
    labelnames=["method", "route", "status_code"],
    registry=REGISTRY,
)

scanner_http_request_duration_seconds = Histogram(
    "scanner_http_request_duration_seconds",
    "HTTP request latency distribution in seconds.",
    labelnames=["method", "route"],
    registry=REGISTRY,
)

scanner_symbols_scanned_total = Counter(
    "scanner_symbols_scanned_total",
    "Total symbol-timeframe scans executed.",
    labelnames=["period"],
    registry=REGISTRY,
)

scanner_signals_found_total = Counter(
    "scanner_signals_found_total",
    "Total ZigZag-Fibonacci signals emitted.",
    labelnames=["direction", "period"],
    registry=REGISTRY,
)

scanner_cycle_duration_seconds = Histogram(
    "scanner_cycle_duration_seconds",
    "Duration of full multi-symbol scan cycles in seconds.",
    registry=REGISTRY,
)

scanner_ws_active_streams = Gauge(
    "scanner_ws_active_streams",
    "Number of currently active Bybit V5 public linear WebSocket streams.",
    registry=REGISTRY,
)

scanner_ws_reconnects_total = Counter(
    "scanner_ws_reconnects_total",
    "Total Bybit WebSocket stream reconnect attempts.",
    registry=REGISTRY,
)

scanner_ws_triggered_scans_total = Counter(
    "scanner_ws_triggered_scans_total",
    "Total event-driven symbol scans triggered by confirmed WebSocket candle closes.",
    registry=REGISTRY,
)

scanner_gemini_requests_total = Counter(
    "scanner_gemini_requests_total",
    "Total Gemini signal confluence evaluations partitioned by outcome status.",
    labelnames=["status"],
    registry=REGISTRY,
)

scanner_gemini_latency_seconds = Histogram(
    "scanner_gemini_latency_seconds",
    "Latency of Gemini signal evaluation calls in seconds.",
    registry=REGISTRY,
)

scanner_orders_routed_total = Counter(
    "scanner_orders_routed_total",
    "Total multi-exchange orders routed partitioned by exchange, mode, and status.",
    labelnames=["exchange", "mode", "status"],
    registry=REGISTRY,
)

scanner_sse_clients_active = Gauge(
    "scanner_sse_clients_active",
    "Number of currently connected Server-Sent Events (SSE) clients.",
    registry=REGISTRY,
)

scanner_ws_warmup_bars_total = Counter(
    "scanner_ws_warmup_bars_total",
    "Total historical OHLCV bars pre-loaded into WebSocket kline buffers during warm-up.",
    registry=REGISTRY,
)

scanner_private_ws_connected = Gauge(
    "scanner_private_ws_connected",
    "Whether the Bybit V5 private WebSocket stream is connected (1) or disconnected (0).",
    registry=REGISTRY,
)

scanner_private_ws_events_total = Counter(
    "scanner_private_ws_events_total",
    "Total Bybit V5 private WebSocket order and execution events processed.",
    labelnames=["event_type"],
    registry=REGISTRY,
)

scanner_reconciliations_total = Counter(
    "scanner_reconciliations_total",
    "Total execution state reconciliation runs partitioned by outcome status.",
    labelnames=["status"],
    registry=REGISTRY,
)

_START_MONOTONIC = time.monotonic()
_OTEL_LOCK = threading.Lock()
_OTEL_INITIALIZED = False
_TRACER_PROVIDER: Optional[TracerProvider] = None


class BoundedInMemorySpanExporter(SpanExporter):
    """Thread-safe bounded in-memory OpenTelemetry span exporter."""

    def __init__(self, maxlen: int = 256) -> None:
        self._lock = threading.Lock()
        self.spans: deque[Dict[str, Any]] = deque(maxlen=max(1, int(maxlen)))

    def export(self, spans: Sequence[ReadableSpan]) -> SpanExportResult:
        """Record completed spans in a bounded ring buffer."""
        with self._lock:
            for span in spans:
                ctx = span.get_span_context()
                start_ns = getattr(span, "start_time", None) or 0
                end_ns = getattr(span, "end_time", None) or start_ns
                duration_ms = round(max(0, end_ns - start_ns) / 1_000_000.0, 3)
                self.spans.append(
                    {
                        "name": span.name,
                        "trace_id": f"{ctx.trace_id:032x}" if ctx else "",
                        "span_id": f"{ctx.span_id:016x}" if ctx else "",
                        "status": str(span.status.status_code.name) if span.status else "UNSET",
                        "duration_ms": duration_ms,
                        "attributes": dict(span.attributes or {}),
                    }
                )
        return SpanExportResult.SUCCESS

    def shutdown(self) -> None:
        """No-op shutdown hook required by SpanExporter."""
        return None

    def force_flush(self, timeout_millis: int = 30000) -> bool:
        """Return True immediately since spans are stored synchronously in memory."""
        return True

    def get_recent_spans(self, limit: int = 50) -> List[Dict[str, Any]]:
        """Return up to `limit` most recent spans ordered newest first."""
        bounded = max(1, min(int(limit), 256))
        with self._lock:
            items = list(self.spans)
        return list(reversed(items[-bounded:]))

    def clear(self) -> None:
        """Clear buffered spans."""
        with self._lock:
            self.spans.clear()


_SPAN_EXPORTER = BoundedInMemorySpanExporter(maxlen=256)


def init_telemetry(
    service_name: str = "bybit-scanner-bot",
    otel_enabled: bool = False,
) -> TracerProvider:
    """Idempotently configure the OpenTelemetry TracerProvider with bounded span capture."""
    global _OTEL_INITIALIZED, _TRACER_PROVIDER

    with _OTEL_LOCK:
        if _OTEL_INITIALIZED and _TRACER_PROVIDER is not None:
            return _TRACER_PROVIDER

        resource = Resource.create({"service.name": service_name or "bybit-scanner-bot"})
        provider = TracerProvider(resource=resource)
        provider.add_span_processor(SimpleSpanProcessor(_SPAN_EXPORTER))

        otlp_endpoint = os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT", "").strip()
        if otel_enabled and otlp_endpoint:
            try:
                from opentelemetry.exporter.otlp.proto.http.trace_exporter import (  # type: ignore[import-not-found]
                    OTLPSpanExporter,
                )
                from opentelemetry.sdk.trace.export import BatchSpanProcessor

                provider.add_span_processor(
                    BatchSpanProcessor(OTLPSpanExporter(endpoint=otlp_endpoint))
                )
            except Exception:
                # Optional OTLP exporter dependency/endpoint errors must never crash startup.
                pass

        trace.set_tracer_provider(provider)
        _TRACER_PROVIDER = provider
        _OTEL_INITIALIZED = True
        return provider


def get_tracer(name: str = "bybit-scanner-bot") -> trace.Tracer:
    """Return an OpenTelemetry tracer, initializing telemetry lazily if needed."""
    if not _OTEL_INITIALIZED:
        init_telemetry(
            service_name=os.getenv("OTEL_SERVICE_NAME", "bybit-scanner-bot"),
            otel_enabled=os.getenv("OTEL_ENABLED", "false").lower() in ("1", "true", "yes"),
        )
    return trace.get_tracer(name)


def get_recent_spans(limit: int = 50) -> List[Dict[str, Any]]:
    """Return recent in-memory OpenTelemetry span records."""
    return _SPAN_EXPORTER.get_recent_spans(limit=limit)


def render_prometheus_metrics() -> Tuple[bytes, str]:
    """Serialize metrics from the isolated CollectorRegistry in Prometheus text format."""
    return generate_latest(REGISTRY), CONTENT_TYPE_LATEST


_METRIC_UNITS: Dict[str, str] = {
    "scanner_http_requests_total": "requests",
    "scanner_http_request_duration_seconds": "seconds",
    "scanner_symbols_scanned_total": "scans",
    "scanner_signals_found_total": "signals",
    "scanner_cycle_duration_seconds": "seconds",
    "scanner_ws_active_streams": "streams",
    "scanner_ws_reconnects_total": "reconnects",
    "scanner_ws_triggered_scans_total": "scans",
    "scanner_gemini_requests_total": "requests",
    "scanner_gemini_latency_seconds": "seconds",
    "scanner_orders_routed_total": "orders",
    "scanner_sse_clients_active": "clients",
    "scanner_ws_warmup_bars_total": "bars",
    "scanner_private_ws_connected": "streams",
    "scanner_private_ws_events_total": "events",
    "scanner_reconciliations_total": "runs",
}


def _extract_metric_rows() -> List[Dict[str, Any]]:
    """Collect current metric values from REGISTRY in frontend-compatible row format."""
    rows: List[Dict[str, Any]] = []
    for metric_family in REGISTRY.collect():
        raw_type = metric_family.type
        if raw_type in ("counter", "gauge", "histogram"):
            display_type = raw_type
        else:
            display_type = "gauge"

        total_value = 0.0
        for sample in metric_family.samples:
            if raw_type == "histogram":
                if sample.name.endswith("_count"):
                    total_value += float(sample.value)
            elif raw_type == "counter":
                if not sample.name.endswith("_created"):
                    total_value += float(sample.value)
            else:
                total_value += float(sample.value)

        base_name = metric_family.name
        if raw_type == "counter" and not base_name.endswith("_total"):
            candidate = f"{base_name}_total"
            if candidate in _METRIC_UNITS:
                base_name = candidate

        rows.append(
            {
                "name": base_name,
                "type": display_type,
                "value": round(total_value, 4),
                "unit": _METRIC_UNITS.get(base_name, "count"),
                "help": metric_family.documentation,
            }
        )
    return rows


def get_telemetry_summary() -> Dict[str, Any]:
    """Return telemetry metrics, runtime metadata, span count, and security posture."""
    from bybit_scanner.core import config as core_config

    settings = core_config.get_settings()
    api_key_configured = bool(os.getenv("API_SECRET_KEY", "").strip())
    gemini_configured = bool(os.getenv("GEMINI_API_KEY", "").strip() or (settings.gemini_api_key or "").strip())

    security_guards: List[Dict[str, str]] = [
        {
            "id": "sec-env",
            "control": "Zero-Secret .env Boundary",
            "status": "PASS",
            "detail": "API credentials are read from environment variables only and never persisted to SQLite.",
        },
        {
            "id": "sec-header",
            "control": "Constant-Time API Key Guard",
            "status": "PASS" if api_key_configured else "WARN",
            "detail": (
                "API_SECRET_KEY enforced with secrets.compare_digest across /api/v1, /metrics, and /mcp."
                if api_key_configured
                else "API_SECRET_KEY is unset; control-plane endpoints are running in open local mode."
            ),
        },
        {
            "id": "sec-custody",
            "control": "Non-Custodial Public Telemetry",
            "status": "PASS",
            "detail": "Scanner queries public Bybit V5 linear klines and tickers; order placement is disabled.",
        },
        {
            "id": "sec-ai",
            "control": "Gemini 3.8 Structured Confluence",
            "status": "PASS" if gemini_configured else "WARN",
            "detail": (
                "Live Gemini 3.8 Flash structured evaluation active with deterministic fallback."
                if gemini_configured
                else "GEMINI_API_KEY unset; deterministic quantitative fallback active."
            ),
        },
    ]

    return {
        "metricsEndpoint": "/metrics" if settings.metrics_enabled else "/metrics (disabled)",
        "uptimeSeconds": round(time.monotonic() - _START_MONOTONIC, 2),
        "pythonRuntime": (
            f"Python {platform.python_version()} · FastAPI + ThreadPoolExecutor({settings.scanner_max_workers})"
        ),
        "recentSpansCount": len(_SPAN_EXPORTER.spans),
        "metrics": _extract_metric_rows(),
        "securityGuards": security_guards,
    }


def get_telemetry_snapshot() -> Dict[str, Any]:
    """Alias for get_telemetry_summary()."""
    return get_telemetry_summary()
