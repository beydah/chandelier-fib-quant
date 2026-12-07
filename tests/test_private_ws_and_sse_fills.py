"""Tests for Bybit V5 Private WebSocket, fill/stop EventBus & SSE streaming, reconciliation, and v3 profiles."""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
from pathlib import Path
import threading
import time
from typing import Any, Dict, List
from unittest.mock import AsyncMock, MagicMock

from fastapi.testclient import TestClient
import pytest
from websockets.asyncio.server import serve

from bybit_scanner.core import database as db
from bybit_scanner.core import telemetry
from bybit_scanner.core.events import get_event_bus, reset_event_bus
from bybit_scanner.interfaces.api.app import create_app
from bybit_scanner.interfaces.mcp.server import mcp
from bybit_scanner.market import private_ws
from bybit_scanner.market.private_ws import (
    DEDUP_CACHE_MAXLEN,
    DEFAULT_PRIVATE_WS_MAINNET_URL,
    DEFAULT_PRIVATE_WS_TESTNET_URL,
    BybitPrivateStreamManager,
    build_auth_message,
    get_private_stream_manager,
)


def _metric_sample_value(metric_name: str, labels: Dict[str, str]) -> float:
    for family in telemetry.REGISTRY.collect():
        for sample in family.samples:
            if sample.name == metric_name and all(
                sample.labels.get(k) == v for k, v in labels.items()
            ):
                return float(sample.value)
    return 0.0


def test_build_auth_message_hmac_and_endpoint_resolution(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    expires = 1_750_000_000_000
    msg = build_auth_message("key-123", "secret-xyz", expires_ms=expires)
    expected_sig = hmac.new(
        b"secret-xyz",
        f"GET/realtime{expires}".encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()

    assert msg == {"op": "auth", "args": ["key-123", expires, expected_sig]}
    assert BybitPrivateStreamManager.build_auth_message(
        "key-123", "secret-xyz", expires_ms=expires
    ) == msg

    mainnet_mgr = BybitPrivateStreamManager()
    assert mainnet_mgr.ws_url == DEFAULT_PRIVATE_WS_MAINNET_URL
    assert mainnet_mgr.testnet is False

    testnet_flag_mgr = BybitPrivateStreamManager(testnet=True)
    assert testnet_flag_mgr.ws_url == DEFAULT_PRIVATE_WS_TESTNET_URL
    assert testnet_flag_mgr.testnet is True

    monkeypatch.setenv("BYBIT_TESTNET", "true")
    env_testnet_mgr = BybitPrivateStreamManager()
    assert env_testnet_mgr.ws_url == DEFAULT_PRIVATE_WS_TESTNET_URL
    assert env_testnet_mgr.testnet is True

    assert get_private_stream_manager() is get_private_stream_manager()


def test_process_private_message_fills_stops_updates_and_dedup(
    isolated_runtime_state: Path,
) -> None:
    reset_event_bus()
    bus = get_event_bus()

    db.save_or_update_order(
        client_order_id="cid-priv-1",
        exchange_order_id="oid-priv-1",
        exchange="bybit",
        ccxt_exchange_id="bybit",
        market_type="swap",
        mode="live",
        symbol="BTCUSDT",
        ccxt_symbol="BTC/USDT:USDT",
        direction="LONG",
        side="buy",
        order_type="limit",
        status="open",
        quantity=0.02,
        entry_price=95000.0,
        stop_loss=93000.0,
        take_profit=99000.0,
        sl_order_id="oid-sl-1",
        tp_order_id="oid-tp-1",
        db_path=str(isolated_runtime_state),
    )
    db.upsert_execution_position(
        position_key="live:bybit:swap:BTCUSDT:LONG",
        exchange="bybit",
        ccxt_exchange_id="bybit",
        market_type="swap",
        mode="live",
        symbol="BTCUSDT",
        ccxt_symbol="BTC/USDT:USDT",
        direction="LONG",
        status="OPEN",
        quantity=0.02,
        entry_price=95000.0,
        notional_usd=1900.0,
        stop_loss=93000.0,
        take_profit=99000.0,
        client_order_id="cid-priv-1",
        db_path=str(isolated_runtime_state),
    )

    mgr = BybitPrivateStreamManager(db_path=str(isolated_runtime_state))
    before_filled = _metric_sample_value(
        "scanner_private_ws_events_total", {"event_type": "order_filled"}
    )
    before_stop = _metric_sample_value(
        "scanner_private_ws_events_total", {"event_type": "stop_triggered"}
    )
    before_updated = _metric_sample_value(
        "scanner_private_ws_events_total", {"event_type": "order_updated"}
    )

    # 1. Partial/New order -> order_updated
    upd_events = mgr.process_private_message(
        {
            "topic": "order",
            "data": [
                {
                    "orderId": "oid-priv-1",
                    "orderLinkId": "cid-priv-1",
                    "symbol": "BTCUSDT",
                    "side": "Buy",
                    "orderStatus": "PartiallyFilled",
                    "cumExecQty": "0.01",
                    "avgPrice": "94980",
                }
            ],
        }
    )
    assert len(upd_events) == 1
    assert upd_events[0]["event_type"] == "order_updated"
    assert upd_events[0]["matched_order"] is True

    # Duplicate orderId:orderStatus:cumExecQty must be dropped
    dup_upd = mgr.process_private_message(
        {
            "topic": "order",
            "data": [
                {
                    "orderId": "oid-priv-1",
                    "orderLinkId": "cid-priv-1",
                    "symbol": "BTCUSDT",
                    "side": "Buy",
                    "orderStatus": "PartiallyFilled",
                    "cumExecQty": "0.01",
                    "avgPrice": "94980",
                }
            ],
        }
    )
    assert dup_upd == []
    assert mgr.dedup_dropped == 1

    # 2. Execution fill -> order_filled + updates SQLite order to filled
    fill_events = mgr.process_private_message(
        {
            "topic": "execution",
            "data": [
                {
                    "execId": "exec-abc-001",
                    "orderId": "oid-priv-1",
                    "orderLinkId": "cid-priv-1",
                    "symbol": "BTCUSDT",
                    "side": "Buy",
                    "orderStatus": "Filled",
                    "execPrice": "95010.5",
                    "execQty": "0.02",
                    "cumExecQty": "0.02",
                }
            ],
        }
    )
    assert len(fill_events) == 1
    assert fill_events[0]["event_type"] == "order_filled"
    assert fill_events[0]["matched_order"] is True

    # Duplicate execId must be dropped
    assert (
        mgr.process_private_message(
            {
                "topic": "execution",
                "data": [
                    {
                        "execId": "exec-abc-001",
                        "orderId": "oid-priv-1",
                        "orderLinkId": "cid-priv-1",
                        "symbol": "BTCUSDT",
                        "side": "Buy",
                        "orderStatus": "Filled",
                        "execPrice": "95010.5",
                        "execQty": "0.02",
                    }
                ],
            }
        )
        == []
    )
    assert mgr.dedup_dropped == 2

    refreshed_order = db.get_order_by_client_id("cid-priv-1", db_path=str(isolated_runtime_state))
    assert refreshed_order is not None
    assert refreshed_order["status"] == "filled"
    assert refreshed_order["executed_price"] == pytest.approx(95010.5)

    # 3. Stop trigger on SL order -> stop_triggered + closes open position on fill
    stop_events = mgr.process_private_message(
        {
            "topic": "order",
            "data": [
                {
                    "orderId": "oid-sl-1",
                    "symbol": "BTCUSDT",
                    "side": "Sell",
                    "orderStatus": "Filled",
                    "stopOrderType": "StopLoss",
                    "createType": "CreateByStopLoss",
                    "avgPrice": "93000.0",
                    "cumExecQty": "0.02",
                    "closedPnl": "-40.21",
                }
            ],
        }
    )
    assert len(stop_events) == 1
    assert stop_events[0]["event_type"] == "stop_triggered"
    assert stop_events[0]["matched_order"] is True

    open_after = db.list_execution_positions(
        status="OPEN",
        mode="live",
        symbol="BTCUSDT",
        db_path=str(isolated_runtime_state),
    )
    assert open_after == []

    # Verify Prometheus counter increments
    assert (
        _metric_sample_value("scanner_private_ws_events_total", {"event_type": "order_updated"})
        == before_updated + 1.0
    )
    assert (
        _metric_sample_value("scanner_private_ws_events_total", {"event_type": "order_filled"})
        == before_filled + 1.0
    )
    assert (
        _metric_sample_value("scanner_private_ws_events_total", {"event_type": "stop_triggered"})
        == before_stop + 1.0
    )

    recent_types = [evt["type"] for evt in bus.recent_events(limit=10)]
    assert recent_types == ["order_updated", "order_filled", "stop_triggered"]

    # 4. Bounded deduplication cache (maxlen=2048)
    for idx in range(DEDUP_CACHE_MAXLEN + 10):
        res = mgr.process_private_message(
            {
                "topic": "execution",
                "data": [{"execId": f"bulk-exec-{idx}", "symbol": "ETHUSDT", "execPrice": "3400"}],
            }
        )
        assert len(res) == 1

    assert mgr.get_status()["dedup_cache_size"] == DEDUP_CACHE_MAXLEN
    # Earliest bulk key (bulk-exec-0) should now have been evicted, while latest remains cached
    assert (
        mgr.process_private_message(
            {"topic": "execution", "data": [{"execId": f"bulk-exec-{DEDUP_CACHE_MAXLEN + 9}", "symbol": "ETHUSDT"}]}
        )
        == []
    )
    evicted_replay = mgr.process_private_message(
        {"topic": "execution", "data": [{"execId": "bulk-exec-0", "symbol": "ETHUSDT"}]}
    )
    assert len(evicted_replay) == 1


async def test_private_ws_loopback_auth_subscribe_heartbeat_and_fills(
    isolated_runtime_state: Path,
) -> None:
    received_ops: List[Dict[str, Any]] = []
    auth_seen = asyncio.Event()
    sub_seen = asyncio.Event()
    ping_seen = asyncio.Event()

    async def ws_handler(websocket: Any) -> None:
        async for raw in websocket:
            frame = json.loads(raw)
            received_ops.append(frame)
            op = frame.get("op")
            if op == "auth":
                auth_seen.set()
                await websocket.send(json.dumps({"op": "auth", "success": True, "ret_msg": ""}))
            elif op == "subscribe":
                sub_seen.set()
                await websocket.send(json.dumps({"op": "subscribe", "success": True}))
                await websocket.send(
                    json.dumps(
                        {
                            "topic": "execution",
                            "data": [
                                {
                                    "execId": "loopback-exec-1",
                                    "orderId": "loopback-oid-1",
                                    "symbol": "SOLUSDT",
                                    "side": "Buy",
                                    "orderStatus": "Filled",
                                    "execPrice": "215.5",
                                    "execQty": "2.0",
                                }
                            ],
                        }
                    )
                )
            elif op == "ping":
                ping_seen.set()
                await websocket.send(json.dumps({"op": "pong", "ret_msg": "pong"}))

    async with serve(ws_handler, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
        mgr = BybitPrivateStreamManager(
            base_ws_url=f"ws://127.0.0.1:{port}",
            api_key="test-key",
            api_secret="test-secret",
            heartbeat_interval=0.05,
            reconnect_delay=0.05,
            db_path=str(isolated_runtime_state),
        )
        await mgr.start()
        try:
            await asyncio.wait_for(auth_seen.wait(), timeout=3.0)
            await asyncio.wait_for(sub_seen.wait(), timeout=3.0)
            await asyncio.wait_for(ping_seen.wait(), timeout=3.0)
            for _ in range(40):
                if mgr.fills_received >= 1:
                    break
                await asyncio.sleep(0.02)

            status = mgr.get_status()
            assert status["connected"] is True
            assert status["authenticated"] is True
            assert status["subscribedTopics"] == ["order", "execution"]
            assert status["pings_sent"] >= 1
            assert status["fills_received"] == 1
            assert any(
                op.get("op") == "subscribe" and op.get("args") == ["order", "execution"]
                for op in received_ops
            )
        finally:
            await mgr.stop()

        assert mgr.get_status()["connected"] is False
        assert mgr.get_status()["authenticated"] is False


def test_sse_stream_emits_fill_stop_update_and_reconcile_events(
    isolated_runtime_state: Path,
) -> None:
    reset_event_bus()
    app = create_app()
    mgr = BybitPrivateStreamManager(db_path=str(isolated_runtime_state))

    def _emit_events() -> None:
        time.sleep(0.15)
        mgr.process_private_message(
            {
                "topic": "order",
                "data": [
                    {
                        "orderId": "sse-oid-1",
                        "symbol": "BTCUSDT",
                        "side": "Buy",
                        "orderStatus": "New",
                    }
                ],
            }
        )
        mgr.process_private_message(
            {
                "topic": "execution",
                "data": [
                    {
                        "execId": "sse-exec-1",
                        "orderId": "sse-oid-1",
                        "symbol": "BTCUSDT",
                        "side": "Buy",
                        "orderStatus": "Filled",
                        "execPrice": "96000",
                        "execQty": "0.01",
                    }
                ],
            }
        )
        mgr.process_private_message(
            {
                "topic": "order",
                "data": [
                    {
                        "orderId": "sse-sl-1",
                        "symbol": "ETHUSDT",
                        "side": "Sell",
                        "orderStatus": "Triggered",
                        "stopOrderType": "StopLoss",
                    }
                ],
            }
        )
        get_event_bus().publish(
            "reconciliation_completed",
            {"status": "ok", "orders_checked": 1, "positions_checked": 0, "discrepancies_found": 0},
        )

    emitter = threading.Thread(target=_emit_events, daemon=True)
    with TestClient(app) as client:
        emitter.start()
        res = client.get("/api/v1/events/stream", params={"max_events": 5})
        emitter.join(timeout=3.0)

    assert res.status_code == 200
    assert "event: snapshot" in res.text
    assert "event: order_updated" in res.text
    assert "event: order_filled" in res.text
    assert "event: stop_triggered" in res.text
    assert "event: reconciliation_completed" in res.text


async def test_reconcile_private_stream_and_v3_profiles_routes_and_mcp() -> None:
    mock_priv = MagicMock()
    mock_priv.start = AsyncMock()
    mock_priv.stop = AsyncMock()
    mock_priv.subscribe = AsyncMock()
    mock_priv.unsubscribe = AsyncMock()
    mock_priv.get_status.return_value = {
        "connected": False,
        "authenticated": False,
        "state": "DISCONNECTED",
        "endpoint": DEFAULT_PRIVATE_WS_MAINNET_URL,
        "protocol": "Bybit V5 Private WS",
        "topics": ["order", "execution"],
        "subscribedTopics": ["order", "execution"],
        "fills_received": 0,
        "stops_triggered": 0,
    }
    private_ws.set_private_stream_manager(mock_priv)

    app = create_app()
    with TestClient(app) as client:
        # 1. GET /api/v1/execution/private-stream
        r_priv = client.get("/api/v1/execution/private-stream")
        assert r_priv.status_code == 200
        assert r_priv.json()["protocol"] == "Bybit V5 Private WS"

        # 2. POST /api/v1/execution/private-stream/{action}
        r_start = client.post(
            "/api/v1/execution/private-stream/start",
            json={"topics": ["order", "execution"]},
        )
        assert r_start.status_code == 200
        assert r_start.json()["action"] == "start"
        mock_priv.start.assert_awaited_once()

        r_stop = client.post("/api/v1/execution/private-stream/stop")
        assert r_stop.status_code == 200
        assert r_stop.json()["action"] == "stop"
        mock_priv.stop.assert_awaited_once()

        r_bad_action = client.post("/api/v1/execution/private-stream/invalid_op")
        assert r_bad_action.status_code == 422

        # 3. POST /api/v1/execution/reconcile & GET /api/v1/execution/reconcile/status
        r_recon = client.post("/api/v1/execution/reconcile", json={"mode": "paper", "dry_run": True})
        assert r_recon.status_code == 200
        assert r_recon.json()["status"] == "ok"
        assert "matched" in r_recon.json()

        r_recon_status = client.get("/api/v1/execution/reconcile/status")
        assert r_recon_status.status_code == 200
        recon_status_body = r_recon_status.json()
        assert "total_runs" in recon_status_body
        assert recon_status_body["total_runs"] >= 1
        assert "totals" in recon_status_body

        # 4. GET /api/v1/strategy/v3-profiles & PUT /api/v1/strategy/v3-profiles/{symbol}
        r_profiles = client.get("/api/v1/strategy/v3-profiles")
        assert r_profiles.status_code == 200
        symbols = {item["symbol"] for item in r_profiles.json()["profiles"]}
        assert {"BTCUSDT", "ETHUSDT", "SOLUSDT"}.issubset(symbols)

        r_put_profile = client.put(
            "/api/v1/strategy/v3-profiles/BTCUSDT",
            json={
                "chandelier_atr_mult": 4.2,
                "breakeven_r": 1.4,
                "trailing_entry_offset_pct": 0.004,
            },
        )
        assert r_put_profile.status_code == 200
        assert r_put_profile.json()["updated"] is True
        assert r_put_profile.json()["profile"]["chandelier_atr_mult"] == pytest.approx(4.2)
        assert r_put_profile.json()["profile"]["breakeven_r"] == pytest.approx(1.4)
        assert r_put_profile.json()["profile"]["trailing_entry_offset_pct"] == pytest.approx(0.004)
        assert r_put_profile.json()["profile"]["source"] == "sqlite"

        r_bad_sym = client.put("/api/v1/strategy/v3-profiles/BAD;SYM", json={"breakeven_r": 1.2})
        assert r_bad_sym.status_code == 422

    # 5. MCP tools: reconcile_execution_state & get_v3_symbol_profiles
    mcp_recon = await mcp.call_tool("reconcile_execution_state", {"mode": "paper", "dry_run": True})
    assert mcp_recon.is_error is False
    assert mcp_recon.structured_content is not None
    assert mcp_recon.structured_content["result"]["status"] == "ok"

    mcp_profiles = await mcp.call_tool("get_v3_symbol_profiles", {"symbol": "BTCUSDT"})
    assert mcp_profiles.is_error is False
    assert mcp_profiles.structured_content is not None
    btc_profile = mcp_profiles.structured_content["result"]["profile"]
    assert btc_profile["symbol"] == "BTCUSDT"
    assert btc_profile["chandelier_atr_mult"] == pytest.approx(4.2)
    assert btc_profile["breakeven_r"] == pytest.approx(1.4)
