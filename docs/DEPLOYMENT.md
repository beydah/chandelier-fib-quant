# Deployment & Operations Guide

This guide covers local `.venv` execution across all four CLI modes, environment configuration, Docker & Dokploy container deployment, the Prometheus + Grafana observability profile, and GitHub Actions CI/CD.

---

## Local `.venv` Setup & CLI Modes

### 1. Create Virtual Environment & Install Dependencies
```bash
python -m venv .venv
```

Activate the environment:
- **Windows PowerShell**: `.\.venv\Scripts\Activate.ps1`
- **Linux / macOS**: `source .venv/bin/activate`

Install packages:
```bash
pip install -r requirements.txt
cp .env.example .env
```

### 2. Run via `cli.py --mode <mode>`

| Command | Mode | Description |
| :------ | :--- | :---------- |
| `python cli.py --mode api --host 0.0.0.0 --port 8000` | **API (Default)** | Starts FastAPI `/api/v1/*`, `/health/*`, `/metrics`, and `/mcp` via Uvicorn. |
| `python cli.py --mode mcp` | **MCP (`stdio`)** | Starts the 12-tool `BybitScannerBot` MCP server over standard I/O for IDE/agent clients. |
| `python cli.py --mode headless` | **Headless** | Runs `headless_main.py` (background scanner loop + lazy Telegram bot polling). |
| `python cli.py --mode gui` | **Desktop GUI** | Launches the PyQt6 desktop interface (requires optional `PyQt6>=6.5.0`). |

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
| `SCANNER_MAX_WORKERS` | `5` | `ThreadPoolExecutor` worker count for multi-symbol cycles. |
| `SIGNAL_COOLDOWN_SECONDS` | `300` | Per-`(symbol, period, direction)` deduplication window in seconds. |

For the Next.js frontend (`web/`), configure `FASTAPI_BASE_URL` (server-side proxy target, e.g., `http://bot:8000` in Docker or `http://127.0.0.1:8000` locally) and optional `NEXT_PUBLIC_API_KEY` if `API_SECRET_KEY` is enabled.

---

## Docker & Dokploy Deployment

### Root `Dockerfile`
The root `Dockerfile` builds on `python:3.12-slim`, creates a non-root system user `appuser`, installs `requirements.txt`, mounts `/app/data`, configures `HEALTHCHECK` against `http://127.0.0.1:8000/health/live`, and runs:
```dockerfile
CMD ["python", "cli.py", "--mode", "api"]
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

- **Prometheus (`http://localhost:9090`)**: Scrapes `bot:8000/metrics` every `15s` using `deploy/prometheus/prometheus.yml`. Note: if `API_SECRET_KEY` is set on the bot, update `deploy/prometheus/prometheus.yml` with `authorization` / `X-API-Key` credentials or disable scraping behind an internal network rule.
- **Grafana (`http://localhost:3001`)**: Pre-provisioned via `deploy/grafana/provisioning/` with `deploy/grafana/bybit-scanner-dashboard.json` (`uid: bybit-scanner-v5`) visualizing all 9 `scanner_*` metrics (`admin` / `admin` by default, overridable with `GRAFANA_ADMIN_USER` and `GRAFANA_ADMIN_PASSWORD`).

---

## GitHub Actions CI/CD (Free Minute-Saving Pipeline)

`.github/workflows/ci.yml` is tuned to minimize GitHub Actions Free minute consumption:

- **`concurrency` Cancellation**: Groups runs by `${{ github.workflow }}-${{ github.head_ref || github.ref }}` with `cancel-in-progress: true`, cancelling superseded branch/PR runs immediately.
- **`paths-ignore` Filtering**: Skips CI completely on documentation-only or asset-only updates (`docs/**`, `assets/**`, `LICENSE`, `.gitignore`).
- **Job Gates**:
  - `test`: Runs `ruff check .`, `bandit -r backend -ll -q`, `pip-audit -r requirements.txt`, `pytest -v tests`, and a live Uvicorn `/health/live` + `/health/ready` smoke check (`timeout-minutes: 10`).
  - `web-build`: Runs `npm ci`, `npm audit --audit-level=moderate`, and `npm run build` in `web/` (`timeout-minutes: 10`).
  - `docker-ghcr`: Runs **only** on `refs/tags/v*` releases or manual `workflow_dispatch` triggers (`if: startsWith(github.ref, 'refs/tags/v') || github.event_name == 'workflow_dispatch'`), building and pushing multi-tag images to `ghcr.io/<owner>/bybit-scanner-bot` and optionally firing `DOKPLOY_WEBHOOK_URL`.
