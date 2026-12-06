"""Tests for CCXT multi-exchange execution router, RiskGuard safety gates, and PaperLedger."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Tuple

import pytest

from bybit_scanner.core import database as db
from bybit_scanner.domain.schemas import FlattenPositionsRequest, OrderExecutionRequest
from bybit_scanner.execution import (
    FEATURED_EXCHANGE_PROFILES,
    MultiExchangeOrderRouter,
    RiskViolationError,
    list_featured_profiles,
    list_supported_ccxt_exchanges,
    normalize_compact_symbol,
    reset_execution_router,
    resolve_exchange_profile,
    to_ccxt_symbol,
)


def test_featured_profiles_and_ccxt_registry_discovery() -> None:
    featured = list_featured_profiles()
    assert len(featured) == 8
    assert set(FEATURED_EXCHANGE_PROFILES.keys()) == {
        "bybit",
        "binance",
        "okx",
        "bitget",
        "gate",
        "kucoin",
        "mexc",
        "hyperliquid",
    }

    supported = list_supported_ccxt_exchanges()
    assert len(supported) >= 100
    assert "bybit" in supported
    assert "kraken" in supported

    assert resolve_exchange_profile("binanceusdm").exchange == "binance"
    assert resolve_exchange_profile("binance").ccxt_id_for("swap") == "binanceusdm"
    assert resolve_exchange_profile("binance").ccxt_id_for("spot") == "binance"
    assert resolve_exchange_profile("kucoin").ccxt_id_for("swap") == "kucoinfutures"
    assert resolve_exchange_profile("okex").requires_password is True
    assert resolve_exchange_profile("hyperliquid").default_quote == "USDC"

    dynamic_kraken = resolve_exchange_profile("kraken")
    assert dynamic_kraken.featured is False
    assert dynamic_kraken.ccxt_id_for("spot") == "kraken"

    with pytest.raises(ValueError, match="Unsupported exchange"):
        resolve_exchange_profile("not_a_real_exchange_xyz")

    assert normalize_compact_symbol("btc/usdt:usdt") == "BTCUSDT"
    assert to_ccxt_symbol("BTCUSDT", market_type="swap") == "BTC/USDT:USDT"
    assert to_ccxt_symbol("BTCUSDT", market_type="spot") == "BTC/USDT"
    assert to_ccxt_symbol("ETHUSDC", market_type="swap", quote="USDC") == "ETH/USDC:USDC"


async def test_paper_bracket_lifecycle_and_idempotency(isolated_runtime_state: Path) -> None:
    router = MultiExchangeOrderRouter(db_path=str(isolated_runtime_state))
    req = OrderExecutionRequest(
        symbol="BTCUSDT",
        direction="LONG",
        exchange="bybit",
        market_type="swap",
        order_type="market",
        notional_usd=500.0,
        entry_price=95_000.0,
        stop_loss=93_000.0,
        take_profit=99_000.0,
        leverage=5,
        client_order_id="cid-paper-001",
    )

    first = await router.execute_order(req)
    assert first.mode == "paper"
    assert first.status == "filled"
    assert first.idempotent_replay is False
    assert first.sl_order_id is not None and first.sl_order_id.startswith("paper-sl-")
    assert first.tp_order_id is not None and first.tp_order_id.startswith("paper-tp-")
    assert first.ccxt_symbol == "BTC/USDT:USDT"

    replay = await router.execute_order(req)
    assert replay.idempotent_replay is True
    assert replay.exchange_order_id == first.exchange_order_id
    assert replay.sl_order_id == first.sl_order_id

    open_positions = db.list_execution_positions(status="OPEN", mode="paper", db_path=str(isolated_runtime_state))
    assert len(open_positions) == 1
    assert open_positions[0]["client_order_id"] == "cid-paper-001"

    partial_reduce = await router.execute_order(
        OrderExecutionRequest(
            symbol="BTCUSDT",
            direction="LONG",
            exchange="bybit",
            market_type="swap",
            order_type="market",
            quantity=first.quantity / 2.0,
            entry_price=96_000.0,
            client_order_id="cid-paper-reduce-half",
            reduce_only=True,
        )
    )
    assert partial_reduce.side == "sell"
    assert partial_reduce.status == "filled"

    remaining_open = db.list_execution_positions(status="OPEN", mode="paper", db_path=str(isolated_runtime_state))
    assert len(remaining_open) == 1
    assert remaining_open[0]["quantity"] == pytest.approx(first.quantity / 2.0, rel=1e-6)

    closed = await router.flatten_positions(
        FlattenPositionsRequest(exchange="bybit", symbol="BTCUSDT", exit_price=97_000.0)
    )
    assert len(closed) == 1
    assert closed[0]["status"] == "CLOSED"
    assert closed[0]["realized_pnl_usd"] > 0.0
    assert db.list_execution_positions(status="OPEN", mode="paper", db_path=str(isolated_runtime_state)) == []


async def test_risk_guard_live_gate_and_circuit_breakers(
    isolated_runtime_state: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    router = MultiExchangeOrderRouter(db_path=str(isolated_runtime_state))

    # 1. Live mode blocked when EXECUTION_MODE != live
    with pytest.raises(RiskViolationError, match="EXECUTION_MODE must be set to 'live'"):
        await router.execute_order(
            OrderExecutionRequest(
                symbol="BTCUSDT",
                direction="LONG",
                mode="live",
                notional_usd=200.0,
                entry_price=95_000.0,
            )
        )

    # 2. Live mode blocked when LIVE_TRADING_CONFIRMED != true
    monkeypatch.setenv("EXECUTION_MODE", "live")
    monkeypatch.setenv("LIVE_TRADING_CONFIRMED", "false")
    with pytest.raises(RiskViolationError, match="LIVE_TRADING_CONFIRMED must be set to true"):
        await router.execute_order(
            OrderExecutionRequest(
                symbol="BTCUSDT",
                direction="LONG",
                mode="live",
                notional_usd=200.0,
                entry_price=95_000.0,
            )
        )

    # 3. Live mode blocked when exchange credentials are missing
    monkeypatch.setenv("LIVE_TRADING_CONFIRMED", "true")
    with pytest.raises(RiskViolationError, match="missing API credentials"):
        await router.execute_order(
            OrderExecutionRequest(
                symbol="BTCUSDT",
                direction="LONG",
                mode="live",
                notional_usd=200.0,
                entry_price=95_000.0,
            )
        )

    # 4. Spot SHORT blocked & Notional cap enforced
    monkeypatch.setenv("EXECUTION_MODE", "paper")
    with pytest.raises(RiskViolationError, match="SHORT positions are blocked on spot markets"):
        await router.execute_order(
            OrderExecutionRequest(
                symbol="ETHUSDT",
                direction="SHORT",
                market_type="spot",
                notional_usd=200.0,
                entry_price=3_400.0,
            )
        )

    monkeypatch.setenv("MAX_NOTIONAL_USD", "300")
    with pytest.raises(RiskViolationError, match="exceeds max_notional_usd"):
        await router.execute_order(
            OrderExecutionRequest(
                symbol="BTCUSDT",
                direction="LONG",
                notional_usd=500.0,
                entry_price=95_000.0,
            )
        )

    # 5. Max open positions enforced
    monkeypatch.setenv("MAX_NOTIONAL_USD", "1000")
    monkeypatch.setenv("MAX_OPEN_POSITIONS", "1")
    await router.execute_order(
        OrderExecutionRequest(
            symbol="BTCUSDT",
            direction="LONG",
            notional_usd=250.0,
            entry_price=95_000.0,
            client_order_id="cid-pos-cap-1",
        )
    )
    with pytest.raises(RiskViolationError, match="Maximum open positions reached"):
        await router.execute_order(
            OrderExecutionRequest(
                symbol="ETHUSDT",
                direction="LONG",
                notional_usd=250.0,
                entry_price=3_400.0,
                client_order_id="cid-pos-cap-2",
            )
        )

    # 6. Daily loss circuit breaker tripped
    monkeypatch.setenv("MAX_OPEN_POSITIONS", "5")
    monkeypatch.setenv("MAX_DAILY_LOSS_USD", "100")
    await router.flatten_positions(FlattenPositionsRequest(symbol="BTCUSDT", exit_price=50_000.0))
    with pytest.raises(RiskViolationError, match="Daily loss circuit breaker tripped"):
        await router.execute_order(
            OrderExecutionRequest(
                symbol="SOLUSDT",
                direction="LONG",
                notional_usd=200.0,
                entry_price=200.0,
                client_order_id="cid-cb-blocked",
            )
        )


class _FakeCcxtClient:
    """Minimal async ccxt.async_support mock recording all order & lifecycle calls."""

    def __init__(
        self,
        *,
        market_type: str,
        supports_oco: bool = False,
        free_base: float = 1.0,
        ticker_price: float = 100.0,
    ) -> None:
        self.market_type = market_type
        self.has: Dict[str, Any] = {"createOCOOrder": supports_oco}
        self.free_base = free_base
        self.ticker_price = ticker_price
        self.closed = False
        self.leverage_calls: List[Tuple[int, str]] = []
        self.orders_created: List[Tuple[str, str, str, float, Any, Dict[str, Any]]] = []
        self.sandbox_enabled = False

    async def set_sandbox_mode(self, enabled: bool) -> None:
        self.sandbox_enabled = enabled

    async def load_markets(self) -> Dict[str, Any]:
        return {}

    async def fetch_ticker(self, symbol: str) -> Dict[str, Any]:
        return {"symbol": symbol, "last": self.ticker_price}

    async def fetch_balance(self) -> Dict[str, Any]:
        return {"free": {"ETH": self.free_base, "BTC": self.free_base}}

    def amount_to_precision(self, _symbol: str, value: float) -> str:
        return f"{value:.4f}"

    def price_to_precision(self, _symbol: str, value: float) -> str:
        return f"{value:.2f}"

    async def set_leverage(self, leverage: int, symbol: str) -> None:
        self.leverage_calls.append((leverage, symbol))

    async def create_order(
        self,
        symbol: str,
        order_type: str,
        side: str,
        amount: float,
        price: Any = None,
        params: Dict[str, Any] | None = None,
    ) -> Dict[str, Any]:
        idx = len(self.orders_created) + 1
        call_params = dict(params or {})
        self.orders_created.append((symbol, order_type, side, float(amount), price, call_params))
        return {
            "id": f"ex-{idx}",
            "status": "closed" if order_type == "market" and "triggerPrice" not in call_params else "open",
            "average": self.ticker_price if price is None else float(price),
            "filled": float(amount),
        }

    async def close(self) -> None:
        self.closed = True


async def test_mocked_ccxt_live_futures_and_spot_execution(
    isolated_runtime_state: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("EXECUTION_MODE", "live")
    monkeypatch.setenv("LIVE_TRADING_CONFIRMED", "true")
    monkeypatch.setenv("BYBIT_MAIN_API_KEY", "test-bybit-key")
    monkeypatch.setenv("BYBIT_MAIN_SECRET_KEY", "test-bybit-secret")
    monkeypatch.setenv("BYBIT_TESTNET", "true")
    monkeypatch.setenv("BINANCE_API_KEY", "test-binance-key")
    monkeypatch.setenv("BINANCE_API_SECRET", "test-binance-secret")

    created_clients: List[_FakeCcxtClient] = []

    def fake_factory(_ccxt_id: str, market_type: str, _cfg: Dict[str, Any]) -> _FakeCcxtClient:
        client = _FakeCcxtClient(
            market_type=market_type,
            supports_oco=False,
            free_base=0.15,
            ticker_price=3_000.0 if market_type == "spot" else 95_000.0,
        )
        created_clients.append(client)
        return client

    reset_execution_router()
    router = MultiExchangeOrderRouter(exchange_factory=fake_factory, db_path=str(isolated_runtime_state))

    # 1. Futures (swap) live bracket order: must call set_leverage and reduceOnly=True on SL/TP
    swap_res = await router.execute_order(
        OrderExecutionRequest(
            symbol="BTCUSDT",
            direction="LONG",
            exchange="bybit",
            market_type="swap",
            order_type="market",
            notional_usd=950.0,
            stop_loss=93_000.0,
            take_profit=99_000.0,
            leverage=5,
            client_order_id="cid-live-swap-1",
            mode="live",
        )
    )
    assert swap_res.mode == "live"
    assert swap_res.exchange_order_id == "ex-1"
    assert swap_res.sl_order_id == "ex-2"
    assert swap_res.tp_order_id == "ex-3"

    swap_client = created_clients[0]
    assert swap_client.sandbox_enabled is True
    assert swap_client.closed is True
    assert swap_client.leverage_calls == [(5, "BTC/USDT:USDT")]
    assert len(swap_client.orders_created) == 3
    assert swap_client.orders_created[1][5].get("reduceOnly") is True
    assert swap_client.orders_created[2][5].get("reduceOnly") is True

    # 2. Spot live bracket order: must NEVER pass reduceOnly and must clamp protective qty to free balance
    spot_res = await router.execute_order(
        OrderExecutionRequest(
            symbol="ETHUSDT",
            direction="LONG",
            exchange="binance",
            market_type="spot",
            order_type="limit",
            notional_usd=600.0,  # 0.20 ETH @ 3,000, but free_base is 0.15 ETH
            entry_price=3_000.0,
            stop_loss=2_850.0,
            take_profit=3_300.0,
            client_order_id="cid-live-spot-1",
            mode="live",
        )
    )
    assert spot_res.mode == "live"
    assert spot_res.ccxt_exchange_id == "binance"
    assert spot_res.ccxt_symbol == "ETH/USDT"

    spot_client = created_clients[1]
    assert spot_client.closed is True
    assert spot_client.leverage_calls == []
    assert len(spot_client.orders_created) == 3
    for _sym, _otype, _side, amt, _px, params in spot_client.orders_created[1:]:
        assert "reduceOnly" not in params
        assert amt == pytest.approx(0.15, rel=1e-4)
