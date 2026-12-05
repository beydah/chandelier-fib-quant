"""Tests for FastAPI health/metrics/v1 routes, Gemini confluence, and all 12 MCP tools."""

import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

from fastapi.testclient import TestClient
import pytest

from backend.ai import gemini_service
from backend.api import routes as api_routes
from backend.api.app import create_app
from backend.core import database as db
from backend.market import bybit_service, scanner_engine
from backend.mcp.server import mcp
from tests.test_signal_and_backtest import _build_long_hh_lh_hh_series


def test_health_and_metrics_endpoints(monkeypatch: pytest.MonkeyPatch) -> None:
    app = create_app()
    with TestClient(app) as client:
        live = client.get("/health/live")
        assert live.status_code == 200
        assert live.json() == {"status": "alive"}

        ready = client.get("/health/ready")
        assert ready.status_code == 200
        ready_body = ready.json()
        assert ready_body["status"] == "ready"
        assert ready_body["database"]["ok"] is True
        assert ready_body["mcp_mounted"] is True

        metrics_on = client.get("/metrics")
        assert metrics_on.status_code == 200
        assert "scanner_http_requests_total" in metrics_on.text

        monkeypatch.setenv("METRICS_ENABLED", "false")
        metrics_off = client.get("/metrics")
        assert metrics_off.status_code == 404


def test_all_14_api_v1_routes(monkeypatch: pytest.MonkeyPatch) -> None:
    closes, highs, lows = _build_long_hh_lh_hh_series()
    klines_payload = {
        "timestamps": [1_700_000_000_000 + i * 900_000 for i in range(len(closes))],
        "opens": list(closes),
        "highs": highs,
        "lows": lows,
        "closes": closes,
        "volumes": [1000.0] * len(closes),
    }

    monkeypatch.setattr(bybit_service, "F_Get_Klines", lambda symbol, period, limit=300: klines_payload)
    monkeypatch.setattr(bybit_service, "F_Get_Volume", lambda symbol: 25_000_000.0)
    monkeypatch.setattr(
        bybit_service,
        "F_Get_Symbol",
        lambda: [
            {"symbol": "ETHUSDT", "volume": 200_000_000.0},
            {"symbol": "BTCUSDT", "volume": 900_000_000.0},
        ],
    )
    monkeypatch.setattr(
        scanner_engine,
        "F_Start_Scanner",
        lambda: {"status": "success", "message": "Scanner started."},
    )
    monkeypatch.setattr(
        scanner_engine,
        "F_Stop_Scanner",
        lambda: {"status": "success", "message": "Scanner stopped."},
    )

    mock_manager = MagicMock()
    mock_manager.testnet = False
    mock_manager.subscribe = AsyncMock()
    mock_manager.start = AsyncMock()
    mock_manager.stop = AsyncMock()
    mock_manager.get_status.return_value = {
        "connected": False,
        "ws_url": "wss://stream.bybit.com/v5/public/linear",
        "topics": ["tickers.BTCUSDT"],
        "messages_received": 0,
        "pings_sent": 0,
        "last_message_at": None,
        "last_error": None,
    }
    monkeypatch.setattr(api_routes, "get_stream_manager", lambda: mock_manager)

    db.save_signal(
        symbol="BTCUSDT",
        period="15",
        direction="LONG",
        price=126.0,
        stop_loss=91.84,
        take_profit=177.24,
        volume=10_000_000.0,
        pattern="HH-LH-HH",
        risk_reward=1.5,
    )

    app = create_app()
    with TestClient(app) as client:
        # 1. GET /api/v1/status
        r_status = client.get("/api/v1/status")
        assert r_status.status_code == 200
        assert r_status.json()["dataSource"] == "live"

        # 2. GET /api/v1/telemetry
        r_tel = client.get("/api/v1/telemetry")
        assert r_tel.status_code == 200
        assert len(r_tel.json()["metrics"]) == 9

        # 3. POST /api/v1/scanner/start
        r_start = client.post("/api/v1/scanner/start")
        assert r_start.status_code == 200
        assert r_start.json()["status"] == "success"

        # 4. POST /api/v1/scanner/stop
        r_stop = client.post("/api/v1/scanner/stop")
        assert r_stop.status_code == 200
        assert r_stop.json()["status"] == "success"

        # 5. GET /api/v1/scanner/scan/{symbol}
        r_scan = client.get("/api/v1/scanner/scan/BTCUSDT", params={"period": "15m", "zigzag_period": 2})
        assert r_scan.status_code == 200
        assert r_scan.json()["symbol"] == "BTCUSDT"
        assert r_scan.json()["period"] == "15"
        assert r_scan.json()["count"] == 1

        # 6. GET /api/v1/signals
        r_signals = client.get("/api/v1/signals", params={"symbol": "BTCUSDT", "direction": "LONG"})
        assert r_signals.status_code == 200
        assert r_signals.json()["count"] >= 1

        # 7. GET /api/v1/symbols/top
        r_top = client.get("/api/v1/symbols/top", params={"limit": 1})
        assert r_top.status_code == 200
        assert r_top.json()["symbols"][0]["symbol"] == "BTCUSDT"

        # 8. GET /api/v1/settings
        r_get_set = client.get("/api/v1/settings")
        assert r_get_set.status_code == 200
        assert r_get_set.json()["parity"] == "USDT"

        # 9. PUT /api/v1/settings
        r_put_set = client.put(
            "/api/v1/settings",
            json={"parity": "USDC", "zigzag_period": 12, "period_1": "15m", "period_2": "4h"},
        )
        assert r_put_set.status_code == 200
        assert r_put_set.json()["updated"] is True
        assert r_put_set.json()["parity"] == "USDC"
        assert r_put_set.json()["zigzag_period"] == 12

        # 10. POST /api/v1/ai/evaluate
        r_ai = client.post(
            "/api/v1/ai/evaluate",
            json={
                "symbol": "BTCUSDT",
                "direction": "LONG",
                "price": 126.0,
                "stop_loss": 91.84,
                "take_profit": 180.0,
                "risk_reward": 1.6,
            },
        )
        assert r_ai.status_code == 200
        assert r_ai.json()["mode"] == "deterministic_fallback"
        assert r_ai.json()["structural_verdict"] == "CONFIRMED"

        # 11. POST /api/v1/backtest
        r_bt = client.post(
            "/api/v1/backtest",
            json={"symbol": "BTCUSDT", "period": "15m", "zigzag_period": 5, "candle_count": 120},
        )
        assert r_bt.status_code == 200
        assert r_bt.json()["source"] == "synthetic"
        assert len(r_bt.json()["equity_curve"]) == 120

        # 12. GET /api/v1/streams/status
        r_ws_status = client.get("/api/v1/streams/status")
        assert r_ws_status.status_code == 200
        assert r_ws_status.json()["protocol"] == "Bybit V5 Public Linear WS"

        # 13. POST /api/v1/streams/start
        r_ws_start = client.post("/api/v1/streams/start", json={"topics": ["tickers.ETHUSDT"]})
        assert r_ws_start.status_code == 200
        mock_manager.subscribe.assert_awaited_once_with(["tickers.ETHUSDT"])
        mock_manager.start.assert_awaited_once()

        # 14. POST /api/v1/streams/stop
        r_ws_stop = client.post("/api/v1/streams/stop")
        assert r_ws_stop.status_code == 200
        mock_manager.stop.assert_awaited_once()


def test_gemini_deterministic_fallback_and_mocked_interactions(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GEMINI_MODEL", "gemini-2.5-flash")
    assert gemini_service.resolve_gemini_model() == "gemini-3.8-flash"

    # Deterministic fallback without GEMINI_API_KEY
    confirmed = gemini_service.evaluate_signal(
        {
            "symbol": "BTCUSDT",
            "direction": "LONG",
            "price": 100.0,
            "stop_loss": 90.0,
            "take_profit": 120.0,
        }
    )
    assert confirmed.mode == "deterministic_fallback"
    assert confirmed.structural_verdict == "CONFIRMED"

    rejected = gemini_service.evaluate_signal(
        {
            "symbol": "BTCUSDT",
            "direction": "SHORT",
            "price": 100.0,
            "stop_loss": 95.0,  # Invalid SL below entry for SHORT
            "take_profit": 80.0,
        }
    )
    assert rejected.structural_verdict == "REJECTED"

    # Mocked live google-genai Interactions API
    monkeypatch.setenv("GEMINI_API_KEY", "test-gemini-key")
    mock_interaction = SimpleNamespace(
        outputs=[
            SimpleNamespace(
                text=json.dumps(
                    {
                        "symbol": "BTCUSDT",
                        "direction": "LONG",
                        "pattern": "HH-LH-HH",
                        "confidence": 0.91,
                        "structural_verdict": "CONFIRMED",
                        "summary": "Clean 0.618-0.786 pullback confluence.",
                        "risk_note": "Stop anchored at 1.272 invalidation.",
                    }
                )
            )
        ]
    )
    mock_client = MagicMock()
    mock_client.interactions.create.return_value = mock_interaction
    monkeypatch.setattr(gemini_service.genai, "Client", lambda api_key: mock_client)

    live_eval = gemini_service.evaluate_signal(
        {
            "symbol": "BTCUSDT",
            "direction": "LONG",
            "price": 100.0,
            "stop_loss": 90.0,
            "take_profit": 120.0,
        }
    )
    assert live_eval.mode == "live"
    assert live_eval.model == "gemini-3.8-flash"
    assert live_eval.confidence == 0.91
    assert mock_client.interactions.create.call_count == 1


async def test_mcp_lists_and_invokes_all_12_tools(monkeypatch: pytest.MonkeyPatch) -> None:
    closes, highs, lows = _build_long_hh_lh_hh_series()
    klines_payload = {
        "timestamps": [1_700_000_000_000 + i * 900_000 for i in range(len(closes))],
        "opens": list(closes),
        "highs": highs,
        "lows": lows,
        "closes": closes,
        "volumes": [1000.0] * len(closes),
    }

    monkeypatch.setattr(bybit_service, "F_Get_Klines", lambda symbol, period, limit=300: klines_payload)
    monkeypatch.setattr(bybit_service, "F_Get_Volume", lambda symbol: 15_000_000.0)
    monkeypatch.setattr(
        bybit_service,
        "F_Get_Symbol",
        lambda: [{"symbol": "BTCUSDT", "volume": 500_000_000.0}],
    )
    monkeypatch.setattr(
        scanner_engine,
        "F_Start_Scanner",
        lambda: {"status": "success", "message": "Scanner started."},
    )
    monkeypatch.setattr(
        scanner_engine,
        "F_Stop_Scanner",
        lambda: {"status": "success", "message": "Scanner stopped."},
    )

    mock_manager = MagicMock()
    mock_manager.subscribe = AsyncMock()
    mock_manager.unsubscribe = AsyncMock()
    mock_manager.start = AsyncMock()
    mock_manager.stop = AsyncMock()
    mock_manager.get_status.return_value = {
        "connected": False,
        "ws_url": "wss://stream.bybit.com/v5/public/linear",
        "topics": ["tickers.BTCUSDT"],
        "messages_received": 0,
        "pings_sent": 0,
        "last_message_at": None,
        "last_error": None,
    }
    monkeypatch.setattr(api_routes, "get_stream_manager", lambda: mock_manager)

    tools = await mcp.list_tools()
    tool_names = {tool.name for tool in tools}
    expected_names = {
        "get_scanner_status",
        "start_market_scanner",
        "stop_market_scanner",
        "scan_single_symbol",
        "get_recent_signals",
        "evaluate_signal_with_gemini",
        "run_signal_backtest",
        "get_scanner_settings",
        "update_scanner_settings",
        "manage_websocket_streams",
        "get_telemetry_summary",
        "get_top_volume_symbols",
    }
    assert tool_names == expected_names

    invocations = [
        ("get_scanner_status", {}),
        ("start_market_scanner", {}),
        ("stop_market_scanner", {}),
        (
            "scan_single_symbol",
            {"symbol": "BTCUSDT", "period": "15m", "zigzag_period": 2, "notify": False, "save_to_db": True},
        ),
        ("get_recent_signals", {"limit": 5, "symbol": "BTCUSDT", "direction": "LONG"}),
        (
            "evaluate_signal_with_gemini",
            {"symbol": "BTCUSDT", "direction": "LONG", "price": 126.0, "stop_loss": 91.84, "take_profit": 180.0},
        ),
        ("run_signal_backtest", {"symbol": "BTCUSDT", "period": "15", "zigzag_period": 5, "candle_count": 80}),
        ("get_scanner_settings", {}),
        ("update_scanner_settings", {"parity": "USDT", "zigzag_period": 10}),
        ("manage_websocket_streams", {"action": "status"}),
        ("get_telemetry_summary", {}),
        ("get_top_volume_symbols", {"limit": 5}),
    ]

    for name, args in invocations:
        result = await mcp.call_tool(name, args)
        assert result.is_error is False, f"MCP tool {name} failed: {result}"
        assert result.structured_content is not None
        assert "result" in result.structured_content
