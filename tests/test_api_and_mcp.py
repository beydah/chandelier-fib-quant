"""Tests for FastAPI health/metrics/v1 routes (incl. SSE & execution), Gemini, and all 19 MCP tools."""

import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

from fastapi.testclient import TestClient
import pytest

from bybit_scanner.core import database as db
from bybit_scanner.integrations import gemini_evaluator
from bybit_scanner.interfaces.api.app import create_app
from bybit_scanner.interfaces.mcp.server import mcp
from bybit_scanner.market import bybit_client, scanner_service, stream_manager
from tests.test_strategy_mtf_and_walkforward import build_long_hh_lh_hh_series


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


def test_all_23_api_v1_routes(monkeypatch: pytest.MonkeyPatch) -> None:
    closes, highs, lows = build_long_hh_lh_hh_series()
    klines_payload = {
        "timestamps": [1_700_000_000_000 + i * 900_000 for i in range(len(closes))],
        "opens": list(closes),
        "highs": highs,
        "lows": lows,
        "closes": closes,
        "volumes": [1000.0] * len(closes),
    }

    monkeypatch.setattr(bybit_client, "fetch_klines", lambda symbol, period, limit=300: klines_payload)
    monkeypatch.setattr(bybit_client, "fetch_symbol_volume", lambda symbol: 25_000_000.0)
    monkeypatch.setattr(
        bybit_client,
        "fetch_top_volume_symbols",
        lambda limit=20, parity=None: [
            {"symbol": "BTCUSDT", "volume": 900_000_000.0},
            {"symbol": "ETHUSDT", "volume": 200_000_000.0},
        ][:limit],
    )
    monkeypatch.setattr(
        scanner_service,
        "start_scanner",
        lambda: {"status": "success", "message": "Scanner started."},
    )
    monkeypatch.setattr(
        scanner_service,
        "stop_scanner",
        lambda: {"status": "success", "message": "Scanner stopped."},
    )

    mock_manager = MagicMock()
    mock_manager.testnet = False
    mock_manager.subscribe = AsyncMock()
    mock_manager.start = AsyncMock()
    mock_manager.stop = AsyncMock()
    mock_manager.get_cached_klines.return_value = None
    mock_manager.get_status.return_value = {
        "connected": False,
        "ws_url": "wss://stream.bybit.com/v5/public/linear",
        "protocol": "Bybit V5 Public Linear WS",
        "topics": ["tickers.BTCUSDT"],
        "messages_received": 0,
        "pings_sent": 0,
        "last_message_at": None,
        "last_error": None,
    }
    stream_manager.set_stream_manager(mock_manager)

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
        assert len(r_tel.json()["metrics"]) == 16

        # 3. POST /api/v1/scanner/start
        r_start = client.post("/api/v1/scanner/start")
        assert r_start.status_code == 200
        assert r_start.json()["status"] == "success"

        # 4. POST /api/v1/scanner/stop
        r_stop = client.post("/api/v1/scanner/stop")
        assert r_stop.status_code == 200
        assert r_stop.json()["status"] == "success"

        # 5. GET /api/v1/scanner/scan/{symbol}
        r_scan = client.get(
            "/api/v1/scanner/scan/BTCUSDT",
            params={"period": "15m", "zigzag_period": 2, "strategy_version": "v1", "mtf_enabled": False},
        )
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

        # 12. POST /api/v1/backtest/walk-forward
        r_wf = client.post(
            "/api/v1/backtest/walk-forward",
            json={
                "symbol": "BTCUSDT",
                "period": "15m",
                "htf_period": "1h",
                "zigzag_candidates": [5, 8, 10],
                "candle_count": 320,
                "train_bars": 180,
                "test_bars": 40,
            },
        )
        assert r_wf.status_code == 200
        wf_body = r_wf.json()
        assert wf_body["source"] == "synthetic"
        assert "sensitivity_matrix" in wf_body
        assert "walk_forward" in wf_body
        assert "stability_ratio" in wf_body

        # 13. GET /api/v1/streams/status
        r_ws_status = client.get("/api/v1/streams/status")
        assert r_ws_status.status_code == 200
        assert r_ws_status.json()["protocol"] == "Bybit V5 Public Linear WS"

        # 14. POST /api/v1/streams/start
        r_ws_start = client.post("/api/v1/streams/start", json={"topics": ["tickers.ETHUSDT"]})
        assert r_ws_start.status_code == 200
        mock_manager.subscribe.assert_awaited_once_with(["tickers.ETHUSDT"])
        mock_manager.start.assert_awaited_once()

        # 15. POST /api/v1/streams/stop
        r_ws_stop = client.post("/api/v1/streams/stop")
        assert r_ws_stop.status_code == 200
        mock_manager.stop.assert_awaited_once()

        # 16. GET /api/v1/events/stream?max_events=1 (SSE)
        r_sse = client.get("/api/v1/events/stream", params={"max_events": 1})
        assert r_sse.status_code == 200
        assert "text/event-stream" in r_sse.headers.get("content-type", "")
        assert "event: snapshot" in r_sse.text
        assert "data:" in r_sse.text

        # 17. GET /api/v1/execution/exchanges
        r_exchanges = client.get("/api/v1/execution/exchanges")
        assert r_exchanges.status_code == 200
        ex_body = r_exchanges.json()
        assert ex_body["featured_count"] == 8
        assert ex_body["supported_ccxt_count"] >= 100

        # 18. GET /api/v1/execution/status
        r_exec_status = client.get("/api/v1/execution/status")
        assert r_exec_status.status_code == 200
        assert r_exec_status.json()["execution_mode"] == "paper"

        # 19. POST /api/v1/execution/orders
        r_order = client.post(
            "/api/v1/execution/orders",
            json={
                "symbol": "BTCUSDT",
                "direction": "LONG",
                "exchange": "bybit",
                "market_type": "swap",
                "order_type": "market",
                "notional_usd": 400.0,
                "entry_price": 95000.0,
                "stop_loss": 93000.0,
                "take_profit": 99000.0,
                "client_order_id": "api-cid-001",
            },
        )
        assert r_order.status_code == 200
        assert r_order.json()["status"] == "filled"

        # 20. GET /api/v1/execution/orders
        r_orders = client.get("/api/v1/execution/orders", params={"exchange": "bybit"})
        assert r_orders.status_code == 200
        assert r_orders.json()["count"] >= 1

        # 21. GET /api/v1/execution/positions
        r_positions = client.get("/api/v1/execution/positions", params={"status": "OPEN"})
        assert r_positions.status_code == 200
        assert r_positions.json()["count"] == 1

        # 22. POST /api/v1/execution/orders/{client_order_id}/cancel (open order)
        db.save_or_update_order(
            client_order_id="api-open-cancel-1",
            exchange_order_id="paper-open-1",
            exchange="bybit",
            ccxt_exchange_id="bybit",
            market_type="swap",
            mode="paper",
            symbol="ETHUSDT",
            ccxt_symbol="ETH/USDT:USDT",
            direction="LONG",
            side="buy",
            order_type="limit",
            status="open",
            quantity=0.1,
            entry_price=3000.0,
        )
        r_cancel = client.post("/api/v1/execution/orders/api-open-cancel-1/cancel")
        assert r_cancel.status_code == 200
        assert r_cancel.json()["canceled"] is True
        assert r_cancel.json()["order"]["status"] == "canceled"

        # 23. POST /api/v1/execution/positions/flatten
        r_flatten = client.post("/api/v1/execution/positions/flatten", json={"symbol": "BTCUSDT"})
        assert r_flatten.status_code == 200
        assert r_flatten.json()["closed_count"] == 1


def test_sse_events_stream_query_api_key_auth(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("API_SECRET_KEY", "sse-secret-token")
    app = create_app()
    with TestClient(app) as client:
        unauth = client.get("/api/v1/events/stream", params={"max_events": 1})
        assert unauth.status_code == 401

        authed = client.get(
            "/api/v1/events/stream",
            params={"max_events": 1, "api_key": "sse-secret-token"},
        )
        assert authed.status_code == 200
        assert "event: snapshot" in authed.text


def test_gemini_deterministic_fallback_and_mocked_interactions(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GEMINI_MODEL", "gemini-2.5-flash")
    assert gemini_evaluator.resolve_gemini_model() == "gemini-3.8-flash"

    confirmed = gemini_evaluator.evaluate_signal(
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

    rejected = gemini_evaluator.evaluate_signal(
        {
            "symbol": "BTCUSDT",
            "direction": "SHORT",
            "price": 100.0,
            "stop_loss": 95.0,
            "take_profit": 80.0,
        }
    )
    assert rejected.structural_verdict == "REJECTED"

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
    monkeypatch.setattr(gemini_evaluator.genai, "Client", lambda api_key: mock_client)

    live_eval = gemini_evaluator.evaluate_signal(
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


async def test_mcp_lists_and_invokes_all_19_tools(monkeypatch: pytest.MonkeyPatch) -> None:
    closes, highs, lows = build_long_hh_lh_hh_series()
    klines_payload = {
        "timestamps": [1_700_000_000_000 + i * 900_000 for i in range(len(closes))],
        "opens": list(closes),
        "highs": highs,
        "lows": lows,
        "closes": closes,
        "volumes": [1000.0] * len(closes),
    }

    monkeypatch.setattr(bybit_client, "fetch_klines", lambda symbol, period, limit=300: klines_payload)
    monkeypatch.setattr(bybit_client, "fetch_symbol_volume", lambda symbol: 15_000_000.0)
    monkeypatch.setattr(
        bybit_client,
        "fetch_top_volume_symbols",
        lambda limit=20, parity=None: [{"symbol": "BTCUSDT", "volume": 500_000_000.0}],
    )
    monkeypatch.setattr(
        scanner_service,
        "start_scanner",
        lambda: {"status": "success", "message": "Scanner started."},
    )
    monkeypatch.setattr(
        scanner_service,
        "stop_scanner",
        lambda: {"status": "success", "message": "Scanner stopped."},
    )

    mock_manager = MagicMock()
    mock_manager.subscribe = AsyncMock()
    mock_manager.unsubscribe = AsyncMock()
    mock_manager.start = AsyncMock()
    mock_manager.stop = AsyncMock()
    mock_manager.get_cached_klines.return_value = None
    mock_manager.get_status.return_value = {
        "connected": False,
        "ws_url": "wss://stream.bybit.com/v5/public/linear",
        "topics": ["tickers.BTCUSDT"],
        "messages_received": 0,
        "pings_sent": 0,
        "last_message_at": None,
        "last_error": None,
    }
    stream_manager.set_stream_manager(mock_manager)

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
        "run_walk_forward_matrix",
        "get_scanner_settings",
        "update_scanner_settings",
        "manage_websocket_streams",
        "get_telemetry_summary",
        "get_top_volume_symbols",
        "list_supported_exchanges",
        "execute_signal_order",
        "get_execution_ledger",
        "flatten_execution_positions",
        "reconcile_execution_state",
        "get_v3_symbol_profiles",
    }
    assert tool_names == expected_names

    invocations = [
        ("get_scanner_status", {}),
        ("start_market_scanner", {}),
        ("stop_market_scanner", {}),
        (
            "scan_single_symbol",
            {
                "symbol": "BTCUSDT",
                "period": "15m",
                "zigzag_period": 2,
                "strategy_version": "v1",
                "mtf_enabled": False,
                "notify": False,
                "save_to_db": True,
            },
        ),
        ("get_recent_signals", {"limit": 5, "symbol": "BTCUSDT", "direction": "LONG"}),
        (
            "evaluate_signal_with_gemini",
            {"symbol": "BTCUSDT", "direction": "LONG", "price": 126.0, "stop_loss": 91.84, "take_profit": 180.0},
        ),
        ("run_signal_backtest", {"symbol": "BTCUSDT", "period": "15", "zigzag_period": 5, "candle_count": 80}),
        (
            "run_walk_forward_matrix",
            {
                "symbol": "BTCUSDT",
                "period": "15m",
                "htf_period": "1h",
                "zigzag_periods": [5, 8],
                "n_splits": 2,
                "candle_count": 260,
            },
        ),
        ("get_scanner_settings", {}),
        ("update_scanner_settings", {"parity": "USDT", "zigzag_period": 10}),
        ("manage_websocket_streams", {"action": "status"}),
        ("get_telemetry_summary", {}),
        ("get_top_volume_symbols", {"limit": 5}),
        ("list_supported_exchanges", {}),
        (
            "execute_signal_order",
            {
                "symbol": "BTCUSDT",
                "direction": "LONG",
                "exchange": "bybit",
                "market_type": "swap",
                "notional_usd": 300.0,
                "entry_price": 95000.0,
                "stop_loss": 93000.0,
                "take_profit": 99000.0,
                "client_order_id": "mcp-cid-001",
            },
        ),
        ("get_execution_ledger", {"limit": 10, "position_status": "OPEN"}),
        ("flatten_execution_positions", {"symbol": "BTCUSDT", "exit_price": 96000.0}),
        ("reconcile_execution_state", {"mode": "paper", "dry_run": True}),
        ("get_v3_symbol_profiles", {}),
    ]

    for name, args in invocations:
        result = await mcp.call_tool(name, args)
        assert result.is_error is False, f"MCP tool {name} failed: {result}"
        assert result.structured_content is not None
        assert "result" in result.structured_content
