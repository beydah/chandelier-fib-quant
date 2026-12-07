"""Tests for symbol v3 profiles, backtester/scanner integration, router EventBus hooks, and reconciler."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any, Dict, List, Optional

import pytest

from bybit_scanner.core import database as db
from bybit_scanner.core.events import get_event_bus, reset_event_bus
from bybit_scanner.domain.schemas import FlattenPositionsRequest, OrderExecutionRequest
from bybit_scanner.execution import (
    MultiExchangeOrderRouter,
    OrderReconciliationService,
    get_reconciliation_service,
    reset_reconciliation_service,
)
from bybit_scanner.market import bybit_client, scanner_service
from bybit_scanner.strategy import (
    SymbolV3Profile,
    backtester,
    list_v3_profiles,
    reset_v3_profile,
    resolve_symbol_v3_profile,
    upsert_v3_profile,
)
from tests.test_strategy_mtf_and_walkforward import build_v2_long_series


@pytest.fixture(autouse=True)
def reset_bus_and_reconciler(monkeypatch: pytest.MonkeyPatch):
    """Ensure clean EventBus and OrderReconciliationService singleton per test."""
    monkeypatch.delenv("BYBIT_RECONCILIATION_INTERVAL_SECONDS", raising=False)
    reset_event_bus()
    reset_reconciliation_service()
    yield
    reset_reconciliation_service()
    reset_event_bus()


def test_v3_profiles_defaults_normalization_and_sqlite_crud(isolated_runtime_state: Path) -> None:
    db_path = str(isolated_runtime_state)

    btc = resolve_symbol_v3_profile("BTC/USDT:USDT", db_path=db_path)
    assert isinstance(btc, SymbolV3Profile)
    assert btc.symbol == "BTCUSDT"
    assert btc.chandelier_atr_mult == 3.8
    assert btc.breakeven_r == 1.2
    assert btc.trailing_entry_offset_pct == 0.003
    assert btc["symbol"] == "BTCUSDT"
    assert dict(btc)["chandelier_atr_mult"] == 3.8

    eth = resolve_symbol_v3_profile("ethusdt", db_path=db_path)
    assert eth.symbol == "ETHUSDT"
    assert eth.chandelier_atr_mult == 2.5
    assert eth.breakeven_r == 1.5
    assert eth.trailing_entry_offset_pct == 0.002

    sol = resolve_symbol_v3_profile("sol/usdt:usdt", db_path=db_path)
    assert sol.symbol == "SOLUSDT"
    assert sol.chandelier_atr_mult == 3.2
    assert sol.breakeven_r == 1.2
    assert sol.trailing_entry_offset_pct == 0.005

    fallback = resolve_symbol_v3_profile("XRPUSDT", db_path=db_path)
    assert fallback.symbol == "XRPUSDT"
    assert fallback.chandelier_atr_mult == 3.0
    assert fallback.breakeven_r == 1.25
    assert fallback.trailing_entry_offset_pct == 0.003
    assert fallback.source == "default"

    profiles = list_v3_profiles(db_path=db_path)
    symbols = [p.symbol for p in profiles]
    assert {"BTCUSDT", "ETHUSDT", "SOLUSDT", "DEFAULT"}.issubset(set(symbols))

    # Persist custom overrides in SQLite
    updated_btc = upsert_v3_profile(
        "btc/usdt:usdt",
        chandelier_atr_mult=4.1,
        breakeven_r=1.35,
        trailing_entry_offset_pct=0.004,
        db_path=db_path,
    )
    assert updated_btc.symbol == "BTCUSDT"
    assert updated_btc.chandelier_atr_mult == 4.1
    assert updated_btc.source == "sqlite"

    reloaded_btc = resolve_symbol_v3_profile("BTCUSDT", db_path=db_path)
    assert reloaded_btc.chandelier_atr_mult == 4.1
    assert reloaded_btc.breakeven_r == 1.35
    assert reloaded_btc.trailing_entry_offset_pct == 0.004

    upsert_v3_profile("avaxusdt", 2.9, 1.4, 0.0025, db_path=db_path)
    all_symbols = [p.symbol for p in list_v3_profiles(db_path=db_path)]
    assert "AVAXUSDT" in all_symbols

    # Reset BTCUSDT back to preset winner
    reverted = reset_v3_profile("btcusdt", db_path=db_path)
    assert reverted.symbol == "BTCUSDT"
    assert reverted.chandelier_atr_mult == 3.8
    assert reverted.breakeven_r == 1.2
    assert reverted.trailing_entry_offset_pct == 0.003
    assert reverted.source == "default"

    with pytest.raises(ValueError):
        upsert_v3_profile(
            "BTCUSDT",
            chandelier_atr_mult=0.0,
            breakeven_r=1.2,
            trailing_entry_offset_pct=0.003,
            db_path=db_path,
        )


def test_backtester_run_backtest_use_symbol_profile_toggle(isolated_runtime_state: Path) -> None:
    db_path = str(isolated_runtime_state)
    candles = backtester.generate_synthetic_bybit_candles(count=260, seed=42)

    # Default use_symbol_profile=False preserves existing v3 behavior
    default_bt = backtester.run_backtest(
        candles=candles,
        zigzag_period=5,
        strategy_version="v3",
        symbol="BTCUSDT",
    )
    assert default_bt["use_symbol_profile"] is False
    assert default_bt["chandelier_atr_mult"] == 3.2
    assert default_bt["breakeven_r"] == 1.5
    assert default_bt["trailing_entry_offset_pct"] == 0.003
    assert "v3_profile" not in default_bt

    # use_symbol_profile=True resolves symbol winners
    btc_bt = backtester.run_backtest(
        candles=candles,
        zigzag_period=5,
        strategy_version="v3",
        symbol="BTCUSDT",
        use_symbol_profile=True,
        db_path=db_path,
    )
    assert btc_bt["use_symbol_profile"] is True
    assert btc_bt["chandelier_atr_mult"] == 3.8
    assert btc_bt["breakeven_r"] == 1.2
    assert btc_bt["trailing_entry_offset_pct"] == 0.003
    assert btc_bt["v3_profile"]["symbol"] == "BTCUSDT"

    eth_bt = backtester.run_backtest(
        candles=candles,
        zigzag_period=5,
        strategy_version="v3",
        symbol="ETH/USDT:USDT",
        use_symbol_profile=True,
        db_path=db_path,
    )
    assert eth_bt["chandelier_atr_mult"] == 2.5
    assert eth_bt["breakeven_r"] == 1.5
    assert eth_bt["trailing_entry_offset_pct"] == 0.002

    sol_bt = backtester.run_backtest(
        candles=candles,
        zigzag_period=5,
        strategy_version="v3",
        symbol="SOLUSDT",
        use_symbol_profile=True,
        db_path=db_path,
    )
    assert sol_bt["chandelier_atr_mult"] == 3.2
    assert sol_bt["breakeven_r"] == 1.2
    assert sol_bt["trailing_entry_offset_pct"] == 0.005

    # Custom DB override is picked up when use_symbol_profile=True
    upsert_v3_profile("ETHUSDT", 2.75, 1.3, 0.0045, db_path=db_path)
    eth_custom = backtester.run_backtest(
        candles=candles,
        zigzag_period=5,
        strategy_version="v3",
        symbol="ETHUSDT",
        use_symbol_profile=True,
        db_path=db_path,
    )
    assert eth_custom["chandelier_atr_mult"] == 2.75
    assert eth_custom["breakeven_r"] == 1.3
    assert eth_custom["trailing_entry_offset_pct"] == 0.0045


def test_scanner_service_applies_v3_profile_and_attaches_metadata(
    isolated_runtime_state: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    closes, highs, lows = build_v2_long_series()
    ltf_payload = {
        "timestamps": [1_700_000_000_000 + i * 900_000 for i in range(len(closes))],
        "opens": list(closes),
        "highs": highs,
        "lows": lows,
        "closes": closes,
        "volumes": [1000.0] * len(closes),
    }

    # Build a strongly bullish 4H regime series so the v3 macro regime gate passes.
    bull_closes = [100.0 + i * 1.4 for i in range(65)]
    macro_payload = {
        "timestamps": [1_700_000_000_000 + i * 14_400_000 for i in range(len(bull_closes))],
        "opens": [c - 0.3 for c in bull_closes],
        "highs": [c + 1.2 for c in bull_closes],
        "lows": [c - 0.8 for c in bull_closes],
        "closes": bull_closes,
        "volumes": [5000.0] * len(bull_closes),
    }
    monkeypatch.setattr(bybit_client, "fetch_klines", lambda _sym, _period, limit=300: macro_payload)

    eth_signals = scanner_service.scan_single_symbol(
        symbol="ETHUSDT",
        period="15",
        zigzag_period=2,
        strategy_version="v3",
        mtf_enabled=False,
        macro_regime_enabled=True,
        klines_override=ltf_payload,
        notify=False,
        save_to_db=False,
        cooldown_seconds=0,
    )
    assert len(eth_signals) == 1
    sig = eth_signals[0]
    assert sig["trailing_entry_offset_pct"] == 0.002
    assert sig["v3_profile"]["symbol"] == "ETHUSDT"
    assert sig["v3_profile"]["chandelier_atr_mult"] == 2.5
    assert sig["v3_profile"]["breakeven_r"] == 1.5
    assert sig["v3_profile"]["trailing_entry_offset_pct"] == 0.002

    # Verify EventBus signal_emitted carries v3_profile metadata
    emitted_events = get_event_bus().recent_events(event_type="signal_emitted")
    assert len(emitted_events) == 1
    assert emitted_events[0]["data"]["v3_profile"]["symbol"] == "ETHUSDT"

    # Override ETHUSDT offset and re-scan
    upsert_v3_profile("ETHUSDT", 2.6, 1.4, 0.006, db_path=str(isolated_runtime_state))
    eth_custom_signals = scanner_service.scan_single_symbol(
        symbol="ETHUSDT",
        period="15",
        zigzag_period=2,
        strategy_version="v3",
        mtf_enabled=False,
        macro_regime_enabled=True,
        klines_override=ltf_payload,
        notify=False,
        save_to_db=False,
        cooldown_seconds=0,
    )
    assert len(eth_custom_signals) == 1
    assert eth_custom_signals[0]["trailing_entry_offset_pct"] == 0.006
    assert eth_custom_signals[0]["v3_profile"]["chandelier_atr_mult"] == 2.6
    assert eth_custom_signals[0]["v3_profile"]["source"] == "sqlite"


class _ReconcileFakeCcxtClient:
    """Async CCXT client double supporting order execution and remote state inspection."""

    def __init__(
        self,
        *,
        order_status: str = "closed",
        open_orders: Optional[List[Dict[str, Any]]] = None,
        closed_orders: Optional[List[Dict[str, Any]]] = None,
        positions: Optional[List[Dict[str, Any]]] = None,
        balances: Optional[Dict[str, Any]] = None,
    ) -> None:
        self.order_status = order_status
        self._open_orders = list(open_orders or [])
        self._closed_orders = list(closed_orders or [])
        self._positions = list(positions or [])
        self._balances = dict(balances or {"free": {"USDT": 1000.0}})
        self.closed = False

    async def load_markets(self) -> Dict[str, Any]:
        return {}

    async def fetch_ticker(self, symbol: str) -> Dict[str, Any]:
        return {"symbol": symbol, "last": 95_000.0}

    def amount_to_precision(self, _symbol: str, value: float) -> str:
        return f"{value:.4f}"

    def price_to_precision(self, _symbol: str, value: float) -> str:
        return f"{value:.2f}"

    async def create_order(
        self,
        symbol: str,
        order_type: str,
        side: str,
        amount: float,
        price: Any = None,
        params: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        return {
            "id": f"ex-{order_type}-1",
            "status": self.order_status,
            "average": float(price) if price is not None else 95_000.0,
            "filled": float(amount) if self.order_status in ("closed", "filled") else 0.0,
        }

    async def fetch_open_orders(self, _symbol: Optional[str] = None) -> List[Dict[str, Any]]:
        return list(self._open_orders)

    async def fetch_closed_orders(self, _symbol: Optional[str] = None) -> List[Dict[str, Any]]:
        return list(self._closed_orders)

    async def fetch_positions(self, _symbols: Optional[List[str]] = None) -> List[Dict[str, Any]]:
        return list(self._positions)

    async def fetch_balance(self) -> Dict[str, Any]:
        return dict(self._balances)

    async def close(self) -> None:
        self.closed = True


async def test_router_event_bus_hooks_and_fetch_remote_state(
    isolated_runtime_state: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db_path = str(isolated_runtime_state)
    bus = get_event_bus()

    # 1. Paper order emits order_filled; replay emits nothing; flatten emits positions_flattened
    paper_router = MultiExchangeOrderRouter(db_path=db_path)
    req = OrderExecutionRequest(
        symbol="BTCUSDT",
        direction="LONG",
        exchange="bybit",
        market_type="swap",
        order_type="market",
        notional_usd=400.0,
        entry_price=95_000.0,
        client_order_id="cid-hook-paper-1",
    )
    await paper_router.execute_order(req)
    await paper_router.execute_order(req)  # idempotent replay
    assert len(bus.recent_events(event_type="order_filled")) == 1

    closed = await paper_router.flatten_positions(
        FlattenPositionsRequest(exchange="bybit", symbol="BTCUSDT", exit_price=95_500.0)
    )
    assert len(closed) == 1
    flat_events = bus.recent_events(event_type="positions_flattened")
    assert len(flat_events) == 1
    assert flat_events[0]["data"]["closed_count"] == 1
    assert flat_events[0]["data"]["mode"] == "paper"

    # 2. Unconfigured exchange fetch_remote_state returns configured=False without error
    unconfigured = await paper_router.fetch_remote_state("bybit", "swap", ["BTCUSDT"])
    assert unconfigured["configured"] is False
    assert unconfigured["open_orders"] == []
    assert unconfigured["positions"] == []

    # 3. Live order_submitted (open limit) & order_filled (closed market) + configured fetch_remote_state
    monkeypatch.setenv("EXECUTION_MODE", "live")
    monkeypatch.setenv("LIVE_TRADING_CONFIRMED", "true")
    monkeypatch.setenv("BYBIT_MAIN_API_KEY", "k-test")
    monkeypatch.setenv("BYBIT_MAIN_SECRET_KEY", "s-test")

    status_queue = ["open", "closed"]
    created: List[_ReconcileFakeCcxtClient] = []

    def factory(_ccxt_id: str, _mkt: str, _cfg: Dict[str, Any]) -> _ReconcileFakeCcxtClient:
        next_status = status_queue.pop(0) if status_queue else "closed"
        client = _ReconcileFakeCcxtClient(
            order_status=next_status,
            open_orders=[{"id": "remote-open-1", "symbol": "BTC/USDT:USDT", "status": "open"}],
            closed_orders=[{"id": "remote-closed-1", "symbol": "BTC/USDT:USDT", "status": "closed"}],
            positions=[{"symbol": "BTC/USDT:USDT", "side": "long", "contracts": 0.01, "entryPrice": 95_000.0}],
        )
        created.append(client)
        return client

    live_router = MultiExchangeOrderRouter(exchange_factory=factory, db_path=db_path)

    await live_router.execute_order(
        OrderExecutionRequest(
            symbol="BTCUSDT",
            direction="LONG",
            exchange="bybit",
            market_type="swap",
            order_type="limit",
            notional_usd=300.0,
            entry_price=94_000.0,
            client_order_id="cid-hook-live-limit",
            mode="live",
        )
    )
    assert len(bus.recent_events(event_type="order_submitted")) == 1

    await live_router.execute_order(
        OrderExecutionRequest(
            symbol="ETHUSDT",
            direction="LONG",
            exchange="bybit",
            market_type="swap",
            order_type="market",
            notional_usd=300.0,
            entry_price=3_200.0,
            client_order_id="cid-hook-live-mkt",
            mode="live",
        )
    )
    assert len(bus.recent_events(event_type="order_filled")) == 2

    remote = await live_router.fetch_remote_state("bybit", "swap", ["BTCUSDT"])
    assert remote["configured"] is True
    assert len(remote["open_orders"]) == 1
    assert len(remote["closed_orders"]) == 1
    assert len(remote["positions"]) == 1
    assert created[-1].closed is True


async def test_reconciler_paper_mode_detects_matched_orphan_and_drift(
    isolated_runtime_state: Path,
) -> None:
    db_path = str(isolated_runtime_state)
    router = MultiExchangeOrderRouter(db_path=db_path)

    # 1. Valid executed paper order + position (MATCHED)
    await router.execute_order(
        OrderExecutionRequest(
            symbol="BTCUSDT",
            direction="LONG",
            exchange="bybit",
            market_type="swap",
            notional_usd=500.0,
            entry_price=100_000.0,
            client_order_id="cid-paper-matched",
        )
    )

    # 2. Orphan open paper order -> ORPHAN_CANCELED
    db.save_or_update_order(
        client_order_id="cid-paper-orphan",
        exchange="bybit",
        symbol="SOLUSDT",
        direction="LONG",
        side="buy",
        quantity=2.0,
        status="open",
        market_type="swap",
        mode="paper",
        order_type="limit",
        entry_price=150.0,
        db_path=db_path,
    )

    # 3. Drifted paper position notional + zero-qty drifted position -> DRIFT_HEALED
    db.upsert_execution_position(
        position_key="paper:bybit:swap:ETHUSDT:LONG",
        exchange="bybit",
        symbol="ETHUSDT",
        direction="LONG",
        quantity=1.5,
        entry_price=3_000.0,
        notional_usd=999.0,  # wrong, expected 4500.0
        market_type="swap",
        mode="paper",
        status="OPEN",
        db_path=db_path,
    )
    db.upsert_execution_position(
        position_key="paper:bybit:swap:ADAUSDT:LONG",
        exchange="bybit",
        symbol="ADAUSDT",
        direction="LONG",
        quantity=0.0,
        entry_price=0.5,
        notional_usd=0.0,
        market_type="swap",
        mode="paper",
        status="OPEN",
        db_path=db_path,
    )

    svc = OrderReconciliationService(router=router, interval_seconds=1.0, db_path=db_path)
    assert svc.interval_seconds == 5.0  # enforced minimum

    summary = await svc.reconcile_once(mode="paper")
    assert summary["mode"] == "paper"
    assert summary["matched"] == 1
    assert summary["orphan_canceled"] == 1
    assert summary["drift_healed"] == 2

    orphan_row = db.get_order_by_client_id("cid-paper-orphan", db_path=db_path)
    assert orphan_row is not None and orphan_row["status"] == "canceled"

    eth_open = db.list_execution_positions(status="OPEN", symbol="ETHUSDT", mode="paper", db_path=db_path)
    assert len(eth_open) == 1
    assert eth_open[0]["notional_usd"] == pytest.approx(4500.0, rel=1e-6)

    ada_open = db.list_execution_positions(status="OPEN", symbol="ADAUSDT", mode="paper", db_path=db_path)
    assert ada_open == []

    events = get_event_bus().recent_events(event_type="reconciliation_completed")
    assert len(events) == 1
    assert events[0]["data"]["orphan_canceled"] == 1
    assert events[0]["data"]["drift_healed"] == 2


async def test_reconciler_live_mode_and_unconfigured_handling(
    isolated_runtime_state: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db_path = str(isolated_runtime_state)

    # 1. Unconfigured live mode never throws and records skipped_unconfigured
    unconfigured_svc = get_reconciliation_service(db_path=db_path)
    skip_summary = await unconfigured_svc.reconcile_once(exchange_id="bybit", mode="live")
    assert skip_summary["skipped_unconfigured"] == 1
    assert "bybit" in skip_summary["skipped_exchanges"]
    assert skip_summary["errors"] == []

    # 2. Seed local live orders & positions to exercise EXTERNAL_FILL, ORPHAN_CANCELED, DRIFT_HEALED, MATCHED
    db.save_or_update_order(
        client_order_id="cid-live-ext-fill",
        exchange_order_id="ex-101",
        exchange="bybit",
        symbol="BTCUSDT",
        direction="LONG",
        side="buy",
        quantity=0.01,
        status="open",
        market_type="swap",
        mode="live",
        order_type="limit",
        entry_price=94_000.0,
        db_path=db_path,
    )
    db.save_or_update_order(
        client_order_id="cid-live-orphan",
        exchange_order_id="ex-102",
        exchange="bybit",
        symbol="SOLUSDT",
        direction="LONG",
        side="buy",
        quantity=1.0,
        status="open",
        market_type="swap",
        mode="live",
        order_type="limit",
        entry_price=150.0,
        db_path=db_path,
    )
    # Drifted quantity (local 0.5 vs remote 0.25)
    db.upsert_execution_position(
        position_key="live:bybit:swap:ETHUSDT:LONG",
        exchange="bybit",
        symbol="ETHUSDT",
        direction="LONG",
        quantity=0.5,
        entry_price=3_000.0,
        notional_usd=1_500.0,
        market_type="swap",
        mode="live",
        status="OPEN",
        db_path=db_path,
    )
    # Matched position (local 10.0 vs remote 10.0)
    db.upsert_execution_position(
        position_key="live:bybit:swap:XRPUSDT:LONG",
        exchange="bybit",
        symbol="XRPUSDT",
        direction="LONG",
        quantity=10.0,
        entry_price=2.0,
        notional_usd=20.0,
        market_type="swap",
        mode="live",
        status="OPEN",
        db_path=db_path,
    )

    router = MultiExchangeOrderRouter(db_path=db_path)

    async def fake_fetch_remote_state(
        exchange_id: str,
        market_type: str = "swap",
        symbols: Any = None,
    ) -> Dict[str, Any]:
        return {
            "exchange": exchange_id,
            "market_type": market_type,
            "configured": True,
            "open_orders": [],
            "closed_orders": [
                {
                    "id": "ex-101",
                    "clientOrderId": "cid-live-ext-fill",
                    "symbol": "BTC/USDT:USDT",
                    "status": "closed",
                    "side": "buy",
                    "average": 94_100.0,
                    "filled": 0.01,
                }
            ],
            "positions": [
                {
                    "symbol": "BTC/USDT:USDT",
                    "side": "long",
                    "contracts": 0.01,
                    "entryPrice": 94_100.0,
                },
                {
                    "symbol": "ETH/USDT:USDT",
                    "side": "long",
                    "contracts": 0.25,
                    "entryPrice": 3_050.0,
                },
                {
                    "symbol": "XRP/USDT:USDT",
                    "side": "long",
                    "contracts": 10.0,
                    "entryPrice": 2.0,
                },
            ],
            "balances": {},
        }

    monkeypatch.setattr(router, "fetch_remote_state", fake_fetch_remote_state)
    monkeypatch.setenv("BYBIT_RECONCILIATION_INTERVAL_SECONDS", "12.5")

    svc = get_reconciliation_service(router=router, db_path=db_path)
    assert svc.interval_seconds == 12.5

    live_summary = await svc.reconcile_once(exchange_id="bybit", mode="live")
    assert live_summary["external_fills"] == 1
    assert live_summary["orphan_canceled"] == 1
    assert live_summary["drift_healed"] == 1
    assert live_summary["matched"] == 1

    ext_order = db.get_order_by_client_id("cid-live-ext-fill", db_path=db_path)
    assert ext_order is not None
    assert ext_order["status"] == "filled"
    assert ext_order["executed_price"] == pytest.approx(94_100.0)

    orphan_order = db.get_order_by_client_id("cid-live-orphan", db_path=db_path)
    assert orphan_order is not None
    assert orphan_order["status"] == "canceled"

    btc_pos = db.list_execution_positions(status="OPEN", symbol="BTCUSDT", mode="live", db_path=db_path)
    assert len(btc_pos) == 1
    assert btc_pos[0]["quantity"] == pytest.approx(0.01)

    eth_pos = db.list_execution_positions(status="OPEN", symbol="ETHUSDT", mode="live", db_path=db_path)
    assert len(eth_pos) == 1
    assert eth_pos[0]["quantity"] == pytest.approx(0.25)
    assert eth_pos[0]["entry_price"] == pytest.approx(3_050.0)


async def test_reconciler_background_loop_lifecycle(isolated_runtime_state: Path) -> None:
    svc = OrderReconciliationService(interval_seconds=5.0, db_path=str(isolated_runtime_state))
    started = svc.start_background_loop()
    assert started["running"] is True
    assert started["interval_seconds"] == 5.0

    # Wait briefly for the first pass to run on the event loop
    for _ in range(20):
        status = svc.get_status()
        if status["total_runs"] >= 1:
            break
        await asyncio.sleep(0.05)

    assert svc.get_status()["total_runs"] >= 1

    stopped = svc.stop_background_loop()
    assert stopped["running"] is False
