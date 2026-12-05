"""Security audit tests: API_SECRET_KEY enforcement, 422 input validation, CORS, and Git hygiene."""

from pathlib import Path
import re
import subprocess

from fastapi.testclient import TestClient
import pytest

from backend.api.app import create_app

REPO_ROOT = Path(__file__).resolve().parent.parent


def test_api_secret_key_enforced_across_v1_metrics_and_mcp(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("API_SECRET_KEY", "super-secret-control-token")
    app = create_app()

    mcp_init_payload = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {
            "protocolVersion": "2025-03-26",
            "capabilities": {},
            "clientInfo": {"name": "pytest", "version": "1.0.0"},
        },
    }

    with TestClient(app) as client:
        # Public probes stay accessible for orchestrators
        assert client.get("/health/live").status_code == 200
        assert client.get("/health/ready").status_code == 200

        # Missing or wrong token -> 401 across /api/v1/*, /metrics, and /mcp
        for path in ("/api/v1/status", "/metrics"):
            assert client.get(path).status_code == 401
            assert client.get(path, headers={"X-API-Key": "wrong"}).status_code == 401
            assert client.get(path, headers={"Authorization": "Bearer wrong"}).status_code == 401

            ok_x = client.get(path, headers={"X-API-Key": "super-secret-control-token"})
            assert ok_x.status_code == 200
            ok_b = client.get(path, headers={"Authorization": "Bearer super-secret-control-token"})
            assert ok_b.status_code == 200

        assert client.post("/mcp", json=mcp_init_payload).status_code == 401
        assert client.post("/mcp", json=mcp_init_payload, headers={"X-API-Key": "wrong"}).status_code == 401

        mcp_headers = {
            "X-API-Key": "super-secret-control-token",
            "Accept": "application/json, text/event-stream",
        }
        mcp_ok = client.post("/mcp", json=mcp_init_payload, headers=mcp_headers)
        assert mcp_ok.status_code == 200

        mcp_bearer = client.post(
            "/mcp",
            json=mcp_init_payload,
            headers={
                "Authorization": "Bearer super-secret-control-token",
                "Accept": "application/json, text/event-stream",
            },
        )
        assert mcp_bearer.status_code == 200


@pytest.mark.parametrize(
    "bad_symbol",
    [
        "../etc/passwd",
        "BTC;DROP",
        "BTC USDT",
        "A",
        "SYMBOL_TOO_LONG_1234567890",
    ],
)
def test_422_on_invalid_or_injection_symbols(bad_symbol: str) -> None:
    app = create_app()
    with TestClient(app) as client:
        res_scan = client.get(f"/api/v1/scanner/scan/{bad_symbol}")
        assert res_scan.status_code in (404, 422)

        res_signals = client.get("/api/v1/signals", params={"symbol": bad_symbol})
        assert res_signals.status_code == 422

        res_ai = client.post(
            "/api/v1/ai/evaluate",
            json={"symbol": bad_symbol, "direction": "LONG", "price": 100.0, "stop_loss": 95.0, "take_profit": 115.0},
        )
        assert res_ai.status_code == 422

        res_bt = client.post(
            "/api/v1/backtest",
            json={"symbol": bad_symbol, "period": "15m", "candle_count": 60},
        )
        assert res_bt.status_code == 422


@pytest.mark.parametrize("bad_interval", ["15;DROP", "999m", "../15", "0m", "24h"])
def test_422_on_invalid_intervals(bad_interval: str) -> None:
    app = create_app()
    with TestClient(app) as client:
        res_scan = client.get("/api/v1/scanner/scan/BTCUSDT", params={"period": bad_interval})
        assert res_scan.status_code == 422

        res_settings = client.put("/api/v1/settings", json={"period_1": bad_interval})
        assert res_settings.status_code == 422

        res_bt = client.post(
            "/api/v1/backtest",
            json={"symbol": "BTCUSDT", "period": bad_interval, "candle_count": 60},
        )
        assert res_bt.status_code == 422


def test_explicit_cors_policy() -> None:
    app = create_app()
    with TestClient(app) as client:
        allowed = client.options(
            "/api/v1/status",
            headers={
                "Origin": "http://localhost:3000",
                "Access-Control-Request-Method": "GET",
                "Access-Control-Request-Headers": "X-API-Key",
            },
        )
        assert allowed.status_code == 200
        assert allowed.headers.get("access-control-allow-origin") == "http://localhost:3000"

        blocked = client.options(
            "/api/v1/status",
            headers={
                "Origin": "https://untrusted.example.com",
                "Access-Control-Request-Method": "GET",
            },
        )
        assert "access-control-allow-origin" not in blocked.headers


def test_tracked_files_secret_and_db_hygiene() -> None:
    result = subprocess.run(
        ["git", "ls-files"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=True,
    )
    tracked = {line.strip() for line in result.stdout.splitlines() if line.strip()}

    assert "data/bot_data.db" not in tracked
    assert ".env" not in tracked
    assert all(not path.endswith(".db") for path in tracked)

    secret_patterns = [
        re.compile(r"AIza[0-9A-Za-z\-_]{30,}"),
        re.compile(r"sk-[0-9A-Za-z]{24,}"),
    ]
    for rel_path in tracked:
        file_path = REPO_ROOT / rel_path
        if not file_path.is_file() or file_path.suffix.lower() in {".png", ".gif", ".ico", ".woff2"}:
            continue
        content = file_path.read_text(encoding="utf-8", errors="ignore")
        for pattern in secret_patterns:
            assert not pattern.search(content), f"Potential secret pattern matched in tracked file {rel_path}"
