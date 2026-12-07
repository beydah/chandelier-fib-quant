"""Asyncio Bybit V5 private WebSocket manager for live order, execution, and stop-trigger streams."""

from __future__ import annotations

import asyncio
from collections import OrderedDict, deque
from contextlib import suppress
from datetime import datetime, timezone
import hashlib
import hmac
import json
import logging
import os
import threading
import time
from typing import Any, Deque, Dict, List, Optional, Sequence

import websockets

from bybit_scanner.core import config as core_config
from bybit_scanner.core import database as db
from bybit_scanner.core import telemetry
from bybit_scanner.core.events import get_event_bus

logger = logging.getLogger(__name__)

DEFAULT_PRIVATE_WS_MAINNET_URL = "wss://stream.bybit.com/v5/private"
DEFAULT_PRIVATE_WS_TESTNET_URL = "wss://stream-testnet.bybit.com/v5/private"
DEFAULT_PRIVATE_TOPICS: tuple[str, ...] = ("order", "execution")
DEDUP_CACHE_MAXLEN = 2048
RECENT_EVENTS_MAXLEN = 100


def _parse_bool_env(name: str) -> Optional[bool]:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return None
    return raw.strip().lower() in ("1", "true", "yes", "on")


def _resolve_private_ws_url(base_ws_url: Optional[str], testnet: Optional[bool]) -> tuple[str, bool]:
    """Resolve Bybit V5 private WebSocket endpoint and effective testnet flag."""
    settings = core_config.get_settings()
    env_testnet = _parse_bool_env("BYBIT_TESTNET")
    if testnet is not None:
        use_testnet = bool(testnet)
    elif env_testnet is not None:
        use_testnet = env_testnet
    else:
        use_testnet = bool(settings.bybit_testnet)

    if base_ws_url and base_ws_url.strip():
        return base_ws_url.strip(), use_testnet

    env_url = os.getenv("BYBIT_PRIVATE_WS_URL", "").strip()
    if env_url:
        return env_url, use_testnet

    return (
        DEFAULT_PRIVATE_WS_TESTNET_URL if use_testnet else DEFAULT_PRIVATE_WS_MAINNET_URL,
        use_testnet,
    )


def build_auth_message(
    api_key: str,
    api_secret: str,
    expires_ms: Optional[int] = None,
) -> Dict[str, Any]:
    """Build a Bybit V5 private WebSocket HMAC-SHA256 authentication frame."""
    key = str(api_key or "").strip()
    secret = str(api_secret or "").strip()
    if not key or not secret:
        raise ValueError("api_key and api_secret are required for Bybit private WS auth.")

    expires = int(expires_ms) if expires_ms is not None else int(time.time() * 1000) + 10_000
    payload = f"GET/realtime{expires}"
    signature = hmac.new(
        secret.encode("utf-8"),
        payload.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    return {"op": "auth", "args": [key, expires, signature]}


def _to_float_or_none(value: Any) -> Optional[float]:
    if value is None or value == "":
        return None
    try:
        parsed = float(value)
        return parsed
    except (TypeError, ValueError):
        return None


def _map_bybit_order_status(order_status: str, event_type: str, fallback: str) -> str:
    norm = order_status.strip().lower()
    if norm in ("filled", "closed"):
        return "filled"
    if norm in ("cancelled", "canceled", "rejected", "deactivated"):
        return "canceled"
    if norm == "new":
        return "new" if fallback == "new" else "open"
    if norm in ("partiallyfilled", "partially_filled", "untriggered", "triggered", "active", "open"):
        return "open"
    if event_type == "order_filled":
        return "filled"
    return fallback or "open"


class BybitPrivateStreamManager:
    """Manage Bybit V5 private WebSocket auth, subscriptions, heartbeats, and order/execution fills."""

    def __init__(
        self,
        topics: Optional[Sequence[str]] = None,
        base_ws_url: Optional[str] = None,
        testnet: Optional[bool] = None,
        api_key: Optional[str] = None,
        api_secret: Optional[str] = None,
        heartbeat_interval: float = 20.0,
        reconnect_delay: float = 2.0,
        db_path: Optional[str] = None,
    ) -> None:
        resolved_url, use_testnet = _resolve_private_ws_url(base_ws_url, testnet)
        self.testnet = use_testnet
        self.ws_url = resolved_url
        self._explicit_base_url = base_ws_url
        self._explicit_testnet = testnet
        self._api_key = api_key
        self._api_secret = api_secret
        self._db_path = db_path

        self.heartbeat_interval = max(0.02, float(heartbeat_interval))
        self.reconnect_delay = max(0.05, float(reconnect_delay))
        self.topics: List[str] = self._dedupe_topics(
            topics if topics is not None else DEFAULT_PRIVATE_TOPICS
        )

        self._seen_keys: OrderedDict[str, None] = OrderedDict()
        self._dedup_maxlen = DEDUP_CACHE_MAXLEN
        self._recent_events: Deque[Dict[str, Any]] = deque(maxlen=RECENT_EVENTS_MAXLEN)

        self.reconnects: int = 0
        self.pings_sent: int = 0
        self.messages_received: int = 0
        self.events_published: int = 0
        self.fills_received: int = 0
        self.stops_triggered: int = 0
        self.updates_received: int = 0
        self.dedup_dropped: int = 0
        self.orders_matched: int = 0
        self.last_message_at: Optional[str] = None
        self.last_pong_mono: Optional[float] = None
        self.last_pong_rtt_ms: float = 0.0
        self.last_error: Optional[str] = None

        self._connected: bool = False
        self._authenticated: bool = False
        self._state: str = "DISCONNECTED"
        self._stop_event: Optional[asyncio.Event] = None
        self._runner_task: Optional[asyncio.Task[None]] = None
        self._ws: Any = None
        self._last_ping_mono: Optional[float] = None
        self._state_lock = threading.Lock()

    @staticmethod
    def build_auth_message(
        api_key: str,
        api_secret: str,
        expires_ms: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Static helper alias for module-level build_auth_message()."""
        return build_auth_message(api_key=api_key, api_secret=api_secret, expires_ms=expires_ms)

    @staticmethod
    def _dedupe_topics(topics: Sequence[str]) -> List[str]:
        seen: set[str] = set()
        result: List[str] = []
        for topic in topics:
            cleaned = str(topic).strip()
            if cleaned and cleaned not in seen:
                seen.add(cleaned)
                result.append(cleaned)
        return result

    def _resolve_credentials(self) -> tuple[Optional[str], Optional[str]]:
        if self._api_key and self._api_secret:
            return self._api_key.strip(), self._api_secret.strip()
        creds = core_config.get_bybit_credentials()
        key = self._api_key or creds.get("main_api_key")
        secret = self._api_secret or creds.get("main_secret_key")
        return (key.strip() if key else None), (secret.strip() if secret else None)

    @property
    def connected(self) -> bool:
        return self._connected

    @property
    def authenticated(self) -> bool:
        return self._authenticated

    def _mark_seen_or_is_duplicate(self, dedup_key: Optional[str]) -> bool:
        """Record key in bounded LRU/FIFO set (maxlen=2048); return True if already seen."""
        if not dedup_key:
            return False
        with self._state_lock:
            if dedup_key in self._seen_keys:
                self.dedup_dropped += 1
                return True
            self._seen_keys[dedup_key] = None
            while len(self._seen_keys) > self._dedup_maxlen:
                self._seen_keys.popitem(last=False)
            return False

    @staticmethod
    def _build_dedup_key(topic_base: str, item: Dict[str, Any]) -> Optional[str]:
        exec_id = str(item.get("execId") or "").strip()
        if exec_id:
            return f"exec:{exec_id}"

        order_id = str(item.get("orderId") or item.get("orderLinkId") or "").strip()
        if not order_id:
            return None
        order_status = str(item.get("orderStatus") or "").strip()
        cum_exec_qty = str(item.get("cumExecQty") or item.get("execQty") or "0").strip()
        return f"{topic_base}:{order_id}:{order_status}:{cum_exec_qty}"

    @staticmethod
    def _classify_event(topic_base: str, item: Dict[str, Any]) -> str:
        order_status = str(item.get("orderStatus") or "").strip()
        norm_status = order_status.lower()
        stop_order_type = str(item.get("stopOrderType") or "").strip().lower()
        create_type = str(item.get("createType") or "").strip().lower()

        has_stop_marker = (
            stop_order_type not in ("", "unknown", "none", "null")
            or "stop" in create_type
            or "tpsl" in create_type
            or "takeprofit" in create_type
            or "trailing" in create_type
        )
        if norm_status == "triggered" or (has_stop_marker and norm_status != "untriggered"):
            return "stop_triggered"
        if topic_base == "execution" or norm_status in ("filled", "closed"):
            return "order_filled"
        return "order_updated"

    def _find_matching_order(
        self,
        *,
        client_order_id: str,
        order_id: str,
        symbol: str,
    ) -> tuple[Optional[Dict[str, Any]], Optional[str]]:
        """Locate a persisted SQLite order matching Bybit orderLinkId or orderId."""
        if client_order_id:
            direct = db.get_order_by_client_id(client_order_id, db_path=self._db_path)
            if direct is not None:
                return direct, "primary"

        if not order_id:
            return None, None

        candidates = db.list_execution_orders(
            limit=500,
            symbol=symbol or None,
            db_path=self._db_path,
        )
        if not candidates and symbol:
            candidates = db.list_execution_orders(limit=500, db_path=self._db_path)

        for row in candidates:
            if row.get("exchange_order_id") == order_id:
                return row, "primary"
            if row.get("sl_order_id") == order_id:
                return row, "sl"
            if row.get("tp_order_id") == order_id:
                return row, "tp"
        return None, None

    def _sync_sqlite_order(
        self,
        *,
        item: Dict[str, Any],
        topic_base: str,
        event_type: str,
        symbol: str,
        order_id: str,
        client_order_id: str,
        order_status: str,
        exec_price: Optional[float],
        closed_pnl: Optional[float],
    ) -> Optional[Dict[str, Any]]:
        """Update matching SQLite execution order (and close position on protective SL/TP fill)."""
        matched, matched_via = self._find_matching_order(
            client_order_id=client_order_id,
            order_id=order_id,
            symbol=symbol,
        )
        if matched is None:
            return None

        existing_raw = matched.get("raw_response")
        merged_raw: Dict[str, Any] = dict(existing_raw) if isinstance(existing_raw, dict) else {}
        merged_raw["private_ws_last"] = item

        if matched_via in ("sl", "tp"):
            next_status = str(matched.get("status") or "filled")
            next_exec_px = matched.get("executed_price")
            next_ex_oid = matched.get("exchange_order_id")
        else:
            next_status = _map_bybit_order_status(
                order_status, event_type, str(matched.get("status") or "open")
            )
            next_exec_px = exec_price if (exec_price is not None and exec_price > 0) else matched.get("executed_price")
            next_ex_oid = order_id or matched.get("exchange_order_id")

        next_pnl = (
            float(closed_pnl)
            if closed_pnl is not None
            else float(matched.get("realized_pnl_usd") or 0.0)
        )

        updated_order = db.save_or_update_order(
            client_order_id=str(matched["client_order_id"]),
            exchange_order_id=next_ex_oid,
            exchange=str(matched["exchange"]),
            ccxt_exchange_id=matched.get("ccxt_exchange_id"),
            market_type=str(matched["market_type"]),
            mode=str(matched["mode"]),
            symbol=str(matched["symbol"]),
            ccxt_symbol=matched.get("ccxt_symbol"),
            direction=str(matched["direction"]),
            side=str(matched["side"]),
            order_type=str(matched["order_type"]),
            status=next_status,
            quantity=float(matched["quantity"]),
            entry_price=matched.get("entry_price"),
            executed_price=next_exec_px,
            notional_usd=matched.get("notional_usd"),
            stop_loss=matched.get("stop_loss"),
            take_profit=matched.get("take_profit"),
            leverage=matched.get("leverage"),
            sl_order_id=matched.get("sl_order_id"),
            tp_order_id=matched.get("tp_order_id"),
            realized_pnl_usd=next_pnl,
            reason=matched.get("reason"),
            raw_response=merged_raw,
            db_path=self._db_path,
        )

        norm_status = order_status.strip().lower()
        is_protective_fill = matched_via in ("sl", "tp") and (
            norm_status in ("filled", "closed") or topic_base == "execution"
        )
        is_reduce_only_fill = (
            matched_via == "primary"
            and bool(item.get("reduceOnly"))
            and (norm_status in ("filled", "closed") or topic_base == "execution")
        )
        if is_protective_fill or is_reduce_only_fill:
            open_positions = db.list_execution_positions(
                status="OPEN",
                exchange=str(matched["exchange"]),
                market_type=str(matched["market_type"]),
                mode=str(matched["mode"]),
                symbol=str(matched["symbol"]),
                limit=50,
                db_path=self._db_path,
            )
            for pos in open_positions:
                if (
                    pos.get("client_order_id") == matched["client_order_id"]
                    or pos.get("direction") == matched["direction"]
                ):
                    db.close_execution_position(
                        position_key=str(pos["position_key"]),
                        exit_price=exec_price,
                        realized_pnl_usd=closed_pnl,
                        db_path=self._db_path,
                    )
                    break

        return updated_order

    def process_private_message(self, msg: Dict[str, Any]) -> List[Dict[str, Any]]:
        """Process a parsed Bybit V5 private WebSocket payload (public for unit testing)."""
        if not isinstance(msg, dict):
            return []

        self.messages_received += 1
        now_iso = datetime.now(timezone.utc).isoformat()
        self.last_message_at = now_iso

        op = str(msg.get("op") or "").strip().lower()
        ret_msg = str(msg.get("ret_msg") or msg.get("retMsg") or "").strip().lower()
        if op == "pong" or ret_msg == "pong":
            now_mono = time.monotonic()
            self.last_pong_mono = now_mono
            if self._last_ping_mono is not None:
                self.last_pong_rtt_ms = round((now_mono - self._last_ping_mono) * 1000.0, 2)
            return []

        if op == "auth":
            ok = bool(msg.get("success") is True or msg.get("retCode") == 0)
            self._authenticated = ok
            if not ok:
                self.last_error = str(msg.get("ret_msg") or msg.get("retMsg") or "Private WS auth failed")
            return []

        topic = str(msg.get("topic") or "").strip()
        if not topic:
            return []

        topic_base = topic.split(".", 1)[0].strip().lower()
        if topic_base not in ("order", "execution"):
            return []

        raw_data = msg.get("data")
        items: List[Dict[str, Any]]
        if isinstance(raw_data, list):
            items = [entry for entry in raw_data if isinstance(entry, dict)]
        elif isinstance(raw_data, dict):
            items = [raw_data]
        else:
            items = []

        published_events: List[Dict[str, Any]] = []
        for item in items:
            dedup_key = self._build_dedup_key(topic_base, item)
            if self._mark_seen_or_is_duplicate(dedup_key):
                continue

            event_type = self._classify_event(topic_base, item)
            symbol = str(item.get("symbol") or "").strip().upper()
            order_id = str(item.get("orderId") or "").strip()
            client_order_id = str(item.get("orderLinkId") or item.get("clientOrderId") or "").strip()
            exec_id = str(item.get("execId") or "").strip()
            order_status = str(item.get("orderStatus") or "").strip()
            side = str(item.get("side") or "").strip()
            stop_order_type = str(item.get("stopOrderType") or "").strip()
            create_type = str(item.get("createType") or "").strip()

            exec_price = (
                _to_float_or_none(item.get("execPrice"))
                or _to_float_or_none(item.get("avgPrice"))
                or _to_float_or_none(item.get("price"))
            )
            exec_qty = _to_float_or_none(item.get("execQty")) or _to_float_or_none(item.get("qty"))
            cum_exec_qty = _to_float_or_none(item.get("cumExecQty"))
            closed_pnl = _to_float_or_none(item.get("closedPnl"))
            if closed_pnl is None:
                closed_pnl = _to_float_or_none(item.get("execPnl"))

            updated_order = self._sync_sqlite_order(
                item=item,
                topic_base=topic_base,
                event_type=event_type,
                symbol=symbol,
                order_id=order_id,
                client_order_id=client_order_id,
                order_status=order_status,
                exec_price=exec_price,
                closed_pnl=closed_pnl,
            )
            if updated_order is not None:
                self.orders_matched += 1

            telemetry.scanner_private_ws_events_total.labels(event_type=event_type).inc()

            self.events_published += 1
            if event_type == "order_filled":
                self.fills_received += 1
            elif event_type == "stop_triggered":
                self.stops_triggered += 1
            else:
                self.updates_received += 1

            resolved_cid = client_order_id or (
                str(updated_order["client_order_id"]) if updated_order is not None else None
            )
            event_payload: Dict[str, Any] = {
                "event_type": event_type,
                "topic": topic,
                "symbol": symbol,
                "order_id": order_id or None,
                "client_order_id": resolved_cid,
                "exec_id": exec_id or None,
                "side": side.lower() if side else None,
                "order_status": order_status or None,
                "stop_order_type": stop_order_type or None,
                "create_type": create_type or None,
                "exec_price": exec_price,
                "exec_qty": exec_qty,
                "cum_exec_qty": cum_exec_qty,
                "closed_pnl": closed_pnl,
                "matched_order": updated_order is not None,
                "timestamp": now_iso,
                "raw": item,
            }
            with self._state_lock:
                self._recent_events.appendleft(event_payload)

            with suppress(Exception):
                get_event_bus().publish(event_type, event_payload)

            published_events.append(event_payload)

        return published_events

    async def start(self) -> None:
        """Start the background private WebSocket loop idempotently."""
        if self._runner_task is not None and not self._runner_task.done():
            return

        resolved_url, use_testnet = _resolve_private_ws_url(
            self._explicit_base_url, self._explicit_testnet
        )
        self.ws_url = resolved_url
        self.testnet = use_testnet

        api_key, api_secret = self._resolve_credentials()
        if not api_key or not api_secret:
            self.last_error = "Missing Bybit API credentials for private WebSocket stream."
            self._connected = False
            self._authenticated = False
            self._state = "DISCONNECTED"
            telemetry.scanner_private_ws_connected.set(0)
            return

        self._stop_event = asyncio.Event()
        self._state = "RECONNECTING"
        self.last_error = None
        self._runner_task = asyncio.create_task(self._run_loop(), name="bybit-private-ws")

    async def stop(self) -> None:
        """Stop the background private WebSocket loop cleanly."""
        if self._stop_event is not None:
            self._stop_event.set()

        ws = self._ws
        if ws is not None:
            with suppress(Exception):
                await ws.close()

        task = self._runner_task
        if task is not None and not task.done():
            task.cancel()
            with suppress(asyncio.CancelledError, Exception):
                await task

        self._runner_task = None
        self._ws = None
        self._connected = False
        self._authenticated = False
        self._state = "DISCONNECTED"
        telemetry.scanner_private_ws_connected.set(0)

    async def subscribe(self, topics: Sequence[str]) -> None:
        """Add private topics and send subscribe frame when connected and authenticated."""
        incoming = self._dedupe_topics(topics)
        if not incoming:
            return
        new_topics = [topic for topic in incoming if topic not in self.topics]
        if new_topics:
            self.topics.extend(new_topics)
        if self._connected and self._authenticated and self._ws is not None and new_topics:
            try:
                await self._ws.send(json.dumps({"op": "subscribe", "args": new_topics}))
            except Exception as exc:
                self.last_error = str(exc)

    async def unsubscribe(self, topics: Sequence[str]) -> None:
        """Remove private topics and send unsubscribe frame when connected."""
        targets = self._dedupe_topics(topics)
        if not targets:
            return
        removed = [topic for topic in targets if topic in self.topics]
        self.topics = [topic for topic in self.topics if topic not in targets]
        if self._connected and self._authenticated and self._ws is not None and removed:
            try:
                await self._ws.send(json.dumps({"op": "unsubscribe", "args": removed}))
            except Exception as exc:
                self.last_error = str(exc)

    async def _heartbeat_loop(self, ws: Any, stop_event: asyncio.Event) -> None:
        """Send periodic 20s Bybit V5 ping frames."""
        while not stop_event.is_set():
            try:
                await asyncio.wait_for(stop_event.wait(), timeout=self.heartbeat_interval)
                break
            except asyncio.TimeoutError:
                pass

            if stop_event.is_set():
                break
            self._last_ping_mono = time.monotonic()
            await ws.send(json.dumps({"op": "ping"}))
            self.pings_sent += 1

    async def _receive_loop(self, ws: Any, stop_event: asyncio.Event) -> None:
        """Consume private WebSocket frames, trigger subscription upon auth, and dispatch events."""
        subscribed_on_conn = False
        async for raw_message in ws:
            if stop_event.is_set():
                break
            if isinstance(raw_message, bytes):
                raw_message = raw_message.decode("utf-8", errors="ignore")
            try:
                payload = json.loads(str(raw_message))
            except json.JSONDecodeError:
                continue
            if not isinstance(payload, dict):
                continue

            self.process_private_message(payload)
            if payload.get("op") == "auth":
                if not self._authenticated:
                    raise RuntimeError(self.last_error or "Bybit private WebSocket auth rejected")
                if not subscribed_on_conn and self.topics:
                    await ws.send(json.dumps({"op": "subscribe", "args": list(self.topics)}))
                    subscribed_on_conn = True

    async def _run_loop(self) -> None:
        """Connect, authenticate, subscribe, and reconnect with exponential backoff."""
        assert self._stop_event is not None
        stop_event = self._stop_event
        attempt = 0

        while not stop_event.is_set():
            api_key, api_secret = self._resolve_credentials()
            if not api_key or not api_secret:
                self.last_error = "Missing Bybit API credentials for private WebSocket stream."
                break

            if attempt > 0:
                self.reconnects += 1
                telemetry.scanner_ws_reconnects_total.inc()
                self._state = "RECONNECTING"

            try:
                async with websockets.connect(self.ws_url, ping_interval=None, close_timeout=2.0) as ws:
                    self._ws = ws
                    self._connected = True
                    self._authenticated = False
                    self._state = "CONNECTED"
                    self.last_error = None
                    telemetry.scanner_private_ws_connected.set(1)

                    auth_frame = build_auth_message(api_key=api_key, api_secret=api_secret)
                    await ws.send(json.dumps(auth_frame))

                    hb_task = asyncio.create_task(self._heartbeat_loop(ws, stop_event))
                    recv_task = asyncio.create_task(self._receive_loop(ws, stop_event))
                    done, pending = await asyncio.wait(
                        {hb_task, recv_task},
                        return_when=asyncio.FIRST_COMPLETED,
                    )
                    for task in pending:
                        task.cancel()
                    for task in pending:
                        with suppress(asyncio.CancelledError, Exception):
                            await task
                    for task in done:
                        exc = task.exception()
                        if exc is not None and not isinstance(exc, asyncio.CancelledError):
                            raise exc
            except asyncio.CancelledError:
                break
            except Exception as exc:
                self.last_error = str(exc)
                logger.warning("Bybit private WebSocket disconnected: %s", exc)
            finally:
                self._ws = None
                self._connected = False
                self._authenticated = False
                telemetry.scanner_private_ws_connected.set(0)

            if stop_event.is_set():
                break

            attempt += 1
            backoff = min(60.0, self.reconnect_delay * (2 ** min(attempt - 1, 5)))
            try:
                await asyncio.wait_for(stop_event.wait(), timeout=backoff)
                break
            except asyncio.TimeoutError:
                continue

        self._state = "DISCONNECTED"

    def get_status(self) -> Dict[str, Any]:
        """Return private WebSocket stream health, counters, and recent fill/stop events."""
        api_key, api_secret = self._resolve_credentials()
        last_pong_ago = (
            round(max(0.0, time.monotonic() - self.last_pong_mono), 2)
            if self.last_pong_mono is not None
            else 0.0
        )
        with self._state_lock:
            dedup_size = len(self._seen_keys)
            recent = list(self._recent_events)[:25]

        return {
            "connected": self._connected,
            "authenticated": self._authenticated,
            "credentials_configured": bool(api_key and api_secret),
            "testnet": self.testnet,
            "state": self._state,
            "ws_url": self.ws_url,
            "endpoint": self.ws_url,
            "protocol": "Bybit V5 Private WS",
            "topics": list(self.topics),
            "subscribedTopics": list(self.topics),
            "heartbeatIntervalSec": self.heartbeat_interval,
            "lastPongAgoSec": last_pong_ago,
            "pongRttMs": self.last_pong_rtt_ms,
            "messages_received": self.messages_received,
            "pings_sent": self.pings_sent,
            "reconnects": self.reconnects,
            "events_published": self.events_published,
            "fills_received": self.fills_received,
            "stops_triggered": self.stops_triggered,
            "updates_received": self.updates_received,
            "dedup_dropped": self.dedup_dropped,
            "dedup_cache_size": dedup_size,
            "orders_matched": self.orders_matched,
            "last_message_at": self.last_message_at,
            "last_error": self.last_error,
            "recent_events": recent,
        }


_private_manager_lock = threading.Lock()
_private_stream_manager: Optional[BybitPrivateStreamManager] = None


def get_private_stream_manager() -> BybitPrivateStreamManager:
    """Return the process-wide BybitPrivateStreamManager singleton."""
    global _private_stream_manager
    with _private_manager_lock:
        if _private_stream_manager is None:
            _private_stream_manager = BybitPrivateStreamManager()
        return _private_stream_manager


def set_private_stream_manager(manager: Optional[BybitPrivateStreamManager]) -> None:
    """Override the process-wide private stream manager singleton (primarily for tests)."""
    global _private_stream_manager
    with _private_manager_lock:
        _private_stream_manager = manager


def reset_private_stream_manager() -> None:
    """Reset the module-level private stream manager singleton."""
    global _private_stream_manager
    with _private_manager_lock:
        _private_stream_manager = None


__all__ = [
    "BybitPrivateStreamManager",
    "DEDUP_CACHE_MAXLEN",
    "DEFAULT_PRIVATE_TOPICS",
    "DEFAULT_PRIVATE_WS_MAINNET_URL",
    "DEFAULT_PRIVATE_WS_TESTNET_URL",
    "build_auth_message",
    "get_private_stream_manager",
    "reset_private_stream_manager",
    "set_private_stream_manager",
]
