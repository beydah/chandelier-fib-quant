# Bybit Trading Bot

<div align="left">
  <img src="https://img.shields.io/badge/Python-3.11%2B-3b82f6?style=flat-square" alt="Python 3.11+">
  <img src="https://img.shields.io/badge/FastAPI-23%20v1%20Routes%20%2B%20SSE-10b981?style=flat-square" alt="FastAPI">
  <img src="https://img.shields.io/badge/Next.js%2016-5%20Views%20Zinc%20UI-18181b?style=flat-square" alt="Next.js 16">
  <img src="https://img.shields.io/badge/MCP-17%20Tools-8b5cf6?style=flat-square" alt="MCP Server">
  <img src="https://img.shields.io/badge/CCXT-100%2B%20Exchanges-06b6d4?style=flat-square" alt="CCXT Multi-Exchange">
  <img src="https://img.shields.io/badge/Gemini-3.8%20Flash-f59e0b?style=flat-square" alt="Gemini 3.8 Flash">
  <img src="https://img.shields.io/badge/SQLite-WAL%20Mode-64748b?style=flat-square" alt="SQLite WAL">
  <img src="https://img.shields.io/badge/License-MIT-22c55e?style=flat-square" alt="MIT License">
</div>

Keyless-capable **Bybit V5 Linear Perpetual Futures** ZigZag-Fibonacci `v1`/`v2`/`v3` + MTF + 4H ADX regime scanner, causal non-repainting backtester and walk-forward optimizer, **CCXT multi-exchange execution router** (paper-first SQLite ledger + triple-gated live execution across 8 featured venues and 100+ CCXT exchanges), **FastAPI** `/api/v1` + **SSE** control plane, **17-tool MCP** server, **Gemini 3.8 Flash** confluence evaluator, and **Next.js 16** (`shadcn/ui` Zinc) operations console.

---

## Product showcase

![Bybit Trading Bot demo: market chart, strategy checklist, and simulation controls](../assets/showcase/scanner-showcase.gif)

The animation uses synthetic market data.

<table>
  <tr>
    <td width="50%">
      <img src="../assets/showcase/01-live-scanner-signals.png" alt="Live Scanner Signals" width="100%">
      <br><strong>Live Scanner &amp; Signals</strong> — Multi-symbol USDT perpetual scan stream, Gemini 3.8 Flash confluence, and one-click order ticket routing.
    </td>
    <td width="50%">
      <img src="../assets/showcase/02-zigzag-fibonacci-inspector.png" alt="ZigZag Fibonacci Inspector" width="100%">
      <br><strong>ZigZag &amp; Fibonacci Inspector</strong> — Confirmed <code>HH-HL-HH</code> / <code>LL-LH-LL</code> pivot inspector with <code>1.272</code> invalidation geometry.
    </td>
  </tr>
  <tr>
    <td width="50%">
      <img src="../assets/showcase/03-non-repainting-backtest.png" alt="Non-Repainting Backtester" width="100%">
      <br><strong>Non-Repainting v3 Backtest &amp; WFO</strong> — Causal prefix evaluation (<code>t &ge; b_idx + zigzag_period</code>), 4H ADX regime gate, delayed entry, Chandelier trailing, and 4-fold WFO.
    </td>
    <td width="50%">
      <img src="../assets/showcase/04-streams-telemetry-settings.png" alt="Streams Telemetry and Settings" width="100%">
      <br><strong>Streams, SSE &amp; Telemetry</strong> — REST WS warm-up status, <code>confirm=true</code> heartbeats, 13 Prometheus metrics, OTel spans, and runtime tuning.
    </td>
  </tr>
  <tr>
    <td colspan="2">
      <img src="../assets/showcase/05-multi-exchange-execution.png" alt="Multi-Exchange CCXT Execution Router" width="100%">
      <br><strong>Multi-Exchange CCXT Execution &amp; RiskGuard</strong> — 8 featured venues (Bybit, Binance, OKX, Bitget, Gate.io, KuCoin, MEXC, Hyperliquid) plus 100+ dynamic CCXT IDs, paper dry-run bracket ledger, and triple-gated live execution safety lock.
    </td>
  </tr>
</table>

---

## System Architecture

```mermaid
flowchart LR
    BYBIT_REST["Bybit V5 Public REST\n(klines, tickers, instruments)"]
    BYBIT_WS["Bybit V5 Public Linear WS\nwss://stream.bybit.com/v5/public/linear"]

    subgraph CORE["src/bybit_scanner/ (Python 3.11+)"]
        WS["BybitPublicStreamManager\nREST Warm-Up + confirm=true Queue"]
        SCAN["ScannerService\nWS-Triggered + ThreadPoolExecutor REST Fallback"]
        STRAT["Strategy Engine (v1 / v2 / v3)\nAlternating ZigZag + 1h MTF + 4h ADX(14) + Chandelier"]
        BT["Causal Backtester & Walk-Forward\nt >= b_idx + zigzag_period + v3 Fine-Tune Grid"]
        EXEC["CCXT Execution Router\n8 Featured + 100+ CCXT + RiskGuard + PaperLedger"]
        BUS["EventBus & SSE\nReal-time snapshot/signal/order push"]
        DB[("SQLite WAL\nSignals, Settings, Execution Ledger")]
        AI["Gemini 3.8 Flash\nInteractions API + Quantitative Fallback"]
        OBS["Telemetry\n13 Prometheus Metrics + OTel Spans"]
    end

    API["FastAPI Control Plane\n23 /api/v1/* + SSE, /health/*, /metrics, /mcp"]
    MCP["MCP Server (17 Tools)\nstdio & Streamable HTTP"]
    WEB["Next.js 16 Zinc UI (5 Views)\n/api/v1/[...slug] Proxy + EventSource SSE"]
    CCXT["100+ CCXT Exchanges\n(Swap Futures & Spot)"]
    TG["Telegram Notifier\nLazy Polling & Commands"]

    BYBIT_REST --> WS
    BYBIT_REST --> SCAN
    BYBIT_WS <--> WS
    WS -->|confirm=true| SCAN
    SCAN --> STRAT --> DB
    SCAN -->|optional auto_execute| EXEC
    BT --> STRAT
    EXEC --> DB
    EXEC -->|live mode gated| CCXT
    SCAN --> BUS
    EXEC --> BUS
    SCAN --> TG
    API --> SCAN
    API --> BT
    API --> AI
    API --> WS
    API --> EXEC
    API --> BUS
    API --> OBS
    API <--> DB
    MCP --> SCAN
    MCP --> BT
    MCP --> AI
    MCP --> EXEC
    WEB <--> API
```

---

## Core Capabilities

### 1. Bybit V5 Event-Driven WS (with Auto Warm-Up) + Single-Call REST Scanner
- **Keyless Public Market Client** (`src/bybit_scanner/market/bybit_client.py`): Initializes `pybit.unified_trading.HTTP` without API keys for `get_instruments_info`, `get_tickers`, `get_kline`, and paginated `fetch_historical_klines`, with bounded exponential-backoff retries.
- **Confirmed-Candle WebSocket Triggering & Auto Warm-Up** (`src/bybit_scanner/market/stream_manager.py`, `scanner_service.py`):
  - `warmup_kline_buffers()` pre-seeds up to `250` closed REST bars into rolling `deque(maxlen=350)` buffers on startup/subscription (dropping the trailing unconfirmed bar and tracking `scanner_ws_warmup_bars_total`).
  - Enqueues events into `confirmed_kline_queue` **only when `confirm=true`**, triggering immediate `run_ws_kline_consumer` scans with automatic REST `ThreadPoolExecutor` fallback when disconnected.

### 2. Algorithm v3 Strategy, Causal MTF / 4H Regime & Walk-Forward Optimizer
- **Strategy `v1` / `v2` / `v3`** (`src/bybit_scanner/strategy/zigzag_fib.py`, `regime.py`):
  - **`v1` (Legacy)**: Symmetric pivots (`detect_zigzag_v1`), ordered Fibonacci chain (`0.382 -> 0.5 -> 0.618 -> 0.786 -> 1.0`), and `1.272` stop-loss.
  - **`v2`**: Strictly alternating confirmed pivots (`detect_alternating_zigzag`), setup freshness (`max_setup_age_bars=40`), post-`B` pullback into `0.382-0.786`, momentum + `EMA50` alignment, `ATR14`-padded `1.272` stop-loss, and `risk_reward >= 1.5`.
  - **`v3` (Default)**: Layers causal **4H macro trend + Wilder `ADX(14)` gate** (`regime.py`), local `ATR%` volatility quality bounds (`0.0015-0.08`), **descending buy-delay / ascending sell-delay** confirmation trigger (`delayed_entry=True`, `trailing_entry_offset_pct=0.003`), and **`+1.5R` breakeven + `3.2 * ATR14` Chandelier trailing stop**.
- **Causal Backtester & Walk-Forward Suite** (`src/bybit_scanner/strategy/backtester.py`, `walk_forward.py`):
  - Sliding-window `O(N * W)` backtester enforcing `t >= b_idx + zigzag_period` and conservative **stop-loss-before-take-profit** intrabar ordering.
  - `run_walk_forward_suite` evaluates a 2D `zigzag_period x fee_bps` sensitivity matrix with neighbor-smoothed plateau scoring plus chronological non-overlapping IS -> OOS rolling folds; `run_v3_finetune_grid` sweeps `chandelier_atr_mult`, `breakeven_r`, `trailing_entry_offset_pct`, and `adx_min`.

### 3. CCXT Multi-Exchange Execution Router & RiskGuard
- **8 Featured Profiles + 100+ CCXT Exchanges** (`src/bybit_scanner/execution/profiles.py`, `ccxt_router.py`): Native profiles for `bybit`, `binance` (`binanceusdm` swap / `binance` spot), `okx`, `bitget`, `gate`, `kucoin` (`kucoinfutures` swap / `kucoin` spot), `mexc`, and `hyperliquid` (USDC), plus dynamic resolution for any exchange in `ccxt.exchanges`.
- **Paper-First Ledger & Idempotency** (`src/bybit_scanner/execution/paper_ledger.py`): Routes orders to SQLite `execution_orders` and `execution_positions` by default (`EXECUTION_MODE=paper`), deduplicating retries by `client_order_id`.
- **Triple-Gated Live Execution & RiskGuard** (`src/bybit_scanner/execution/risk_guard.py`): Live routing requires `EXECUTION_MODE=live`, `LIVE_TRADING_CONFIRMED=true`, and exchange API credentials, while enforcing `max_open_positions`, `max_notional_usd`, `max_risk_per_trade_pct`, `max_daily_loss_usd` circuit breakers, spot `SHORT` blocks, swap `reduceOnly=True` SL/TP brackets, and spot free-balance clamping.

### 4. FastAPI `/api/v1` + SSE, 17-Tool MCP Server, Gemini 3.8 Flash & Next.js 16 UI
- **FastAPI Control Plane** (`src/bybit_scanner/interfaces/api/app.py`, `routes.py`): Exposes `/health/live`, `/health/ready`, `/metrics` (13 `scanner_*` Prometheus metrics), `/mcp` (Streamable HTTP), and **23 `/api/v1/*` routes** including `GET /api/v1/events/stream` (SSE) and 7 `/api/v1/execution/*` endpoints protected by constant-time `API_SECRET_KEY` validation.
- **17-Tool MCP Server** (`src/bybit_scanner/interfaces/mcp/server.py`): Independent of `interfaces.api` (zero circular imports), exposing 17 tools including `list_supported_exchanges`, `execute_signal_order`, `get_execution_ledger`, and `flatten_execution_positions`.
- **Gemini 3.8 Flash Evaluator** (`src/bybit_scanner/integrations/gemini_evaluator.py`): Calls `google-genai` `client.interactions.create` with `gemini-3.8-flash` and structured JSON output, degrading cleanly to deterministic quantitative R:R scoring when `GEMINI_API_KEY` is unset.
- **Next.js 16 `shadcn/ui` Zinc Control Plane** (`web/`): 5 interactive views (`Scanner`, `Inspector`, `Backtest`, `Telemetry`, `Execution`) consuming live `/api/v1/*` + `EventSource` SSE updates with seamless offline snapshot fallback.

---

## Quickstart

### Keyless Public V5 Setup (Python `.venv`)
```bash
git clone https://github.com/beydah/ByBit-Scanner-Bot.git
cd ByBit-Scanner-Bot
python -m venv .venv
# Windows PowerShell: .\.venv\Scripts\Activate.ps1
# Linux/macOS: source .venv/bin/activate
pip install -e ".[dev]"
cp .env.example .env
```

Run an immediate synthetic `v3` walk-forward optimization from the unified CLI:
```bash
PYTHONPATH=src python -m bybit_scanner --mode walk-forward --symbol BTCUSDT --use-synthetic --json
```

### Start FastAPI Control Plane (`:8000`)
```bash
PYTHONPATH=src python -m bybit_scanner --mode api --host 0.0.0.0 --port 8000
```

### Start 17-Tool MCP Server (`stdio`)
```bash
PYTHONPATH=src python -m bybit_scanner --mode mcp
```

### Start Next.js 16 Control Plane (`:3219`)
```bash
npm --prefix web install
npm --prefix web run dev
```

### Docker & Dokploy (with Optional Observability Stack)
```bash
# Core API container (:8000)
docker compose up -d --build

# Full stack with Prometheus (:9090) and Grafana (:3001)
docker compose --profile observability up -d --build
```

---

## Documentation

| Document | Scope |
| :------- | :---- |
| [ARCHITECTURE.md](ARCHITECTURE.md) | `src/bybit_scanner/` layout, `v1`/`v2`/`v3` + 4H ADX regime state machine, causal backtester & WFO, CCXT multi-exchange execution router, SQLite WAL, WS warm-up & SSE, FastAPI/MCP/Gemini, and Next.js proxy flow. |
| [DEPLOYMENT.md](DEPLOYMENT.md) | `.venv` `python -m bybit_scanner` modes, `.env` execution & risk reference, `Dockerfile` & `docker-compose.yml`, Dokploy, 13-metric Prometheus/Grafana stack, and CI/CD. |
| [CONTRIBUTING.md](CONTRIBUTING.md) | Local dev setup, `ruff`, `bandit`, `pip-audit`, zero-warning `pytest`, `npm --prefix web run build`, and PR conventions. |
| [SECURITY.md](SECURITY.md) | `.env` multi-exchange secret boundary, triple live-trading safety gate, `RiskGuard` circuit breakers, `ALLOWED_KV_TABLES`, constant-time `API_SECRET_KEY` guard, `422` validators, and disclosure policy. |
| [LICENSE](../LICENSE) | MIT License terms. |
