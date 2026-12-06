# Architecture Guide

This document describes the `src/bybit_scanner/` package topology, ZigZag-Fibonacci `v1`/`v2`/`v3` + MTF + 4H ADX regime state machine, causal backtesting and walk-forward optimization guarantees, CCXT multi-exchange execution router, SQLite WAL persistence, WebSocket auto warm-up + `confirm=true` + SSE event streaming, observability stack, and frontend proxy flow of **Bybit Scanner Bot**.

---

## Component Topology

| Layer | Module / Path | Responsibility |
| :---- | :------------ | :------------- |
| **Package Entrypoint** | `src/bybit_scanner/cli.py`, `__main__.py` | `python -m bybit_scanner --mode {api,mcp,worker,backtest,walk-forward}` unified CLI. |
| **Core & Persistence** | `src/bybit_scanner/core/` | Pydantic `Settings`, `validators.py`, constant-time `auth.py`, SQLite WAL `database.py`, `events.py` (`EventBus`), `logging_utils.py`, Prometheus + OTel `telemetry.py`. |
| **Domain Schemas** | `src/bybit_scanner/domain/schemas.py` | Pydantic v2 models (`SignalEvaluation`, `SettingsUpdateRequest`, `EvaluateSignalRequest`, `BacktestRequest`, `WalkForwardRequest`, `StreamStartRequest`, `OrderExecutionRequest`, `OrderExecutionResponse`, `ExchangeProfileInfo`, `ExecutionStatusResponse`, `FlattenPositionsRequest`). |
| **Market & Streaming** | `src/bybit_scanner/market/` | Keyless Bybit V5 REST client (`bybit_client.py`), async WS manager with REST warm-up & `confirm=true` queue (`stream_manager.py`), hybrid WS/REST scanner (`scanner_service.py`). |
| **Strategy & WFO** | `src/bybit_scanner/strategy/` | `zigzag_fib.py` (`v1`/`v2`/`v3`), causal `mtf_confluence.py`, causal 4H `regime.py`, `O(N*W)` `backtester.py`, 2D matrix + rolling OOS + `run_v3_finetune_grid` (`walk_forward.py`). |
| **Execution Engine** | `src/bybit_scanner/execution/` | 8 featured + 100+ CCXT `profiles.py`, `risk_guard.py` triple live gate & circuit breakers, SQLite `paper_ledger.py`, async `ccxt_router.py`. |
| **Integrations** | `src/bybit_scanner/integrations/` | `gemini_evaluator.py` (`gemini-3.8-flash` Interactions API + deterministic fallback) and lazy `telegram_notifier.py`. |
| **Interfaces (API / MCP)** | `src/bybit_scanner/interfaces/api/`, `interfaces/mcp/` | FastAPI 23 `/api/v1/*` routes (incl. SSE & execution), `/health/*`, `/metrics`, `MCPAuthMiddleware`, and independent 17-tool `MCPServer`. |
| **Web Control Plane** | `web/` | Next.js 16 App Router (`shadcn/ui` Zinc theme, 5 views) with `/api/v1/[...slug]` live-or-snapshot proxy and `EventSource` SSE client. |

> **Import Boundary**: `src/bybit_scanner/interfaces/mcp/server.py` imports exclusively from `core`, `domain`, `execution`, `integrations`, `market`, and `strategy`—never from `bybit_scanner.interfaces.api`.

---

## ZigZag & `1.272` Fibonacci State Machine (`v1` / `v2` / `v3`)

Implemented in `src/bybit_scanner/strategy/zigzag_fib.py`, `mtf_confluence.py`, and `regime.py`:

```mermaid
stateDiagram-v2
    [*] --> PivotScan: detect_alternating_zigzag(closes, highs, lows, period)
    PivotScan --> TripleSelect: Scan [a, x, b] newest to oldest
    TripleSelect --> QualityAndEMA: v3 checks ADX(14) >= 18, ATR% bounds, EMA50
    QualityAndEMA --> FibGrid: min_swing_pct >= 1.5%
    FibGrid --> PullbackCheck: Post-B touch in 0.382..0.786 without breaching X (1.0)
    PullbackCheck --> GeometryCheck: ATR-padded 1.272 SL, R:R >= 1.5
    GeometryCheck --> MTFFilter: Causal 1h HTF bias check (BULLISH/BEARISH)
    MTFFilter --> MacroRegime4H: v3 causal 4h ADX(14) + EMA50/EMA200 gate
    MacroRegime4H --> DelayedTrigger: v3 descending buy-delay / ascending sell-delay
    DelayedTrigger --> SignalEmitted: Long TP>Entry>SL or Short SL>Entry>TP
```

1. **Non-Repainting Pivot Confirmation**:
   - Pivot index `i` in `[period, n - period - 1]` is strictly confirmed only when `period` subsequent bars have closed.
   - `v2` and `v3` use `detect_alternating_zigzag` for strict `High <-> Low` alternation and pure bucket labeling (`HH`/`LH` vs prior high, `LL`/`HL` vs prior low).
2. **Causal Multi-Timeframe (MTF) Confluence (`mtf_confluence.py`)**:
   - `compute_htf_bias` combines `EMA20`/`EMA50` alignment with alternating HTF ZigZag structure (`BULLISH`, `BEARISH`, `NEUTRAL`).
   - `align_htf_biases_for_ltf` performs an `O(N + M)` two-pointer pass where HTF bar `h` is visible at LTF bar `t` iff `htf_open_ts + htf_interval_ms <= ltf_open_ts + ltf_interval_ms`, guaranteeing zero future HTF leakage.
3. **Causal 4H Macro Regime Gate (`regime.py`, `v3`)**:
   - `compute_macro_4h_regime` computes Wilder `ADX(14)` (`+DI`/`-DI`) and `EMA50`/`EMA200` on completed 4H bars, classifying `BULLISH_TREND`, `BEARISH_TREND`, or `CHOP_NEUTRAL`.
   - `align_macro_regimes_for_ltf` enforces `macro_open_ts + 14_400_000 <= ltf_open_ts + ltf_interval_ms` so future 4H data never leaks into 15m evaluations.
4. **Delayed Trailing Entry (`v3`)**:
   - Instead of filling immediately at signal bar close, `v3` registers a pending trigger (`close * (1 + offset_pct)` for LONG, `close * (1 - offset_pct)` for SHORT) over up to `entry_delay_bars=3` bars, ratcheting favorably (descending buy-delay / ascending sell-delay) and canceling if invalidated below/above `stop_loss`.

---

## Causal Backtester & Walk-Forward Optimization

### Sliding-Window Backtester (`src/bybit_scanner/strategy/backtester.py`)
- **Causal Prefix Guarantee**: Evaluates sliding window `[win_start : t + 1]` (`window_size = max(260, zigzag_period * 12)`) and enforces `t >= b_idx + zigzag_period`.
- **Conservative Intrabar Exits**: On every bar `t > entry_bar`, **stop-loss is checked before take-profit**:
  - `LONG`: `lows[t] <= stop_loss` before `highs[t] >= take_profit`.
  - `SHORT`: `highs[t] >= stop_loss` before `lows[t] <= take_profit`.
- **Chandelier Trailing Ratchet Stop**: When `trailing_stop=True`, `v3` defaults to `+1.5R` breakeven lock (`breakeven_r=1.5`) and `3.2 * ATR14` Chandelier trailing (`chandelier_atr_mult=3.2`; `v2` uses `+1.0R` / `2.2 * ATR14`), updated after bar `t`'s exit check so it governs bar `t + 1` causally.

### Walk-Forward & Fine-Tune Matrix (`src/bybit_scanner/strategy/walk_forward.py`)
- **`run_parameter_sensitivity_matrix`**: Sweeps `zigzag_periods x fee_bps_grid`, ranking parameters via `0.25 / 0.50 / 0.25` neighbor-smoothed plateau scoring.
- **`run_walk_forward_validation`**: Splits data chronologically into `n_splits` non-overlapping rolling `IS -> OOS` folds, selecting the top IS `zigzag_period` per fold and stitching `oos_equity_curve` alongside `oos_summary` and `stability_ratio`.
- **`run_v3_finetune_grid`**: Sweeps `chandelier_atr_mult` × `breakeven_r` × `trailing_entry_offset_pct` × `adx_min` over `v3` parameters.

---

## Multi-Exchange CCXT Execution Router & RiskGuard

Implemented in `src/bybit_scanner/execution/`:

- **Exchange Profiles (`profiles.py`)**: Defines 8 featured exchange profiles (`bybit`, `binance` -> `binanceusdm`/`binance`, `okx`, `bitget`, `gate`, `kucoin` -> `kucoinfutures`/`kucoin`, `mexc`, `hyperliquid` USDC) plus dynamic fallback resolution across all `100+` exchanges in `ccxt.exchanges`.
- **Paper Ledger (`paper_ledger.py`)**: Default `EXECUTION_MODE=paper` persists filled simulated orders, protective SL/TP IDs, partial/full `reduce_only` closes, and position flattening into SQLite `execution_orders` and `execution_positions` with zero network I/O.
- **RiskGuard (`risk_guard.py`)**:
  - **Triple Live Safety Gate**: Live orders require `EXECUTION_MODE=live`, `LIVE_TRADING_CONFIRMED=true`, and valid exchange API credentials.
  - **Circuit Breakers & Sizing**: Enforces `max_open_positions`, `max_notional_usd`, `max_risk_per_trade_pct`, `max_daily_loss_usd` daily realized PnL cutoff, and blocks `SHORT` orders on `spot` markets.
- **Async CCXT Router (`ccxt_router.py`)**:
  - Deduplicates retries via `client_order_id`.
  - For `swap` futures: sets leverage (`set_leverage`) and attaches protective SL/TP orders with `reduceOnly=True`.
  - For `spot`: never sends `reduceOnly`, clamps protective size to free base balance via `fetch_balance()`, and uses `create_oco_order` when supported or falls back to separate SL/TP orders.

---

## SQLite WAL Persistence, WS Warm-Up & SSE EventBus

- **SQLite WAL (`src/bybit_scanner/core/database.py`)**: Every connection uses `PRAGMA journal_mode=WAL;`, `PRAGMA synchronous=NORMAL;`, `PRAGMA busy_timeout=30000;`, and `write_transaction()` (`BEGIN IMMEDIATE`) to prevent `SQLITE_BUSY` across concurrent threads. `ALLOWED_KV_TABLES = frozenset({"settings", "messages"})` blocks SQL injection on KV lookups.
- **Bybit V5 WS Manager (`src/bybit_scanner/market/stream_manager.py`)**:
  - `warmup_kline_buffers()` pre-loads up to `250` closed REST candles per `kline.<interval>.<symbol>` topic (dropping the last forming bar and incrementing `scanner_ws_warmup_bars_total`) before live WS events arrive.
  - Sends `{"op": "ping"}` every `20.0s`, enqueues `confirmed_kline_queue` **only when `confirm=true`**, and publishes `ws_kline_closed` events to `EventBus`.
- **EventBus & SSE (`src/bybit_scanner/core/events.py`)**: Publishes `scanner_status`, `signal_emitted`, `ws_kline_closed`, and `order_updated` events to `GET /api/v1/events/stream` SSE subscribers.

---

## FastAPI, Telemetry, MCP & Gemini 3.8 Flash

### FastAPI Control Plane (`23 /api/v1/*` Routes)
- **Public Health & Metrics**: `GET /health/live`, `GET /health/ready`, `GET /metrics` (`404` when `METRICS_ENABLED=false`).
- **Scanner, Signals, Backtest, Streams & SSE (`16` routes)**:
  - `GET /api/v1/status`, `GET /api/v1/telemetry`, `POST /api/v1/scanner/start`, `POST /api/v1/scanner/stop`, `GET /api/v1/scanner/scan/{symbol}`, `GET /api/v1/signals`, `GET /api/v1/symbols/top`, `GET /api/v1/settings`, `PUT /api/v1/settings`, `POST /api/v1/ai/evaluate`, `POST /api/v1/backtest`, `POST /api/v1/backtest/walk-forward`, `GET /api/v1/streams/status`, `POST /api/v1/streams/start`, `POST /api/v1/streams/stop`, `GET /api/v1/events/stream`.
- **Multi-Exchange Execution (`7` routes)**:
  - `GET /api/v1/execution/exchanges`, `GET /api/v1/execution/status`, `GET /api/v1/execution/orders`, `GET /api/v1/execution/positions`, `POST /api/v1/execution/orders`, `POST /api/v1/execution/orders/{client_order_id}/cancel`, `POST /api/v1/execution/positions/flatten`.

### Observability (`src/bybit_scanner/core/telemetry.py`)
- Isolated `CollectorRegistry` (`REGISTRY`) with **13 scanner metrics**:
  - `scanner_http_requests_total`, `scanner_http_request_duration_seconds`, `scanner_symbols_scanned_total`, `scanner_signals_found_total`, `scanner_cycle_duration_seconds`, `scanner_ws_active_streams`, `scanner_ws_reconnects_total`, `scanner_ws_triggered_scans_total`, `scanner_gemini_requests_total`, `scanner_gemini_latency_seconds`, `scanner_orders_routed_total`, `scanner_sse_clients_active`, `scanner_ws_warmup_bars_total`.
- Configures OpenTelemetry `TracerProvider` with `BoundedInMemorySpanExporter(maxlen=256)` and optional `OTLPSpanExporter`.

### 17-Tool MCP Server (`src/bybit_scanner/interfaces/mcp/server.py`)
Mounted at `/mcp` via `MCPAuthMiddleware` (stateless Streamable HTTP) and runnable via `stdio`:
- `get_scanner_status`, `start_market_scanner`, `stop_market_scanner`, `scan_single_symbol`, `get_recent_signals`, `evaluate_signal_with_gemini`, `run_signal_backtest`, `run_walk_forward_matrix`, `get_scanner_settings`, `update_scanner_settings`, `manage_websocket_streams`, `get_telemetry_summary`, `get_top_volume_symbols`, `list_supported_exchanges`, `execute_signal_order`, `get_execution_ledger`, `flatten_execution_positions`.

### Gemini 3.8 Flash Evaluator (`src/bybit_scanner/integrations/gemini_evaluator.py`)
- `resolve_gemini_model()` defaults to `gemini-3.8-flash` and auto-upgrades legacy prefixes (`gemini-2.5-`, `gemini-2.0-`, `gemini-1.5-`, `gemini-1.0-`).
- Uses `genai.Client(api_key=...).interactions.create(...)` with `SignalEvaluation.model_json_schema()`, falling back to deterministic quantitative validation when `GEMINI_API_KEY` is unset or an error occurs.

---

## Next.js Proxy & SSE Flow

Implemented in `web/src/app/api/v1/[...slug]/route.ts`, `web/src/components/dashboard-shell.tsx`, and `web/src/lib/api-client.ts`:
1. Browser components call `/api/v1/*` on the Next.js server (`:3219`) and subscribe to `/api/v1/events/stream` via `EventSource`.
2. The catch-all proxy forwards `GET`, `PUT`, and `POST` requests to `FASTAPI_BASE_URL` (default `http://127.0.0.1:8000`), injecting `X-API-Key` when configured.
3. Live responses carry `X-Bybit-Control-Source: live`; offline requests degrade cleanly to deterministic snapshots (`X-Bybit-Control-Source: snapshot`).
