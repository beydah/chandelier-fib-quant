# Security Policy

## Secret Boundary & Data Hygiene

- **Environment-Only Credentials**: Exchange API credentials (`BYBIT_MAIN_API_KEY`, `BYBIT_MAIN_SECRET_KEY`, `<EXCHANGE>_API_KEY`, `<EXCHANGE>_API_SECRET`, `<EXCHANGE>_PASSWORD`, `<EXCHANGE>_WALLET_ADDRESS`, `<EXCHANGE>_PRIVATE_KEY`), `TELEGRAM_BOT_TOKEN`, `GEMINI_API_KEY`, and `API_SECRET_KEY` are loaded exclusively from environment variables or `.env` (gitignored). Credentials are never written to SQLite, JSON config files, or source files.
- **Untracked Runtime Database**: `data/bot_data.db` and SQLite WAL/SHM sidecars (`data/*.db*`) are gitignored and must never be committed to version control.
- **Keyless Public Scanning**: Public Bybit V5 linear market scanning (`get_instruments_info`, `get_tickers`, `get_kline`) and WebSocket streams operate without API keys.

---

## Execution Safety & RiskGuard Controls

- **Paper-First Default**: `EXECUTION_MODE` defaults to `paper`, persisting simulated fills in SQLite `execution_orders` / `execution_positions` with zero live exchange calls.
- **Triple Live-Trading Gate**: `RiskGuard.validate_live_gate()` blocks any live CCXT order unless **all three** conditions hold simultaneously:
  1. `EXECUTION_MODE=live`
  2. `LIVE_TRADING_CONFIRMED=true`
  3. Valid API credentials (or Hyperliquid wallet/private key) exist in environment variables for the target venue.
- **Pre-Trade Circuit Breakers**:
  - `MAX_OPEN_POSITIONS`, `MAX_NOTIONAL_USD`, and `MAX_RISK_PER_TRADE_PCT` enforce strict sizing and exposure bounds.
  - `MAX_DAILY_LOSS_USD` trips an automatic circuit breaker when daily realized PnL breaches `-abs(MAX_DAILY_LOSS_USD)`.
  - `SHORT` entries are blocked on `spot` markets (`market_type='spot'`).
  - Protective `swap` SL/TP brackets enforce `reduceOnly=True`; `spot` brackets never pass `reduceOnly` and clamp size to free base balance.

---

## Database & SQL Injection Prevention

- **Allowlisted Key-Value Tables**: `src/bybit_scanner/core/database.py` restricts `kv_get`, `kv_set`, and `kv_get_all` via `ALLOWED_KV_TABLES = frozenset({"settings", "messages"})`. Any table name outside this allowlist raises `ValueError` before reaching SQLite.
- **Static Query Mapping & Parameterized SQL**: All queries use pre-defined statement templates (`_KV_SELECT_ONE`, `_KV_UPSERT`, `_KV_SELECT_ALL`, parameterized execution ledger queries) and `?` placeholders.

---

## Control-Plane Authentication

- **Constant-Time Guard**: `src/bybit_scanner/core/auth.py` and `src/bybit_scanner/interfaces/api/routes.py` (`is_valid_api_token` / `verify_api_key` / `verify_sse_api_key`) validate `X-API-Key`, `Authorization: Bearer <token>`, or SSE `?api_key=` query fallback against `API_SECRET_KEY` using `secrets.compare_digest` to prevent timing side-channel attacks.
- **Protected Surfaces**: When `API_SECRET_KEY` is configured, authentication is enforced across:
  - All 23 `/api/v1/*` routes (`verify_api_key` / `verify_sse_api_key`)
  - Prometheus metrics (`GET /metrics`)
  - The mounted Streamable HTTP MCP server (`/mcp` via `MCPAuthMiddleware` ASGI wrapper in `src/bybit_scanner/interfaces/api/app.py`)
- **Health Endpoints**: `/health/live` and `/health/ready` remain unauthenticated for container orchestrator liveness/readiness probes and expose no secrets.
- **Explicit CORS Policy**: `CORS_ORIGINS` defaults to `http://localhost:3000,http://127.0.0.1:3000` with explicit allowed methods and headers (`Authorization`, `Content-Type`, `Accept`, `X-API-Key`).

---

## Input Validation (`422` Regex Guards)

`src/bybit_scanner/core/validators.py`, `execution/profiles.py`, `interfaces/api/routes.py`, and `interfaces/mcp/server.py` enforce strict input validation before any downstream market, execution, or database call:
- **Bybit Scanner Symbols**: `^[A-Z0-9]{2,20}$` (rejects path traversal, whitespace, or SQL metacharacters with HTTP `422` in FastAPI or `ValueError` in MCP).
- **CCXT Execution Symbols**: Normalized compact `^[A-Z0-9]{2,20}$` or strict unified `BASE/QUOTE[:SETTLE]` format; exchange IDs validated against `ccxt.exchanges`.
- **Intervals**: Exact match against `^(1|3|5|15|30|60|120|240|360|720|D|W|M|1m|3m|5m|15m|30m|1h|2h|4h|6h|12h|1d|1w)$`.
- **Parity**: `^[A-Z0-9]{2,10}$` on `PUT /api/v1/settings` and `GET /api/v1/symbols/top`.

---

## Container Hardening

- The root `Dockerfile` runs under a dedicated unprivileged system user (`USER appuser`, home `/home/appuser`) with ownership scoped to `/app`.
- Only minimal runtime OS packages (`curl` for `HEALTHCHECK`) are installed in `python:3.12-slim`.

---

## Supported Versions & Vulnerability Reporting

| Branch / Release | Security Updates |
| :--------------- | :--------------- |
| `main` (`0.4.x`) | Supported |
| `< 0.4.0` | Unsupported |

To report a security vulnerability privately, please **do not open a public GitHub issue** with exploit details. Instead, use GitHub **Private Vulnerability Reporting** on `https://github.com/beydah/ByBit-Scanner-Bot/security/advisories/new` (or contact the repository maintainer via GitHub profile `@beydah`). Please include:
- Affected component, endpoint, or file path
- Minimal reproduction steps or proof-of-concept
- Potential impact and suggested mitigation if known

We aim to acknowledge reports within **72 hours** and provide a remediation timeline after triage.
