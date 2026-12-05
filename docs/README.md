# Bybit Scanner Bot

<div align="left">
  <img src="https://img.shields.io/badge/Python-3.11%2B-3b82f6?style=flat-square" alt="Python 3.11+">
  <img src="https://img.shields.io/badge/FastAPI-Control%20Plane-10b981?style=flat-square" alt="FastAPI">
  <img src="https://img.shields.io/badge/Next.js%2016-Zinc%20UI-18181b?style=flat-square" alt="Next.js 16">
  <img src="https://img.shields.io/badge/MCP-12%20Tools-8b5cf6?style=flat-square" alt="MCP Server">
  <img src="https://img.shields.io/badge/Gemini-3.8%20Flash-f59e0b?style=flat-square" alt="Gemini 3.8 Flash">
  <img src="https://img.shields.io/badge/SQLite-WAL%20Mode-64748b?style=flat-square" alt="SQLite WAL">
  <img src="https://img.shields.io/badge/License-MIT-22c55e?style=flat-square" alt="MIT License">
</div>

Keyless-capable **Bybit V5 Linear Perpetual Futures** ZigZag-Fibonacci scanner, causal non-repainting backtester, **FastAPI** `/api/v1` control plane, **12-tool MCP** server, **Gemini 3.8 Flash** confluence evaluator, and **Next.js 16** (`shadcn/ui` Zinc) operations console.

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
      <br><strong>ZigZag &amp; Fibonacci Inspector</strong> — Confirmed <code>HH-LH-HH</code> / <code>LL-LH-LL</code> pivot inspector with <code>1.272</code> invalidation geometry.
    </td>
  </tr>
  <tr>
    <td width="50%">
      <img src="../assets/showcase/03-non-repainting-backtest.png" alt="Non-Repainting Backtester" width="100%">
      <br><strong>Non-Repainting Backtest</strong> — Causal prefix evaluation (<code>t &ge; b_idx + zigzag_period</code>) with SL-before-TP intrabar ordering.
    </td>
    <td width="50%">
      <img src="../assets/showcase/04-streams-telemetry-settings.png" alt="Streams Telemetry and Settings" width="100%">
      <br><strong>Streams, Telemetry &amp; Settings</strong> — Bybit V5 WebSocket heartbeat status, 9 Prometheus metrics, OTel spans, and runtime tuning.
    </td>
  </tr>
</table>

---

## System Architecture

```mermaid
flowchart LR
    BYBIT_REST["Bybit V5 Public REST\n(get_instruments_info, get_tickers, get_kline)"]
    BYBIT_WS["Bybit V5 Public Linear WS\nwss://stream.bybit.com/v5/public/linear"]

    subgraph CORE["Backend Engine (Python 3.11+)"]
        SCAN["ScannerEngine\nThreadPoolExecutor + Cooldown"]
        STRAT["Signal Logic\nZigZag HH-LH-HH / LL-LH-LL + Fib 1.272"]
        BT["Causal Backtester\nt >= b_idx + zigzag_period"]
        WS["BybitPublicStreamManager\n20s JSON Ping Heartbeat"]
        DB[("SQLite WAL\nBEGIN IMMEDIATE + ALLOWED_KV_TABLES")]
        AI["Gemini 3.8 Flash\nInteractions API + Quantitative Fallback"]
        OBS["Telemetry\nPrometheus Registry + OTel Spans"]
    end

    API["FastAPI Control Plane\n/api/v1/*, /health/*, /metrics, /mcp"]
    MCP["MCP Server (12 Tools)\nstdio & Streamable HTTP"]
    WEB["Next.js 16 Zinc UI\n/api/v1/[...slug] Proxy + Snapshot Fallback"]
    TG["Telegram Bot\nLazy Notification & Commands"]

    BYBIT_REST --> SCAN
    BYBIT_WS <--> WS
    SCAN --> STRAT --> DB
    BT --> STRAT
    SCAN --> TG
    API --> SCAN
    API --> BT
    API --> AI
    API --> WS
    API --> OBS
    API <--> DB
    MCP --> API
    WEB <--> API
```

---

## Core Capabilities

### 1. Bybit V5 Single-Call Scanner & ZigZag + Fibonacci `1.272` Math
- **Keyless Public Scanning**: `backend/market/bybit_service.py` initializes `pybit.unified_trading.HTTP` without API keys for public market data (`get_instruments_info`, `get_tickers`, `get_kline`) and retries transient `429` / network errors with bounded exponential backoff.
- **Single-Call OHLCV Fetch**: `F_Get_Klines(symbol, period, limit=300)` retrieves chronological klines (`Oldest -> Newest`) in **one** HTTP call per `(symbol, period)` instead of separate close/high/low requests.
- **ZigZag & Fibonacci `1.272` Geometry** (`backend/trade/signal_logic.py`):
  - **Long (`HH-LH-HH`)**: Confirms pivots using symmetric lookback/lookahead (`p_period`) and validates the ordered Fibonacci retracement chain (`0.382 -> 0.5 -> 0.618 -> 0.786 -> 1.0`) between `a_idx` and `b_idx`, with `B = 0.0`, `X = 1.0`, and `stop_loss = fib["1.272"] = x_price - 0.272 * (b_price - x_price)` ensuring `take_profit > entry > stop_loss`.
  - **Short (`LL-LH-LL`)**: Mirrors the chain with `B = 0.0` (bottom), `X = 1.0` (top), and `stop_loss = fib["1.272"] = x_price + 0.272 * (x_price - b_price)` ensuring `stop_loss > entry > take_profit`.
  - Evaluates swings from **newest to oldest** and deduplicates signals per `(symbol, period, direction)` over `SIGNAL_COOLDOWN_SECONDS`.

### 2. Causal Non-Repainting Backtester
- `backend/trade/backtester.py` (`run_zigzag_fib_backtest`) enforces **zero lookahead bias** by slicing `closes[:t+1]`, `highs[:t+1]`, and `lows[:t+1]` at every bar `t` and confirming pivot `b_idx` only when `t >= b_idx + zigzag_period`.
- Evaluates intrabar exits conservatively (**stop-loss before take-profit**) and deducts configurable `fee_bps` (default `5.5`) and `slippage_bps` (default `2.0`) on both entry and exit.

### 3. FastAPI `/api/v1`, 12-Tool MCP Server & Gemini 3.8 Flash
- **FastAPI Control Plane** (`backend/api/app.py`, `backend/api/routes.py`): Exposes `/health/live`, `/health/ready`, `/metrics`, `/mcp` (Streamable HTTP), and 14 `/api/v1/*` routes protected by constant-time `API_SECRET_KEY` verification when configured.
- **12-Tool MCP Server** (`backend/mcp/server.py`): Exposes scanner lifecycle, single-symbol scan, signal history, top-volume discovery, settings, backtesting, WebSocket stream control, telemetry, and Gemini 3.8 Flash evaluation over both `stdio` (`cli.py --mode mcp`) and mounted HTTP (`/mcp`).
- **Gemini 3.8 Flash Confluence Evaluator** (`backend/ai/gemini_service.py`): Calls `google-genai` `client.interactions.create` with `gemini-3.8-flash` and structured JSON schema output (`CONFIRMED` / `WATCH` / `REJECTED`), falling back seamlessly to deterministic R:R & geometry scoring when `GEMINI_API_KEY` is unset.

### 4. Next.js 16 `shadcn/ui` Zinc Control Plane
- Located in `web/`, built with Next.js 16, React 19, Tailwind CSS v4, Recharts, and `@number-flow/react` in a Zinc dark/light workspace.
- Every `/api/v1/*` request passes through `web/src/app/api/v1/[...slug]/route.ts`, which proxies live FastAPI responses (`X-Bybit-Control-Source: live`) and degrades cleanly to deterministic snapshot data (`X-Bybit-Control-Source: snapshot`) when the backend is offline.

---

## Quickstart

### Keyless Public V5 Scan (Python `.venv`)
```bash
git clone https://github.com/beydah/ByBit-Scanner-Bot.git
cd ByBit-Scanner-Bot
python -m venv .venv
# Windows PowerShell: .\.venv\Scripts\Activate.ps1
# Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

Run an immediate keyless single-symbol scan against Bybit V5 public linear futures:
```bash
python -c "from backend.market.scanner_engine import scan_single_symbol; print(scan_single_symbol('BTCUSDT', '15', notify=False, save_to_db=False))"
```

### Start FastAPI Control Plane (`:8000`)
```bash
python cli.py --mode api --host 0.0.0.0 --port 8000
```

### Start 12-Tool MCP Server (`stdio`)
```bash
python cli.py --mode mcp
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
| [ARCHITECTURE.md](ARCHITECTURE.md) | Component topology, ZigZag `1.272` state machine, causal backtester, SQLite WAL, WebSocket heartbeat, FastAPI/MCP/Gemini, and Next.js proxy flow. |
| [DEPLOYMENT.md](DEPLOYMENT.md) | `.venv` CLI modes, `.env` reference, root `Dockerfile` & `docker-compose.yml`, Dokploy, Prometheus/Grafana (`--profile observability`), and CI/CD. |
| [CONTRIBUTING.md](CONTRIBUTING.md) | Local dev setup, `ruff`, `bandit`, `pip-audit`, zero-warning `pytest`, `npm --prefix web run build`, and PR conventions. |
| [SECURITY.md](SECURITY.md) | `.env` secret boundary, `ALLOWED_KV_TABLES`, constant-time `API_SECRET_KEY` guard, `422` regex validators, non-root `appuser`, and disclosure policy. |
| [LICENSE](../LICENSE) | MIT License terms. |
