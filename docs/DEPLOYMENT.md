# Deployment & Operations Guide

This guide covers local `.venv` execution across all five `python -m bybit_scanner` CLI modes, environment configuration, Docker & Dokploy container deployment, the Prometheus + Grafana observability profile, and GitHub Actions CI/CD.

---

## Local `.venv` Setup & CLI Modes

### 1. Create Virtual Environment & Install Dependencies
```bash
python -m venv .venv
```

Activate the environment:
- **Windows PowerShell**: `.\.venv\Scripts\Activate.ps1`
- **Linux / macOS**: `source .venv/bin/activate`

Install packages (editable install registers `src/` and the `bybit-scanner` console script):
```bash
pip install -e ".[dev]"
cp .env.example .env
```

### 2. Run via `python -m bybit_scanner --mode <mode>`

| Command | Mode | Description |
| :------ | :--- | :---------- |
| `python -m bybit_scanner --mode api --host 0.0.0.0 --port 8000` | **API (Default)** | Starts FastAPI `/api/v1/*`, `/health/*`, `/metrics`, and `/mcp` via Uvicorn. |
| `python -m bybit_scanner --mode mcp` | **MCP (`stdio`)** | Starts the 13-tool `bybit-scanner-bot` MCP server over standard I/O for IDE/agent clients. |
| `python -m bybit_scanner --mode worker` | **Worker** | Runs the hybrid WebSocket (`confirm=true`) + REST background scanner loop and lazy Telegram notifier. |
| `python -m bybit_scanner --mode backtest --symbol BTCUSDT --use-synthetic --json` | **Backtest** | Runs a causal non-repainting v1/v2 backtest (`--strategy-version v2`, `--period 15m`, `--htf-period 1h`). |
| `python -m bybit_scanner --mode walk-forward --symbol BTCUSDT --use-synthetic --json` | **Walk-Forward** | Runs the 2D `zigzag_period x fee_bps` sensitivity matrix + rolling chronological OOS walk-forward suite. |

> If running without `pip install -e .`, prefix commands with `PYTHONPATH=src` (PowerShell: `$env:PYTHONPATH="src"`).

### 3. Run the Next.js 16 Control Plane
```bash
npm --prefix web install
npm --prefix web run dev
# Serves at http://127.0.0.1:3219 and proxies /api/v1/* to FASTAPI_BASE_URL (default http://127.0.0.1:8000)
```

---

## Environment Reference (`.env`)

All runtime secrets and tuning knobs are loaded from `.env` or container environment variables (never committed to Git).

| Variable | Default | Purpose |
| :------- | :------ | :------ |
| `API_SECRET_KEY` | *(unset)* | Shared secret enforced via constant-time `secrets.compare_digest` on `/api/v1/*`, `/metrics`, and `/mcp`. Unset runs in open local mode. |
| `API_HOST` / `API_PORT` | `0.0.0.0` / `8000` | Uvicorn bind address and port. |
| `CORS_ORIGINS` | `http://localhost:3000,http://127.0.0.1:3000` | Comma-separated allowed CORS origins (`API_CORS_ORIGINS` alias supported). |
| `BYBIT_MAIN_API_KEY` | *(optional)* | Bybit V5 API key (optional; public linear market scanning is keyless). |
| `BYBIT_MAIN_SECRET_KEY` | *(optional)* | Bybit V5 API secret (optional for public market endpoints). |
| `BYBIT_TESTNET` | `false` | Route REST and WebSocket traffic to Bybit Testnet when `true`. |
| `BYBIT_WS_URL` | *(unset)* | Optional WebSocket endpoint override (useful for local relays or custom endpoints). |
| `BYBIT_DB_PATH` | `data/bot_data.db` | SQLite WAL database path (container default: `/app/data/bot_data.db`). |
| `GEMINI_API_KEY` | *(unset)* | Google Gemini API key for live `gemini-3.8-flash` confluence evaluation; unset activates deterministic fallback. |
| `GEMINI_MODEL` | `gemini-3.8-flash` | Target Gemini model identifier (legacy `gemini-2.5-*` and older defaults auto-upgrade to `gemini-3.8-flash`). |
| `METRICS_ENABLED` | `true` | Enables Prometheus `/metrics` endpoint (`false` returns `404`). |
| `OTEL_ENABLED` | `false` | Enables OTLP HTTP span export when `OTEL_EXPORTER_OTLP_ENDPOINT` is configured. |
| `OTEL_SERVICE_NAME` | `bybit-scanner-bot` | OpenTelemetry `service.name` resource attribute. |
| `OTEL_EXPORTER_OTLP_ENDPOINT` | *(unset)* | OTLP HTTP collector URL for trace export. |
| `TELEGRAM_BOT_TOKEN` | *(optional)* | Telegram bot token for signal alerts and `/status`, `/signals` commands. |
| `TELEGRAM_USER_ID` | *(optional)* | Admin Telegram user ID. |
| `SCANNER_MAX_WORKERS` | `5` | `ThreadPoolExecutor` worker count for multi-symbol REST fallback cycles. |
| `SIGNAL_COOLDOWN_SECONDS` | `300` | Per-`(symbol, period, direction)` deduplication window in seconds. |

For the Next.js frontend (`web/`), configure `FASTAPI_BASE_URL` (e.g., `http://bot:8000` in Docker or `http://127.0.0.1:8000` locally) and optional `NEXT_PUBLIC_API_KEY` if `API_SECRET_KEY` is enabled.

---

## Docker & Dokploy Deployment

### Root `Dockerfile`
The root `Dockerfile` builds on `python:3.12-slim` with `PYTHONPATH=/app/src`, creates a non-root system user `appuser`, installs `requirements.txt`, mounts `/app/data`, configures `HEALTHCHECK` against `http://127.0.0.1:8000/health/live`, and runs:
```dockerfile
CMD ["python", "-m", "bybit_scanner", "--mode", "api"]
```

### Root `docker-compose.yml`
Start the core bot service (`:8000` with persistent `bot_data` volume):
```bash
docker compose up -d --build
```

### Dokploy Deployment
1. Connect the repository to a **Dokploy** Application using the root `Dockerfile` (or Compose using root `docker-compose.yml`).
2. Set environment variables (`API_SECRET_KEY`, `BYBIT_TESTNET`, `GEMINI_API_KEY`, `METRICS_ENABLED=true`) in Dokploy's Environment tab.
3. Mount a persistent volume to `/app/data` so `bot_data.db` survives redeployments.
4. Configure the healthcheck path to `/health/live` (port `8000`).
5. Optionally store the Dokploy deploy webhook URL in GitHub repository secret `DOKPLOY_WEBHOOK_URL` for automated tag/manual releases.

---

## Observability Stack (`--profile observability`)

Launch the bot alongside **Prometheus (`:9090`)** and **Grafana (`:3001`)**:
```bash
docker compose --profile observability up -d --build
```

- **Prometheus (`http://localhost:9090`)**: Scrapes `bot:8000/metrics` every `15s` using `deploy/prometheus/prometheus.yml`. If `API_SECRET_KEY` is enabled, update `deploy/prometheus/prometheus.yml` with `authorization` / `X-API-Key` headers or restrict scraping to an internal network.
- **Grafana (`http://localhost:3001`)**: Pre-provisioned via `deploy/grafana/provisioning/` with `deploy/grafana/bybit-scanner-dashboard.json` (`uid: bybit-scanner-v5`) visualizing all 10 `scanner_*` metrics (`admin` / `admin` by default, overridable with `GRAFANA_ADMIN_USER` and `GRAFANA_ADMIN_PASSWORD`).

---

## GitHub Actions CI/CD (Free Minute-Saving Pipeline)

`.github/workflows/ci.yml` is tuned to minimize GitHub Actions Free minute consumption:

- **`concurrency` Cancellation**: Groups runs by `${{ github.workflow }}-${{ github.head_ref || github.ref }}` with `cancel-in-progress: true`, cancelling superseded branch/PR runs immediately.
- **`paths-ignore` Filtering**: Skips CI completely on documentation-only or asset-only updates (`docs/**`, `assets/**`, `LICENSE`, `.gitignore`).
- **Job Gates**:
  - `test`: Runs `ruff check .`, `bandit -r src scripts -ll -q`, `pip-audit -r requirements.txt`, `PYTHONPATH=src pytest -v tests`, and a live `python -m bybit_scanner --mode api` `/health/live` + `/health/ready` smoke check (`timeout-minutes: 10`).
  - `web-build`: Runs `npm ci`, `npm audit --audit-level=moderate`, and `npm run build` in `web/` (`timeout-minutes: 10`).
  - `docker-ghcr`: Runs **only** on `refs/tags/v*` releases or manual `workflow_dispatch` triggers, building and pushing multi-tag images to `ghcr.io/<owner>/bybit-scanner-bot` and optionally firing `DOKPLOY_WEBHOOK_URL`.
