# Architecture Guide

This document describes the `src/bybit_scanner/` package topology, ZigZag-Fibonacci `v1`/`v2` + MTF state machine, causal backtesting and walk-forward optimization guarantees, SQLite WAL persistence, WebSocket `confirm=true` streaming engine, observability stack, and frontend proxy flow of **Bybit Scanner Bot**.

---

## Component Topology

| Layer | Module / Path | Responsibility |
| :---- | :------------ | :------------- |
| **Package Entrypoint** | `src/bybit_scanner/cli.py`, `__main__.py` | `python -m bybit_scanner --mode {api,mcp,worker,backtest,walk-forward}` unified CLI. |
| **Core & Persistence** | `src/bybit_scanner/core/` | Pydantic `Settings`, `validators.py`, constant-time `auth.py`, SQLite WAL `database.py`, `logging_utils.py`, Prometheus + OTel `telemetry.py`. |
| **Domain Schemas** | `src/bybit_scanner/domain/schemas.py` | Pydantic v2 models (`SignalEvaluation`, `SettingsUpdateRequest`, `EvaluateSignalRequest`, `BacktestRequest`, `WalkForwardRequest`, `StreamStartRequest`). |
| **Market & Streaming** | `src/bybit_scanner/market/` | Keyless Bybit V5 REST client (`bybit_client.py`), async WS manager with `confirm=true` queue (`stream_manager.py`), hybrid WS/REST scanner (`scanner_service.py`). |
| **Strategy & WFO** | `src/bybit_scanner/strategy/` | `zigzag_fib.py` (`v1` & `v2`), causal `mtf_confluence.py`, `O(N*W)` `backtester.py`, 2D matrix + rolling OOS `walk_forward.py`. |
| **Integrations** | `src/bybit_scanner/integrations/` | `gemini_evaluator.py` (`gemini-3.8-flash` Interactions API + deterministic fallback) and lazy `telegram_notifier.py`. |
| **Interfaces (API / MCP)** | `src/bybit_scanner/interfaces/api/`, `interfaces/mcp/` | FastAPI 15 `/api/v1/*` routes, `/health/*`, `/metrics`, `MCPAuthMiddleware`, and independent 13-tool `MCPServer`. |
| **Web Control Plane** | `web/` | Next.js 16 App Router (`shadcn/ui` Zinc theme) with `/api/v1/[...slug]` live-or-snapshot proxy. |

> **Import Boundary**: `src/bybit_scanner/interfaces/mcp/server.py` imports exclusively from `core`, `domain`, `integrations`, `market`, and `strategy`—never from `bybit_scanner.interfaces.api`.

---

## ZigZag & `1.272` Fibonacci State Machine (`v1` & `v2` + MTF)

Implemented in `src/bybit_scanner/strategy/zigzag_fib.py` and `mtf_confluence.py`:

```mermaid
stateDiagram-v2
    [*] --> PivotScan: detect_alternating_zigzag(closes, highs, lows, period)
    PivotScan --> TripleSelect: Scan [a, x, b] newest to oldest
    TripleSelect --> MomentumAndEMA: v2 requires rebound + EMA50 alignment
    MomentumAndEMA --> FibGrid: min_swing_pct >= 1.5%
    FibGrid --> PullbackCheck: Post-B touch in 0.382..0.786 without breaching X (1.0)
    PullbackCheck --> GeometryCheck: ATR-padded 1.272 SL, R:R >= 1.5
    GeometryCheck --> MTFFilter: Optional causal HTF bias check (BULLISH/BEARISH)
    MTFFilter --> SignalEmitted: Long TP>Entry>SL or Short SL>Entry>TP
```

1. **Non-Repainting Pivot Confirmation**:
   - Pivot index `i` in `[period, n - period - 1]` is strictly confirmed only when `period` subsequent bars have closed.
   - `v2` uses `detect_alternating_zigzag` for strict `High <-> Low` alternation and pure bucket labeling (`HH`/`LH` vs prior high, `LL`/`HL` vs prior low).
2. **Causal Multi-Timeframe (MTF) Confluence (`mtf_confluence.py`)**:
   - `compute_htf_bias` combines `EMA20`/`EMA50` alignment with alternating HTF ZigZag structure (`BULLISH`, `BEARISH`, `NEUTRAL`).
   - `align_htf_biases_for_ltf` performs an `O(N + M)` two-pointer pass where HTF bar `h` is visible at LTF bar `t` iff `htf_open_ts + htf_interval_ms <= ltf_open_ts + ltf_interval_ms`, guaranteeing zero future HTF leakage.

---

## Causal Backtester & Walk-Forward Optimization

### Sliding-Window Backtester (`src/bybit_scanner/strategy/backtester.py`)
- **Causal Prefix Guarantee**: Evaluates sliding window `[win_start : t + 1]` (`window_size = max(260, zigzag_period * 12)`) and enforces `t >= b_idx + zigzag_period`.
- **Conservative Intrabar Exits**: On every bar `t > entry_bar`, **stop-loss is checked before take-profit**:
  - `LONG`: `lows[t] <= stop_loss` before `highs[t] >= take_profit`.
  - `SHORT`: `highs[t] >= stop_loss` before `lows[t] <= take_profit`.
- **Trailing Ratchet Stop**: When `trailing_stop=True`, reaching `+1.0R` locks breakeven and ratchets `2.2 * ATR14` behind the favorable excursion after bar `t`'s exit check so it governs bar `t + 1` causally.

### Walk-Forward & Sensitivity Matrix (`src/bybit_scanner/strategy/walk_forward.py`)
- **`run_parameter_sensitivity_matrix`**: Sweeps `zigzag_periods x fee_bps_grid`, ranking parameters via `0.25 / 0.50 / 0.25` neighbor-smoothed plateau scoring to avoid brittle single-point spikes.
- **`run_walk_forward_validation`**: Splits data chronologically into `n_splits` non-overlapping rolling `IS -> OOS` folds, selecting the top IS `zigzag_period` per fold, stitching compounded `oos_equity_curve`, and reporting `oos_summary` + `stability_ratio`.

---

## SQLite WAL Persistence & Concurrency

Implemented in `src/bybit_scanner/core/database.py`:

- **WAL & Pragmas**: Every `get_connection()` sets `PRAGMA journal_mode=WAL;`, `PRAGMA synchronous=NORMAL;`, and `PRAGMA busy_timeout=30000;` with `check_same_thread=False`.
- **Serialized Immediate Writes**: `write_transaction()` acquires `_db_lock` and opens `BEGIN IMMEDIATE`, eliminating `SQLITE_BUSY` errors under `ThreadPoolExecutor` scans.
- **SQL Injection Guard (`ALLOWED_KV_TABLES`)**: `kv_get`, `kv_set`, and `kv_get_all` restrict table names to `frozenset({"settings", "messages"})` and dispatch via static SQL dictionaries.

---

## Bybit V5 Public WebSocket Stream Manager (`confirm=true`)

Implemented in `src/bybit_scanner/market/stream_manager.py` (`BybitPublicStreamManager`) and `scanner_service.py`:

- **Endpoints**: Defaults to `wss://stream.bybit.com/v5/public/linear` (or `stream-testnet.bybit.com` when `BYBIT_TESTNET=true`).
- **20-Second Application Heartbeat**: Disables library pings (`ping_interval=None`) and sends `{"op": "ping"}` every `20.0s`, tracking pong RTT (`last_pong_rtt_ms`).
- **Confirmed Bar Event Queue**: `_handle_kline_topic` updates the rolling `deque(maxlen=350)` per `(symbol, interval)` for forming candles, and enqueues an event into `confirmed_kline_queue` **only when `item.get("confirm") is True`**.
- **Event-Driven Scan Loop**: `run_ws_kline_consumer` drains `confirmed_kline_queue`, invalidates the cached HTF bias for `(symbol, interval)`, and invokes `process_confirmed_ws_event` -> `scan_single_symbol(..., trigger_source="websocket")`, falling back to `_run_rest_sweep` when WS is disconnected.

---

## FastAPI, Telemetry, MCP & Gemini 3.8 Flash

### FastAPI Control Plane (`src/bybit_scanner/interfaces/api/`)
- **Public Health**: `GET /health/live` and `GET /health/ready` (verifies SQLite WAL status and MCP mount).
- **Metrics**: `GET /metrics` serves Prometheus exposition text when `METRICS_ENABLED` is true (`404` when disabled).
- **15 `/api/v1/*` Routes**:
  1. `GET /api/v1/status`
  2. `GET /api/v1/telemetry`
  3. `POST /api/v1/scanner/start`
  4. `POST /api/v1/scanner/stop`
  5. `GET /api/v1/scanner/scan/{symbol}`
  6. `GET /api/v1/signals`
  7. `GET /api/v1/symbols/top`
  8. `GET /api/v1/settings`
  9. `PUT /api/v1/settings`
  10. `POST /api/v1/ai/evaluate`
  11. `POST /api/v1/backtest`
  12. `POST /api/v1/backtest/walk-forward`
  13. `GET /api/v1/streams/status`
  14. `POST /api/v1/streams/start`
  15. `POST /api/v1/streams/stop`

### Observability (`src/bybit_scanner/core/telemetry.py`)
- Uses an isolated `CollectorRegistry` (`REGISTRY`) with **10 scanner metrics**:
  - `scanner_http_requests_total`, `scanner_http_request_duration_seconds`, `scanner_symbols_scanned_total`, `scanner_signals_found_total`, `scanner_cycle_duration_seconds`, `scanner_ws_active_streams`, `scanner_ws_reconnects_total`, `scanner_ws_triggered_scans_total`, `scanner_gemini_requests_total`, `scanner_gemini_latency_seconds`.
- Configures OpenTelemetry `TracerProvider` with `BoundedInMemorySpanExporter(maxlen=256)` and optional `OTLPSpanExporter`.

### 13-Tool MCP Server (`src/bybit_scanner/interfaces/mcp/server.py`)
Mounted at `/mcp` via `MCPAuthMiddleware` (stateless Streamable HTTP) and runnable via `stdio`:
- `get_scanner_status`, `start_market_scanner`, `stop_market_scanner`, `scan_single_symbol`, `get_recent_signals`, `evaluate_signal_with_gemini`, `run_signal_backtest`, `run_walk_forward_matrix`, `get_scanner_settings`, `update_scanner_settings`, `manage_websocket_streams`, `get_telemetry_summary`, `get_top_volume_symbols`.

### Gemini 3.8 Flash Evaluator (`src/bybit_scanner/integrations/gemini_evaluator.py`)
- `resolve_gemini_model()` defaults to `gemini-3.8-flash` and auto-upgrades legacy prefixes (`gemini-2.5-`, `gemini-2.0-`, `gemini-1.5-`, `gemini-1.0-`).
- Uses `genai.Client(api_key=...).interactions.create(...)` with `SignalEvaluation.model_json_schema()`, falling back to deterministic quantitative validation when `GEMINI_API_KEY` is unset or an error occurs.

---

## Next.js Proxy & Fallback Flow

Implemented in `web/src/app/api/v1/[...slug]/route.ts` and `web/src/lib/api-client.ts`:
1. Browser components call `/api/v1/*` on the Next.js server (`:3219`).
2. The catch-all handler forwards `GET`, `PUT`, and `POST` requests to `FASTAPI_BASE_URL` (default `http://127.0.0.1:8000`) with a `1200ms` timeout, injecting `X-API-Key` when configured.
3. Live responses carry `X-Bybit-Control-Source: live`; offline requests degrade cleanly to deterministic snapshots (`X-Bybit-Control-Source: snapshot`).
