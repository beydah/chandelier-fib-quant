"""Tests for SQLite WAL concurrency, KV allowlist, single-call scanner, Telegram safety, and WS confirm=true."""

import asyncio
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
from typing import Any, Dict, List
from unittest.mock import MagicMock

import pytest
from websockets.asyncio.server import serve

from bybit_scanner.core import database as db
from bybit_scanner.core import logging_utils
from bybit_scanner.integrations import telegram_notifier
from bybit_scanner.market import bybit_client, scanner_service
from bybit_scanner.market.stream_manager import BybitPublicStreamManager
from tests.test_strategy_mtf_and_walkforward import build_long_hh_lh_hh_series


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
            assert logging_utils.add_log("transaction", f"Worker{worker_id}", f"seq={seq}")
        return 10

    with ThreadPoolExecutor(max_workers=8) as pool:
        futures = [pool.submit(worker, idx) for idx in range(8)]
        counts = [f.result(timeout=15) for f in futures]

    assert sum(counts) == 80
    recent = db.get_recent_signals(limit=200)
    assert len(recent) == 80


def test_fetch_klines_and_scan_single_symbol_make_single_http_call(monkeypatch: pytest.MonkeyPatch) -> None:
    closes, highs, lows = build_long_hh_lh_hh_series()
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
    monkeypatch.setattr(bybit_client, "_get_session", lambda: mock_session)

    klines = bybit_client.fetch_klines("BTCUSDT", "15", limit=300)
    assert klines is not None
    assert mock_session.get_kline.call_count == 1
    assert klines["timestamps"][0] < klines["timestamps"][-1]
    assert klines["closes"] == closes

    mock_session.get_kline.reset_mock()
    emitted = scanner_service.scan_single_symbol(
        symbol="BTCUSDT",
        period="15",
        zigzag_period=2,
        strategy_version="v1",
        mtf_enabled=False,
        volume=1_000_000.0,
        notify=False,
        save_to_db=False,
        cooldown_seconds=300,
    )
    assert mock_session.get_kline.call_count == 1
    assert len(emitted) == 1
    assert emitted[0]["direction"] == "LONG"


def test_fetch_historical_klines_pagination_and_dedup(monkeypatch: pytest.MonkeyPatch) -> None:
    page_calls: List[int] = []

    def fake_get_kline(**kwargs: Any) -> Dict[str, Any]:
        end_ts = int(kwargs["end"])
        page_calls.append(end_ts)
        if len(page_calls) == 1:
            # Newest page (ts 4000, 3000, 2000)
            rows = [
                ["4000", "104", "105", "103", "104", "10"],
                ["3000", "103", "104", "102", "103", "10"],
                ["2000", "102", "103", "101", "102", "10"],
            ]
        elif len(page_calls) == 2:
            # Older page overlapping at ts=2000 plus ts=1000
            rows = [
                ["2000", "102", "103", "101", "102", "10"],
                ["1000", "101", "102", "100", "101", "10"],
            ]
        else:
            rows = []
        return {"retCode": 0, "result": {"list": rows}}

    mock_session = MagicMock()
    mock_session.get_kline.side_effect = fake_get_kline
    monkeypatch.setattr(bybit_client, "_get_session", lambda: mock_session)

    hist = bybit_client.fetch_historical_klines("BTCUSDT", "15", start_ms=1000, end_ms=4000, max_pages=5)
    assert hist["timestamps"] == [1000, 2000, 3000, 4000]
    assert hist["closes"] == [101.0, 102.0, 103.0, 104.0]


def test_signal_cooldown_deduplication(monkeypatch: pytest.MonkeyPatch) -> None:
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

    first = scanner_service.scan_single_symbol(
        symbol="ETHUSDT",
        period="15",
        zigzag_period=2,
        strategy_version="v1",
        mtf_enabled=False,
        volume=2_000_000.0,
        notify=False,
        save_to_db=True,
        cooldown_seconds=300,
    )
    second = scanner_service.scan_single_symbol(
        symbol="ETHUSDT",
        period="15",
        zigzag_period=2,
        strategy_version="v1",
        mtf_enabled=False,
        volume=2_000_000.0,
        notify=False,
        save_to_db=True,
        cooldown_seconds=300,
    )

    assert len(first) == 1
    assert len(second) == 0

    scanner_service.clear_signal_cooldowns()
    third = scanner_service.scan_single_symbol(
        symbol="ETHUSDT",
        period="15",
        zigzag_period=2,
        strategy_version="v1",
        mtf_enabled=False,
        volume=2_000_000.0,
        notify=False,
        save_to_db=True,
        cooldown_seconds=300,
    )
    assert len(third) == 1
    assert len(db.get_recent_signals(limit=10, symbol="ETHUSDT")) == 2


def test_keyless_telegram_and_user_repository_safety() -> None:
    assert telegram_notifier.start_bot() is False
    assert telegram_notifier.send_message("123456", "test alert") is False
    assert telegram_notifier.send_button("123456", "menu", {"Status": "/status"}) is False

    assert telegram_notifier.add_user("1001", "TraderOne", user_type=False, user_active=True) is True
    assert telegram_notifier.add_user("1002", "AdminOne", user_type=True, user_active=True) is True
    assert telegram_notifier.add_user("1001", "Duplicate", user_type=False, user_active=True) is False

    user = telegram_notifier.get_user("1001")
    assert user is not None
    assert user["user_name"] == "TraderOne"

    admins = telegram_notifier.get_admin_users()
    assert "1002" in admins
    assert "1001" not in admins

    assert telegram_notifier.update_user("1001", user_active=False) is True
    updated = telegram_notifier.get_user("1001")
    assert updated is not None and updated["user_active"] is False

    assert len(telegram_notifier.get_all_users()) == 2
    assert telegram_notifier.delete_user("1001") is True
    assert telegram_notifier.delete_user("1002") is True


async def test_websocket_stream_manager_loopback_and_confirmed_kline() -> None:
    received_ops: List[Dict[str, Any]] = []
    ping_seen = asyncio.Event()
    subscribe_seen = asyncio.Event()

    async def ws_handler(websocket: Any) -> None:
        async for raw in websocket:
            msg = json.loads(raw)
            received_ops.append(msg)
            if msg.get("op") == "subscribe":
                subscribe_seen.set()
                # Unconfirmed bar must update rolling state but NOT enqueue confirmed event
                await websocket.send(
                    json.dumps(
                        {
                            "topic": "kline.15.BTCUSDT",
                            "data": [
                                {
                                    "start": 1_700_000_000_000,
                                    "open": "94900",
                                    "high": "95100",
                                    "low": "94800",
                                    "close": "95000",
                                    "volume": "120.5",
                                    "confirm": False,
                                }
                            ],
                        }
                    )
                )
                # Confirmed bar must increment confirmed_bars_received and enqueue event
                await websocket.send(
                    json.dumps(
                        {
                            "topic": "kline.15.BTCUSDT",
                            "data": [
                                {
                                    "start": 1_700_000_900_000,
                                    "open": "95000",
                                    "high": "95300",
                                    "low": "94950",
                                    "close": "95250",
                                    "volume": "240.0",
                                    "confirm": True,
                                }
                            ],
                        }
                    )
                )
            elif msg.get("op") == "ping":
                ping_seen.set()
                await websocket.send(json.dumps({"op": "pong", "success": True}))

    async with serve(ws_handler, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
        manager = BybitPublicStreamManager(
            topics=["kline.15.BTCUSDT"],
            base_ws_url=f"ws://127.0.0.1:{port}",
            heartbeat_interval=0.05,
            reconnect_delay=0.1,
        )
        await manager.start()
        try:
            await asyncio.wait_for(subscribe_seen.wait(), timeout=3.0)
            await asyncio.wait_for(ping_seen.wait(), timeout=3.0)
            for _ in range(40):
                if manager.get_status()["confirmed_bars_received"] >= 1:
                    break
                await asyncio.sleep(0.02)

            status = manager.get_status()
            assert status["connected"] is True
            assert status["pings_sent"] >= 1
            assert status["messages_received"] >= 2
            assert status["confirmed_bars_received"] == 1
            assert status["queue_depth"] == 1
            assert any(op.get("op") == "subscribe" and op.get("args") == ["kline.15.BTCUSDT"] for op in received_ops)
            assert any(op.get("op") == "ping" for op in received_ops)

            event = manager.confirmed_kline_queue.get_nowait()
            assert event["symbol"] == "BTCUSDT"
            assert event["interval"] == "15"
            assert event["confirm"] is True
            manager.confirmed_kline_queue.task_done()
        finally:
            await manager.stop()

        assert manager.get_status()["connected"] is False


async def test_websocket_warmup_kline_buffers_and_unconfirmed_drop() -> None:
    sample_klines = {
        "timestamps": [1_700_000_000_000 + i * 900_000 for i in range(120)],
        "opens": [100.0 + i * 0.1 for i in range(120)],
        "highs": [101.0 + i * 0.1 for i in range(120)],
        "lows": [99.0 + i * 0.1 for i in range(120)],
        "closes": [100.5 + i * 0.1 for i in range(120)],
        "volumes": [500.0] * 120,
    }
    fetch_calls: List[tuple[str, str, int]] = []

    def fake_fetcher(symbol: str, interval: str, limit: int = 250) -> Dict[str, List[Any]]:
        fetch_calls.append((symbol, interval, limit))
        return sample_klines

    manager = BybitPublicStreamManager(
        topics=["kline.15.BTCUSDT", "kline.60.BTCUSDT", "tickers.BTCUSDT"],
        warmup_enabled=True,
        warmup_bars=250,
        kline_fetcher=fake_fetcher,
    )

    warmed = await manager.warmup_kline_buffers()
    assert warmed == {"kline.15.BTCUSDT": 119, "kline.60.BTCUSDT": 119}
    assert len(fetch_calls) == 2

    cached_15m = manager.get_cached_klines("BTCUSDT", "15", min_bars=60)
    assert cached_15m is not None
    assert len(cached_15m["closes"]) == 119  # Dropped trailing unconfirmed REST bar

    status = manager.get_status()
    assert status["warmed_topics_count"] == 2
    assert status["warmed_bars_total"] == 238

    # Second warmup call for already-cached topics must skip redundant REST calls
    second = await manager.warmup_kline_buffers()
    assert second == {}
    assert len(fetch_calls) == 2
