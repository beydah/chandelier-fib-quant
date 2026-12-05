"""Tests for SQLite WAL concurrency, KV allowlist, single-call scanner, Telegram safety, and WebSocket loopback."""

import asyncio
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
from typing import Any, Dict, List
from unittest.mock import MagicMock

import pytest
from websockets.asyncio.server import serve

from backend.core import database as db
from backend.logger import log_service
from backend.market import bybit_service, scanner_engine
from backend.market.websocket_service import BybitPublicStreamManager
from backend.notification import telegram_service, user_repository
from tests.test_signal_and_backtest import _build_long_hh_lh_hh_series


def test_sqlite_wal_mode(isolated_runtime_state: Path) -> None:
    with db.get_connection(str(isolated_runtime_state)) as conn:
        cursor = conn.cursor()
        cursor.execute("PRAGMA journal_mode")
        row = cursor.fetchone()
    assert row is not None
    assert str(row[0]).lower() == "wal"


@pytest.mark.parametrize(
    "bad_table",
    [
        "users",
        "signals",
        "settings; DROP TABLE users--",
        "messages UNION SELECT * FROM settings",
        "",
    ],
)
def test_allowed_kv_tables_blocks_sql_injection(bad_table: str) -> None:
    with pytest.raises(ValueError, match="Unsupported KV table"):
        db.kv_get(bad_table, "any_key")
    with pytest.raises(ValueError, match="Unsupported KV table"):
        db.kv_set(bad_table, "any_key", {"x": 1})
    with pytest.raises(ValueError, match="Unsupported KV table"):
        db.kv_get_all(bad_table)


def test_concurrent_write_transaction_8_threads(isolated_runtime_state: Path) -> None:
    def worker(worker_id: int) -> int:
        for seq in range(10):
            db.save_signal(
                symbol=f"SYM{worker_id}USDT",
                period="15",
                direction="LONG" if seq % 2 == 0 else "SHORT",
                price=100.0 + seq,
                stop_loss=95.0,
                take_profit=110.0,
                volume=5_000_000.0,
                pattern="HH-LH-HH",
                risk_reward=2.0,
            )
            db.kv_set("messages", f"worker_{worker_id}_{seq}", {"ok": True})
            assert log_service.F_Add_Log("transaction", f"Worker{worker_id}", f"seq={seq}")
        return 10

    with ThreadPoolExecutor(max_workers=8) as pool:
        futures = [pool.submit(worker, idx) for idx in range(8)]
        counts = [f.result(timeout=15) for f in futures]

    assert sum(counts) == 80
    recent = db.get_recent_signals(limit=200)
    assert len(recent) == 80


def test_get_klines_and_scan_single_symbol_make_single_http_call(monkeypatch: pytest.MonkeyPatch) -> None:
    closes, highs, lows = _build_long_hh_lh_hh_series()
    # Bybit V5 returns newest-first [startTime, open, high, low, close, volume, turnover]
    newest_first = [
        [
            str(1_700_000_000_000 + i * 900_000),
            str(closes[i]),
            str(highs[i]),
            str(lows[i]),
            str(closes[i]),
            "1000.0",
            "100000.0",
        ]
        for i in range(len(closes) - 1, -1, -1)
    ]

    mock_session = MagicMock()
    mock_session.get_kline.return_value = {"retCode": 0, "result": {"list": newest_first}}
    monkeypatch.setattr(bybit_service, "_get_session", lambda: mock_session)

    klines = bybit_service.F_Get_Klines("BTCUSDT", "15", limit=300)
    assert klines is not None
    assert mock_session.get_kline.call_count == 1
    assert klines["timestamps"][0] < klines["timestamps"][-1]
    assert klines["closes"] == closes

    mock_session.get_kline.reset_mock()
    emitted = scanner_engine.scan_single_symbol(
        symbol="BTCUSDT",
        period="15",
        zigzag_period=2,
        volume=1_000_000.0,
        notify=False,
        save_to_db=False,
        cooldown_seconds=300,
    )
    assert mock_session.get_kline.call_count == 1
    assert len(emitted) == 1
    assert emitted[0]["direction"] == "LONG"


def test_signal_cooldown_deduplication(monkeypatch: pytest.MonkeyPatch) -> None:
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

    first = scanner_engine.scan_single_symbol(
        symbol="ETHUSDT",
        period="15",
        zigzag_period=2,
        volume=2_000_000.0,
        notify=False,
        save_to_db=True,
        cooldown_seconds=300,
    )
    second = scanner_engine.scan_single_symbol(
        symbol="ETHUSDT",
        period="15",
        zigzag_period=2,
        volume=2_000_000.0,
        notify=False,
        save_to_db=True,
        cooldown_seconds=300,
    )

    assert len(first) == 1
    assert len(second) == 0

    scanner_engine.clear_signal_cooldowns()
    third = scanner_engine.scan_single_symbol(
        symbol="ETHUSDT",
        period="15",
        zigzag_period=2,
        volume=2_000_000.0,
        notify=False,
        save_to_db=True,
        cooldown_seconds=300,
    )
    assert len(third) == 1
    assert len(db.get_recent_signals(limit=10, symbol="ETHUSDT")) == 2


def test_keyless_telegram_and_user_repository_safety() -> None:
    assert telegram_service.F_Start_Bot() is False
    assert telegram_service.F_Send_Message("123456", "test alert") is False
    assert telegram_service.F_Send_Button("123456", "menu", {"Status": "/status"}) is False

    assert user_repository.F_Add_User("1001", "TraderOne", p_user_type=False, p_user_active=True) is True
    assert user_repository.F_Add_User("1002", "AdminOne", p_user_type=True, p_user_active=True) is True
    assert user_repository.F_Add_User("1001", "Duplicate", p_user_type=False, p_user_active=True) is False

    user = user_repository.F_Get_User("1001")
    assert user is not None
    assert user["user_name"] == "TraderOne"

    admins = user_repository.F_Get_Admin_Users()
    assert "1002" in admins
    assert "1001" not in admins

    assert user_repository.F_Update_User("1001", p_user_active=False) is True
    updated = user_repository.F_Get_User("1001")
    assert updated is not None and updated["user_active"] is False

    assert len(user_repository.F_Get_All_Users()) == 2
    assert user_repository.F_Del_User("1001") is True
    assert user_repository.F_Del_User("1002") is True


async def test_websocket_stream_manager_loopback() -> None:
    received_ops: List[Dict[str, Any]] = []
    ping_seen = asyncio.Event()
    subscribe_seen = asyncio.Event()

    async def ws_handler(websocket: Any) -> None:
        async for raw in websocket:
            msg = json.loads(raw)
            received_ops.append(msg)
            if msg.get("op") == "subscribe":
                subscribe_seen.set()
                await websocket.send(
                    json.dumps(
                        {
                            "topic": "tickers.BTCUSDT",
                            "type": "snapshot",
                            "data": {"symbol": "BTCUSDT", "lastPrice": "95000.0"},
                        }
                    )
                )
            elif msg.get("op") == "ping":
                ping_seen.set()
                await websocket.send(json.dumps({"op": "pong", "success": True}))

    async with serve(ws_handler, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
        manager = BybitPublicStreamManager(
            topics=["tickers.BTCUSDT"],
            base_ws_url=f"ws://127.0.0.1:{port}",
            heartbeat_interval=0.05,
            reconnect_delay=0.1,
        )
        await manager.start()
        try:
            await asyncio.wait_for(subscribe_seen.wait(), timeout=3.0)
            await asyncio.wait_for(ping_seen.wait(), timeout=3.0)
            # Allow message_queue / receive_loop to process the ticker and pong frames
            for _ in range(40):
                if manager.get_status()["messages_received"] >= 1:
                    break
                await asyncio.sleep(0.02)

            status = manager.get_status()
            assert status["connected"] is True
            assert status["pings_sent"] >= 1
            assert status["messages_received"] >= 1
            assert any(op.get("op") == "subscribe" and op.get("args") == ["tickers.BTCUSDT"] for op in received_ops)
            assert any(op.get("op") == "ping" for op in received_ops)
        finally:
            await manager.stop()

        assert manager.get_status()["connected"] is False
