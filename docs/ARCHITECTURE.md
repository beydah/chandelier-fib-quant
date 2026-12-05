# Architecture Guide

This document describes the runtime topology, quantitative signal state machine, causal backtesting guarantees, persistence layer, streaming engine, observability stack, and frontend proxy flow of **Bybit Scanner Bot**.

---

## Component Topology

| Layer | Module / Path | Responsibility |
| :---- | :------------ | :------------- |
| **Unified CLI** | `cli.py` | Launches `api` (`uvicorn`), `mcp` (`stdio`), `headless` (`headless_main.py`), or `gui` (`PyQt6`). |
| **Core & Persistence** | `backend/core/` | Pydantic `Settings`, SQLite WAL connection pool & `BEGIN IMMEDIATE` transactions, Prometheus + OpenTelemetry telemetry. |
| **Market & Streaming** | `backend/market/` | Keyless Bybit V5 REST client (`bybit_service.py`), `ThreadPoolExecutor` scanner loop (`scanner_engine.py`), async WebSocket stream manager (`websocket_service.py`). |
| **Strategy & Backtest** | `backend/trade/` | ZigZag pivot detection & AxB Fibonacci state machine (`signal_logic.py`), non-repainting backtester (`backtester.py`), thread-safe `Signal_Que`. |
| **AI Confluence** | `backend/ai/` | `gemini_service.py` using `google-genai` Interactions API (`gemini-3.8-flash`) with deterministic fallback. |
| **API & MCP** | `backend/api/`, `backend/mcp/` | FastAPI `/api/v1/*` routes, `/health/*`, `/metrics`, ASGI `MCPAuthMiddleware`, and 12-tool `MCPServer`. |
| **Notifications & Logs** | `backend/notification/`, `backend/logger/` | Lazy Telegram bot (`telegram_service.py`), SQLite user repository, structured SQLite audit logs. |
| **Web Control Plane** | `web/` | Next.js 16 App Router (`shadcn/ui` Zinc theme) with `/api/v1/[...slug]` live-or-snapshot proxy. |

---

## ZigZag & `1.272` Fibonacci State Machine

Implemented in `backend/trade/signal_logic.py`:

```mermaid
stateDiagram-v2
    [*] --> PivotScan: F_Get_ZigZag(close, high, low, p_period)
    PivotScan --> TripleSelect: Scan [a, x, b] newest to oldest
    TripleSelect --> AmplitudeCheck: Match HH-LH-HH (long) or LL-LH-LL (short)
    AmplitudeCheck --> TripleSelect: abs(b - x) / x < 2%
    AmplitudeCheck --> FibGrid: >= 2% swing amplitude
    FibGrid --> ChainValidation: Compute 0.0..1.0 and 1.272 SL
    ChainValidation --> TripleSelect: Ordered chain failed (0.382 -> 0.5 -> 0.618 -> 0.786 -> 1.0)
    ChainValidation --> GeometryCheck: Chain valid between a_idx and b_idx
    GeometryCheck --> TripleSelect: Invalid TP / Entry / SL ordering
    GeometryCheck --> SignalEmitted: Long TP>Entry>SL or Short SL>Entry>TP
```

1. **Non-Repainting Pivot Confirmation (`F_Get_ZigZag`)**:
   - Bar `i` in `[p_period, len(close) - p_period - 1]` is a strict local high if `p_high[i] > p_high[j]` for all `j != i` in `[i - p_period, i + p_period]`, labeled `HH` when above all prior highs or `LH` otherwise.
   - Bar `i` is a strict local low if `p_low[i] < p_low[j]` for all `j != i` in `[i - p_period, i + p_period]`, labeled `LL` when below all prior lows or `HL` otherwise.
2. **Newest-Swing Priority**:
   - `_evaluate_signal_pattern` iterates confirmed triples `(a, x, b)` from `len(zigzag_points) - 3` down to `0`, guaranteeing the newest qualifying structure wins.
3. **Ordered Fibonacci Retracement Chain (`_validate_fib_chain`)**:
   - Scans backward from `b_idx` to `a_idx` requiring sequential bar touches in order: `(0.382 without 0.01) -> (0.5 without 0.236) -> (0.618 without 0.382) -> (0.786 without 0.618) -> (1.0)`.
4. **`1.272` Stop-Loss & Risk/Reward Geometry**:
   - **Long (`HH-LH-HH`)**: `diff = b_price - x_price`, `0.0 = b_price`, `1.0 = x_price`, `stop_loss = fib["1.272"] = x_price - diff * 0.272`. Validates `take_profit > entry > stop_loss`.
   - **Short (`LL-LH-LL`)**: `diff = x_price - b_price`, `0.0 = b_price`, `1.0 = x_price`, `stop_loss = fib["1.272"] = x_price + diff * 0.272`. Validates `stop_loss > entry > take_profit`.
   - `risk_reward` is strictly positive (`round(reward / risk, 4)`).

---

## Causal Non-Repainting Backtester

Implemented in `backend/trade/backtester.py` (`run_zigzag_fib_backtest`):

- **Strict Causal Prefix Slicing**: At each bar `t` (`t >= zigzag_period * 2` and `t < n_bars - 1`), signal evaluation only receives `closes[:t + 1]`, `highs[:t + 1]`, and `lows[:t + 1]`. Because `F_Get_ZigZag` requires `zigzag_period` trailing confirmation bars, pivot `b_idx` is explicitly verified with `t >= b_idx + zigzag_period`.
- **Prefix Invariance**: Trades discovered on a prefix `candles[:k]` match the corresponding prefix of trades on full `candles` (until exit conditions diverge past bar `k`).
- **Conservative Intrabar Ordering**: On every bar `t > entry_bar` while a position is open, **stop-loss is evaluated before take-profit**:
  - `LONG`: checks `lows[t] <= stop_loss` before `highs[t] >= take_profit`.
  - `SHORT`: checks `highs[t] >= stop_loss` before `lows[t] <= take_profit`.
- **Execution Friction**: Applies `slippage_bps` adversely and `fee_bps` proportionally on both entry and exit (`total_fees = entry_fee + exit_fee`), then records mark-to-market equity in `equity_curve`.

---

## SQLite WAL Persistence & Concurrency

Implemented in `backend/core/database.py`:

- **WAL & Pragmas**: Every `get_connection()` enables `PRAGMA journal_mode=WAL;`, `PRAGMA synchronous=NORMAL;`, `PRAGMA busy_timeout=30000;`, and `timeout=30.0` with `check_same_thread=False`.
- **Serialized Immediate Writes**: `write_transaction()` acquires a process-wide `threading.Lock` (`_db_lock`) and opens `BEGIN IMMEDIATE`, preventing SQLite `SQLITE_BUSY` / `database is locked` errors under multi-threaded `ThreadPoolExecutor` scans.
- **SQL Injection Guard (`ALLOWED_KV_TABLES`)**: `kv_get`, `kv_set`, and `kv_get_all` enforce `_validate_kv_table(table)` against `frozenset({"settings", "messages"})` and dispatch only through static query maps (`_KV_SELECT_ONE`, `_KV_UPSERT`, `_KV_SELECT_ALL`). Any unsupported table name raises `ValueError`.
- **Schema**: `settings`, `periods`, `logs`, `users`, `messages`, `buttons`, and `signals` (indexed on `(symbol, direction)`).

---

## Bybit V5 Public WebSocket Stream Manager

Implemented in `backend/market/websocket_service.py` (`BybitPublicStreamManager`):

- **Endpoints**: Defaults to `wss://stream.bybit.com/v5/public/linear` (or `stream-testnet.bybit.com` when `testnet=True` or custom `base_ws_url`).
- **Subscription Lifecycle**: Sends `{"op": "subscribe", "args": [...]}` on connect and supports dynamic `subscribe()` / `unsubscribe()` calls while connected.
- **20-Second Heartbeat**: `_heartbeat_loop` disables library-level pings (`ping_interval=None`) and transmits Bybit's application-level JSON heartbeat `{"op": "ping"}` every `DEFAULT_HEARTBEAT_SECONDS = 20.0` (configurable for tests).
- **Bounded Queue & Backoff**: Dispatches parsed messages to a bounded `asyncio.Queue(maxsize=1000)` and optional `on_message` callback; reconnects with exponential backoff (`reconnect_delay` capped at `max_reconnect_delay`) until `stop()` sets `_stop_event`.

---

## FastAPI, Telemetry, MCP & Gemini 3.8 Flash

### FastAPI Control Plane (`backend/api/app.py`, `backend/api/routes.py`)
- **Public Health**: `GET /health/live` and `GET /health/ready` (verifies SQLite WAL status and MCP mount).
- **Metrics**: `GET /metrics` serves Prometheus exposition text when `METRICS_ENABLED` is true (returns `404` when disabled).
- **14 `/api/v1/*` Routes**:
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
  12. `GET /api/v1/streams/status`
  13. `POST /api/v1/streams/start`
  14. `POST /api/v1/streams/stop`

### Observability (`backend/core/telemetry.py`)
- Uses an isolated `CollectorRegistry` (`REGISTRY`) with **9 scanner metrics**:
  - `scanner_http_requests_total`
  - `scanner_http_request_duration_seconds`
  - `scanner_symbols_scanned_total`
  - `scanner_signals_found_total`
  - `scanner_cycle_duration_seconds`
  - `scanner_ws_active_streams`
  - `scanner_ws_reconnects_total`
  - `scanner_gemini_requests_total`
  - `scanner_gemini_latency_seconds`
- Configures OpenTelemetry `TracerProvider` with `BoundedInMemorySpanExporter(maxlen=256)` and optional `OTLPSpanExporter` when `OTEL_ENABLED=true` and `OTEL_EXPORTER_OTLP_ENDPOINT` is set.

### 12-Tool MCP Server (`backend/mcp/server.py`)
Mounted at `/mcp` via `MCPAuthMiddleware` (stateless Streamable HTTP) and runnable via `stdio`:
- `get_scanner_status`, `start_market_scanner`, `stop_market_scanner`, `scan_single_symbol`, `get_recent_signals`, `evaluate_signal_with_gemini`, `run_signal_backtest`, `get_scanner_settings`, `update_scanner_settings`, `manage_websocket_streams`, `get_telemetry_summary`, `get_top_volume_symbols`.

### Gemini 3.8 Flash Evaluator (`backend/ai/gemini_service.py`)
- `resolve_gemini_model()` defaults to `gemini-3.8-flash` and automatically upgrades deprecated prefixes (`gemini-2.5-`, `gemini-2.0-`, `gemini-1.5-`, `gemini-1.0-`).
- When `GEMINI_API_KEY` is configured, calls `genai.Client(api_key=...).interactions.create(...)` with `SignalEvaluation.model_json_schema()` inside a `gemini.evaluate_signal` OpenTelemetry span.
- When `GEMINI_API_KEY` is missing or an upstream error occurs, computes a deterministic `SignalEvaluation` (`mode="deterministic_fallback"`) based on `take_profit` / `price` / `stop_loss` ordering and `risk_reward` thresholds (`>= 1.5` -> `CONFIRMED`, `>= 1.0` -> `WATCH`, `< 1.0` -> `REJECTED`).

---

## Next.js Proxy & Fallback Flow

Implemented in `web/src/app/api/v1/[...slug]/route.ts` and `web/src/lib/api-client.ts`:

1. Browser components call `/api/v1/*` on the Next.js server (port `3219`).
2. The catch-all route handler forwards `GET`, `PUT`, and `POST` requests to `FASTAPI_BASE_URL` (default `http://127.0.0.1:8000`) with a `1200ms` abort timeout, injecting `X-API-Key` from incoming headers or `NEXT_PUBLIC_API_KEY`.
3. If FastAPI returns `2xx`, Next.js returns the live payload tagged with `X-Bybit-Control-Source: live`.
4. If FastAPI is unreachable or errors, Next.js returns deterministic offline snapshots (`INITIAL_CONTROL_PLANE_SNAPSHOT`) tagged with `X-Bybit-Control-Source: snapshot` (or echoes validated `PUT`/`POST` updates in snapshot mode), keeping the dashboard usable in standalone frontend demos.
