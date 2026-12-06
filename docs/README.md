# Bybit Scanner Bot

<div align="left">
  <img src="https://img.shields.io/badge/Python-3.11%2B-3b82f6?style=flat-square" alt="Python 3.11+">
  <img src="https://img.shields.io/badge/FastAPI-Control%20Plane-10b981?style=flat-square" alt="FastAPI">
  <img src="https://img.shields.io/badge/Next.js%2016-Zinc%20UI-18181b?style=flat-square" alt="Next.js 16">
  <img src="https://img.shields.io/badge/MCP-13%20Tools-8b5cf6?style=flat-square" alt="MCP Server">
  <img src="https://img.shields.io/badge/Gemini-3.8%20Flash-f59e0b?style=flat-square" alt="Gemini 3.8 Flash">
  <img src="https://img.shields.io/badge/SQLite-WAL%20Mode-64748b?style=flat-square" alt="SQLite WAL">
  <img src="https://img.shields.io/badge/License-MIT-22c55e?style=flat-square" alt="MIT License">
</div>

Keyless-capable **Bybit V5 Linear Perpetual Futures** ZigZag-Fibonacci `v1`/`v2` + MTF scanner, causal non-repainting backtester and walk-forward optimizer, **FastAPI** `/api/v1` control plane, **13-tool MCP** server, **Gemini 3.8 Flash** confluence evaluator, and **Next.js 16** (`shadcn/ui` Zinc) operations console.

---

## Live Control Plane Showcase

![Bybit Scanner Bot Control Plane Walkthrough](../assets/showcase/scanner-showcase.gif)

<table>
  <tr>
    <td width="50%">
      <img src="../assets/showcase/01-live-scanner-signals.png" alt="Live Scanner Signals" width="100%">
      <br><strong>Live Scanner &amp; Signals</strong> — Real-time multi-symbol USDT perpetual scan stream and directional signal feed.
    </td>
    <td width="50%">
      <img src="../assets/showcase/02-zigzag-fibonacci-inspector.png" alt="ZigZag Fibonacci Inspector" width="100%">
      <br><strong>ZigZag &amp; Fibonacci Inspector</strong> — Confirmed <code>HH-HL-HH</code> / <code>LL-LH-LL</code> pivot inspector with <code>1.272</code> invalidation geometry.
    </td>
  </tr>
  <tr>
    <td width="50%">
      <img src="../assets/showcase/03-non-repainting-backtest.png" alt="Non-Repainting Backtester" width="100%">
      <br><strong>Non-Repainting Backtest &amp; WFO</strong> — Causal prefix evaluation (<code>t &ge; b_idx + zigzag_period</code>), SL-before-TP ordering, and walk-forward validation.
    </td>
    <td width="50%">
      <img src="../assets/showcase/04-streams-telemetry-settings.png" alt="Streams Telemetry and Settings" width="100%">
      <br><strong>Streams, Telemetry &amp; Settings</strong> — Bybit V5 WebSocket heartbeat status, 10 Prometheus metrics, OTel spans, and runtime tuning.
    </td>
  </tr>
</table>

---

## System Architecture

```mermaid
flowchart LR
    BYBIT_REST["Bybit V5 Public REST\n(get_instruments_info, get_tickers, get_kline)"]
    BYBIT_WS["Bybit V5 Public Linear WS\nwss://stream.bybit.com/v5/public/linear"]

    subgraph CORE["src/bybit_scanner/ (Python 3.11+)"]
        WS["BybitPublicStreamManager\nRolling Buffers + confirm=true Queue"]
        SCAN["ScannerService\nWS-Triggered + ThreadPoolExecutor REST Fallback"]
        STRAT["Strategy Engine (v1 / v2 + MTF)\nAlternating ZigZag + EMA50 + ATR14 + Fib 1.272"]
        BT["Causal Backtester & Walk-Forward\nt >= b_idx + zigzag_period + 2D Sensitivity"]
        DB[("SQLite WAL\nBEGIN IMMEDIATE + ALLOWED_KV_TABLES")]
        AI["Gemini 3.8 Flash\nInteractions API + Quantitative Fallback"]
        OBS["Telemetry\n10 Prometheus Metrics + OTel Spans"]
    end

    API["FastAPI Control Plane\n15 /api/v1/*, /health/*, /metrics, /mcp"]
    MCP["MCP Server (13 Tools)\nstdio & Streamable HTTP"]
    WEB["Next.js 16 Zinc UI\n/api/v1/[...slug] Proxy + Snapshot Fallback"]
    TG["Telegram Notifier\nLazy Polling & Commands"]

    BYBIT_REST --> SCAN
    BYBIT_WS <--> WS
    WS -->|confirm=true| SCAN
    SCAN --> STRAT --> DB
    BT --> STRAT
    SCAN --> TG
    API --> SCAN
    API --> BT
    API --> AI
    API --> WS
    API --> OBS
    API <--> DB
    MCP --> SCAN
    MCP --> BT
    MCP --> AI
    WEB <--> API
```

---

## Core Capabilities

### 1. Bybit V5 Event-Driven WS + Single-Call REST Scanner
- **Keyless Public Market Client** (`src/bybit_scanner/market/bybit_client.py`): Initializes `pybit.unified_trading.HTTP` without API keys for `get_instruments_info`, `get_tickers`, `get_kline`, and paginated `fetch_historical_klines`, with bounded exponential-backoff retries.
- **Confirmed-Candle WebSocket Triggering** (`src/bybit_scanner/market/stream_manager.py`, `scanner_service.py`): Subscribes to `kline.<interval>.<symbol>` topics, maintains rolling 350-bar closed buffers, and enqueues events into `confirmed_kline_queue` **only when `confirm=true`**, triggering immediate `run_ws_kline_consumer` scans with automatic REST `ThreadPoolExecutor` fallback when disconnected.

### 2. ZigZag-Fibonacci `v2` + MTF Strategy & Walk-Forward Optimizer
- **Strategy `v1` & `v2`** (`src/bybit_scanner/strategy/zigzag_fib.py`):
  - **`v1` (Legacy)**: Symmetric lookback/lookahead pivots (`detect_zigzag_v1`), ordered Fibonacci chain (`0.382 -> 0.5 -> 0.618 -> 0.786 -> 1.0`), and `1.272` stop-loss.
  - **`v2` (Default)**: Strictly alternating confirmed pivots (`detect_alternating_zigzag`), setup freshness (`max_setup_age_bars=40`), post-`B` pullback into `0.382-0.786`, directional momentum + `EMA50` trend alignment, `ATR14`-padded `1.272` stop-loss, and `risk_reward >= 1.5`.
- **Causal MTF Confluence** (`src/bybit_scanner/strategy/mtf_confluence.py`): Aligns HTF bias (`BULLISH`, `BEARISH`, `NEUTRAL`) via a strictly causal `O(N + M)` two-pointer pass (`htf_open_ts + htf_interval_ms <= ltf_open_ts + ltf_interval_ms`), eliminating future HTF leakage.
- **Causal Backtester & Walk-Forward Suite** (`src/bybit_scanner/strategy/backtester.py`, `walk_forward.py`):
  - Sliding-window `O(N * W)` backtester enforcing `t >= b_idx + zigzag_period`, conservative **stop-loss-before-take-profit** intrabar ordering, configurable `fee_bps` / `slippage_bps`, and optional `+1.0R` breakeven lock + `2.2 * ATR14` trailing ratchet stop.
  - `run_walk_forward_suite` evaluates a 2D `zigzag_period x fee_bps` sensitivity matrix with neighbor-smoothed plateau scoring plus chronological non-overlapping IS -> OOS rolling walk-forward folds and `stability_ratio`.

### 3. FastAPI `/api/v1`, 13-Tool MCP Server & Gemini 3.8 Flash
- **FastAPI Control Plane** (`src/bybit_scanner/interfaces/api/app.py`, `routes.py`): Exposes `/health/live`, `/health/ready`, `/metrics`, `/mcp` (Streamable HTTP), and **15 `/api/v1/*` routes** (including `POST /api/v1/backtest/walk-forward`) protected by constant-time `API_SECRET_KEY` validation.
- **13-Tool MCP Server** (`src/bybit_scanner/interfaces/mcp/server.py`): Independent of `interfaces.api` (zero circular imports), exposing 13 tools including `run_walk_forward_matrix` over both `stdio` (`python -m bybit_scanner --mode mcp`) and mounted `/mcp`.
- **Gemini 3.8 Flash Confluence Evaluator** (`src/bybit_scanner/integrations/gemini_evaluator.py`): Calls `google-genai` `client.interactions.create` with `gemini-3.8-flash` and structured JSON output, degrading cleanly to deterministic quantitative R:R scoring when `GEMINI_API_KEY` is unset.

### 4. Next.js 16 `shadcn/ui` Zinc Control Plane
- Located in `web/`, built with Next.js 16, React 19, Tailwind CSS v4, Recharts, and `@number-flow/react`.
- Every `/api/v1/*` call routes through `web/src/app/api/v1/[...slug]/route.ts`, proxying live FastAPI responses (`X-Bybit-Control-Source: live`) and falling back to deterministic snapshots (`X-Bybit-Control-Source: snapshot`) when offline.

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

Run an immediate synthetic walk-forward optimization from the unified CLI:
```bash
PYTHONPATH=src python -m bybit_scanner --mode walk-forward --symbol BTCUSDT --use-synthetic --json
```

### Start FastAPI Control Plane (`:8000`)
```bash
PYTHONPATH=src python -m bybit_scanner --mode api --host 0.0.0.0 --port 8000
```

### Start 13-Tool MCP Server (`stdio`)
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
| [ARCHITECTURE.md](ARCHITECTURE.md) | `src/bybit_scanner/` layout, `v1`/`v2` + MTF state machine, causal backtester & WFO, SQLite WAL, WS `confirm=true`, FastAPI/MCP/Gemini, and Next.js proxy flow. |
| [DEPLOYMENT.md](DEPLOYMENT.md) | `.venv` `python -m bybit_scanner` modes, `.env` reference, `Dockerfile` & `docker-compose.yml`, Dokploy, Prometheus/Grafana, and CI/CD. |
| [CONTRIBUTING.md](CONTRIBUTING.md) | Local dev setup, `ruff`, `bandit`, `pip-audit`, zero-warning `pytest`, `npm --prefix web run build`, and PR conventions. |
| [SECURITY.md](SECURITY.md) | `.env` secret boundary, `ALLOWED_KV_TABLES`, constant-time `API_SECRET_KEY` guard, `422` regex validators, non-root `appuser`, and disclosure policy. |
| [LICENSE](../LICENSE) | MIT License terms. |
