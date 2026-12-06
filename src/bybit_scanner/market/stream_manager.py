"""Asyncio Bybit V5 public linear WebSocket manager with rolling kline buffers."""

from __future__ import annotations

import asyncio
from collections import deque
from datetime import datetime, timezone
import json
import logging
import threading
import time
from typing import Any, Callable, Deque, Dict, List, Optional, Sequence, Tuple

import websockets

from bybit_scanner.core import config as core_config
from bybit_scanner.core import telemetry
from bybit_scanner.core.events import get_event_bus
from bybit_scanner.core.validators import resolve_bybit_interval, validate_symbol

logger = logging.getLogger(__name__)

DEFAULT_WS_MAINNET_URL = "wss://stream.bybit.com/v5/public/linear"
DEFAULT_WS_TESTNET_URL = "wss://stream-testnet.bybit.com/v5/public/linear"
MAX_BUFFER_BARS = 350
CONFIRMED_QUEUE_MAXSIZE = 2000


def _resolve_ws_url(base_ws_url: Optional[str], testnet: Optional[bool]) -> str:
    if base_ws_url and base_ws_url.strip():
        return base_ws_url.strip()
    settings = core_config.get_settings()
    if settings.bybit_ws_url and settings.bybit_ws_url.strip():
        return settings.bybit_ws_url.strip()
    use_testnet = bool(settings.bybit_testnet) if testnet is None else bool(testnet)
    return DEFAULT_WS_TESTNET_URL if use_testnet else DEFAULT_WS_MAINNET_URL


class BybitPublicStreamManager:
    """Manage Bybit V5 public linear WebSocket subscriptions, heartbeats, and confirmed klines."""

    def __init__(
        self,
        topics: Optional[Sequence[str]] = None,
        base_ws_url: Optional[str] = None,
        testnet: Optional[bool] = None,
        heartbeat_interval: float = 20.0,
        reconnect_delay: float = 2.0,
        warmup_enabled: bool = True,
        warmup_bars: int = 250,
        kline_fetcher: Optional[Callable[..., Any]] = None,
    ) -> None:
        self.testnet = bool(core_config.get_settings().bybit_testnet) if testnet is None else bool(testnet)
        self.ws_url = _resolve_ws_url(base_ws_url, self.testnet)
        self.heartbeat_interval = max(0.02, float(heartbeat_interval))
        self.reconnect_delay = max(0.05, float(reconnect_delay))
        self.warmup_enabled = bool(warmup_enabled)
        self.warmup_bars = max(1, int(warmup_bars))
        self.kline_fetcher = kline_fetcher

        self.topics: List[str] = self._dedupe_topics(topics or [])
        self.kline_buffers: Dict[Tuple[str, str], Deque[Dict[str, Any]]] = {}
        self.confirmed_kline_queue: asyncio.Queue[Dict[str, Any]] = asyncio.Queue(
            maxsize=CONFIRMED_QUEUE_MAXSIZE
        )

        self.confirmed_bars_received: int = 0
        self.warmed_topics_count: int = 0
        self.warmed_bars_total: int = 0
        self._warmed_keys: set[Tuple[str, str]] = set()
        self.reconnects: int = 0
        self.pings_sent: int = 0
        self.messages_received: int = 0
        self.last_message_at: Optional[str] = None
        self.last_pong_mono: Optional[float] = None
        self.last_pong_rtt_ms: float = 0.0
        self.last_error: Optional[str] = None

        self._connected: bool = False
        self._state: str = "DISCONNECTED"
        self._stop_event: Optional[asyncio.Event] = None
        self._runner_task: Optional[asyncio.Task[None]] = None
        self._ws: Any = None
        self._last_ping_mono: Optional[float] = None
        self._buffer_lock = threading.Lock()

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

    @property
    def connected(self) -> bool:
        return self._connected

    async def warmup_kline_buffers(self, topics: Optional[Sequence[str]] = None) -> Dict[str, int]:
        """Pre-seed rolling kline buffers via REST for kline.{interval}.{symbol} topics."""
        target_topics = self._dedupe_topics(topics) if topics is not None else list(self.topics)
        if not target_topics:
            return {}

        fetcher = self.kline_fetcher
        if fetcher is None:
            from bybit_scanner.market import bybit_client

            fetcher = bybit_client.fetch_klines

        warmed: Dict[str, int] = {}
        for topic in target_topics:
            parts = topic.split(".")
            if len(parts) < 3 or parts[0] != "kline":
                continue
            try:
                interval = resolve_bybit_interval(parts[1])
                symbol = validate_symbol(".".join(parts[2:]))
            except ValueError:
                continue

            if self.get_cached_klines(symbol, interval, min_bars=60) is not None:
                continue

            try:
                klines = await asyncio.to_thread(fetcher, symbol, interval, self.warmup_bars)
            except Exception as exc:
                logger.warning("WebSocket kline warm-up fetch failed for %s: %s", topic, exc)
                continue

            if not isinstance(klines, dict) or not klines.get("closes"):
                continue

            try:
                seeded = self.seed_kline_buffer(
                    symbol,
                    interval,
                    klines,
                    drop_last_unconfirmed=True,
                )
            except Exception as exc:
                logger.warning("WebSocket kline warm-up seed failed for %s: %s", topic, exc)
                continue

            if seeded > 0:
                telemetry.scanner_ws_warmup_bars_total.inc(seeded)
                self._warmed_keys.add((symbol, interval))
                self.warmed_topics_count = len(self._warmed_keys)
                self.warmed_bars_total += seeded
                warmed[topic] = seeded

        return warmed

    async def start(self) -> None:
        """Start the background WebSocket connection loop idempotently."""
        if self._runner_task is not None and not self._runner_task.done():
            return
        if self.warmup_enabled and self.topics:
            try:
                await self.warmup_kline_buffers()
            except Exception as exc:
                logger.warning("WebSocket startup warm-up failed: %s", exc)
        self._stop_event = asyncio.Event()
        self._state = "RECONNECTING"
        self._runner_task = asyncio.create_task(self._run_loop(), name="bybit-ws-manager")

    async def stop(self) -> None:
        """Stop the background WebSocket connection loop cleanly."""
        if self._stop_event is not None:
            self._stop_event.set()

        ws = self._ws
        if ws is not None:
            try:
                await ws.close()
            except Exception:
                pass

        task = self._runner_task
        if task is not None and not task.done():
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
            except Exception:
                pass

        self._runner_task = None
        self._ws = None
        self._connected = False
        self._state = "DISCONNECTED"
        telemetry.scanner_ws_active_streams.set(0)

    async def subscribe(self, topics: Sequence[str]) -> None:
        """Subscribe to additional Bybit V5 public stream topics."""
        incoming = self._dedupe_topics(topics)
        if not incoming:
            return
        new_topics = [topic for topic in incoming if topic not in self.topics]
        if new_topics:
            self.topics.extend(new_topics)
            if self.warmup_enabled:
                try:
                    await self.warmup_kline_buffers(new_topics)
                except Exception as exc:
                    logger.warning("WebSocket subscribe warm-up failed: %s", exc)
        if self._connected and self._ws is not None and new_topics:
            try:
                await self._ws.send(json.dumps({"op": "subscribe", "args": new_topics}))
            except Exception as exc:
                self.last_error = str(exc)

    async def unsubscribe(self, topics: Sequence[str]) -> None:
        """Unsubscribe from Bybit V5 public stream topics."""
        targets = self._dedupe_topics(topics)
        if not targets:
            return
        removed = [topic for topic in targets if topic in self.topics]
        self.topics = [topic for topic in self.topics if topic not in targets]
        if self._connected and self._ws is not None and removed:
            try:
                await self._ws.send(json.dumps({"op": "unsubscribe", "args": removed}))
            except Exception as exc:
                self.last_error = str(exc)

    def seed_kline_buffer(
        self,
        symbol: str,
        interval: str,
        klines: Dict[str, List[Any]],
        drop_last_unconfirmed: bool = False,
    ) -> int:
        """Seed rolling kline buffer from chronological REST OHLCV columns."""
        clean_symbol = validate_symbol(symbol)
        resolved_interval = resolve_bybit_interval(interval)
        timestamps = klines.get("timestamps") or []
        opens = klines.get("opens") or []
        highs = klines.get("highs") or []
        lows = klines.get("lows") or []
        closes = klines.get("closes") or []
        volumes = klines.get("volumes") or [0.0] * len(closes)

        count = min(len(timestamps), len(opens), len(highs), len(lows), len(closes))
        if drop_last_unconfirmed and count > 0:
            count -= 1
        if count <= 0:
            return 0

        with self._buffer_lock:
            buf = self.kline_buffers.setdefault(
                (clean_symbol, resolved_interval),
                deque(maxlen=MAX_BUFFER_BARS),
            )
            buf.clear()
            start_idx = max(0, count - MAX_BUFFER_BARS)
            for idx in range(start_idx, count):
                buf.append(
                    {
                        "timestamp": int(timestamps[idx]),
                        "open": float(opens[idx]),
                        "high": float(highs[idx]),
                        "low": float(lows[idx]),
                        "close": float(closes[idx]),
                        "volume": float(volumes[idx]) if idx < len(volumes) else 0.0,
                        "confirm": True,
                    }
                )
            return len(buf)

    def get_cached_klines(
        self,
        symbol: str,
        interval: str,
        min_bars: int = 60,
    ) -> Optional[Dict[str, List[Any]]]:
        """Return chronological OHLCV columns if rolling buffer holds >= min_bars closed bars."""
        clean_symbol = validate_symbol(symbol)
        resolved_interval = resolve_bybit_interval(interval)

        with self._buffer_lock:
            buf = self.kline_buffers.get((clean_symbol, resolved_interval))
            if buf is None and resolved_interval != interval:
                buf = self.kline_buffers.get((clean_symbol, interval))
            if not buf:
                return None
            closed_bars = [dict(bar) for bar in buf if bar.get("confirm") is True]

        if len(closed_bars) < max(1, int(min_bars)):
            return None

        closed_bars.sort(key=lambda item: int(item["timestamp"]))
        return {
            "timestamps": [int(bar["timestamp"]) for bar in closed_bars],
            "opens": [float(bar["open"]) for bar in closed_bars],
            "highs": [float(bar["high"]) for bar in closed_bars],
            "lows": [float(bar["low"]) for bar in closed_bars],
            "closes": [float(bar["close"]) for bar in closed_bars],
            "volumes": [float(bar["volume"]) for bar in closed_bars],
        }

    def _enqueue_confirmed_event(self, event: Dict[str, Any]) -> None:
        """Push a confirmed candle close event without blocking the WS receiver."""
        try:
            self.confirmed_kline_queue.put_nowait(event)
        except asyncio.QueueFull:
            try:
                self.confirmed_kline_queue.get_nowait()
                self.confirmed_kline_queue.task_done()
            except asyncio.QueueEmpty:
                pass
            try:
                self.confirmed_kline_queue.put_nowait(event)
            except asyncio.QueueFull:
                pass

    def _handle_kline_topic(self, topic: str, raw_data: Any) -> None:
        """Update rolling buffer for kline.{interval}.{symbol} and enqueue confirmed bars."""
        parts = topic.split(".")
        if len(parts) < 3 or parts[0] != "kline":
            return

        interval = resolve_bybit_interval(parts[1])
        symbol = validate_symbol(".".join(parts[2:]))
        items = raw_data if isinstance(raw_data, list) else ([raw_data] if isinstance(raw_data, dict) else [])

        for item in items:
            if not isinstance(item, dict):
                continue
            try:
                start_ts = int(item.get("start") or item.get("timestamp") or 0)
                open_px = float(item["open"])
                high_px = float(item["high"])
                low_px = float(item["low"])
                close_px = float(item["close"])
                volume = float(item.get("volume", 0.0))
            except (KeyError, TypeError, ValueError):
                continue

            is_confirmed = item.get("confirm") is True
            bar = {
                "timestamp": start_ts,
                "open": open_px,
                "high": high_px,
                "low": low_px,
                "close": close_px,
                "volume": volume,
                "confirm": is_confirmed,
            }

            with self._buffer_lock:
                buf = self.kline_buffers.setdefault(
                    (symbol, interval),
                    deque(maxlen=MAX_BUFFER_BARS),
                )
                if buf and int(buf[-1]["timestamp"]) == start_ts:
                    buf[-1] = bar
                elif not buf or start_ts > int(buf[-1]["timestamp"]):
                    buf.append(bar)
                else:
                    # Update an earlier bar in place if present.
                    for idx, existing in enumerate(buf):
                        if int(existing["timestamp"]) == start_ts:
                            buf[idx] = bar
                            break

            if is_confirmed:
                self.confirmed_bars_received += 1
                confirmed_event = {
                    "symbol": symbol,
                    "interval": interval,
                    "topic": topic,
                    "timestamp": start_ts,
                    "open": open_px,
                    "high": high_px,
                    "low": low_px,
                    "close": close_px,
                    "volume": volume,
                    "confirm": True,
                }
                self._enqueue_confirmed_event(confirmed_event)
                try:
                    get_event_bus().publish("ws_kline_closed", dict(confirmed_event))
                except Exception:
                    pass

    def _process_raw_message(self, raw_message: str) -> None:
        """Parse an incoming WebSocket frame and update metrics/buffers."""
        self.messages_received += 1
        self.last_message_at = datetime.now(timezone.utc).isoformat()

        try:
            payload = json.loads(raw_message)
        except json.JSONDecodeError:
            return
        if not isinstance(payload, dict):
            return

        if payload.get("op") == "pong" or payload.get("ret_msg") == "pong":
            now_mono = time.monotonic()
            self.last_pong_mono = now_mono
            if self._last_ping_mono is not None:
                self.last_pong_rtt_ms = round((now_mono - self._last_ping_mono) * 1000.0, 2)
            return

        topic = payload.get("topic")
        if isinstance(topic, str) and topic.startswith("kline."):
            self._handle_kline_topic(topic, payload.get("data"))

    async def _heartbeat_loop(self, ws: Any, stop_event: asyncio.Event) -> None:
        """Send periodic Bybit V5 ping frames."""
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
        """Consume incoming WebSocket frames until closed or stopped."""
        async for raw_message in ws:
            if stop_event.is_set():
                break
            if isinstance(raw_message, bytes):
                raw_message = raw_message.decode("utf-8", errors="ignore")
            self._process_raw_message(str(raw_message))

    async def _run_loop(self) -> None:
        """Connect, subscribe, run heartbeat/receiver, and reconnect on errors."""
        assert self._stop_event is not None
        stop_event = self._stop_event
        attempt = 0

        while not stop_event.is_set():
            if attempt > 0:
                self.reconnects += 1
                telemetry.scanner_ws_reconnects_total.inc()
                self._state = "RECONNECTING"

            try:
                async with websockets.connect(self.ws_url, ping_interval=None, close_timeout=2.0) as ws:
                    self._ws = ws
                    self._connected = True
                    self._state = "CONNECTED"
                    self.last_error = None
                    telemetry.scanner_ws_active_streams.set(1)

                    if self.topics:
                        await ws.send(json.dumps({"op": "subscribe", "args": list(self.topics)}))

                    hb_task = asyncio.create_task(self._heartbeat_loop(ws, stop_event))
                    recv_task = asyncio.create_task(self._receive_loop(ws, stop_event))
                    done, pending = await asyncio.wait(
                        {hb_task, recv_task},
                        return_when=asyncio.FIRST_COMPLETED,
                    )
                    for task in pending:
                        task.cancel()
                    for task in pending:
                        try:
                            await task
                        except asyncio.CancelledError:
                            pass
                        except Exception:
                            pass
                    for task in done:
                        exc = task.exception()
                        if exc is not None and not isinstance(exc, asyncio.CancelledError):
                            raise exc
            except asyncio.CancelledError:
                break
            except Exception as exc:
                self.last_error = str(exc)
                logger.warning("Bybit WebSocket disconnected: %s", exc)
            finally:
                self._ws = None
                self._connected = False
                telemetry.scanner_ws_active_streams.set(0)

            if stop_event.is_set():
                break

            attempt += 1
            backoff = min(30.0, self.reconnect_delay * (2 ** min(attempt - 1, 4)))
            try:
                await asyncio.wait_for(stop_event.wait(), timeout=backoff)
                break
            except asyncio.TimeoutError:
                continue

        self._state = "DISCONNECTED"

    def get_status(self) -> Dict[str, Any]:
        """Return live WebSocket stream health, counters, and buffer telemetry."""
        last_pong_ago = (
            round(max(0.0, time.monotonic() - self.last_pong_mono), 2)
            if self.last_pong_mono is not None
            else 0.0
        )
        with self._buffer_lock:
            buffered_streams = len(self.kline_buffers)

        return {
            "connected": self._connected,
            "state": self._state,
            "ws_url": self.ws_url,
            "endpoint": self.ws_url,
            "protocol": "Bybit V5 Public Linear WS",
            "topics": list(self.topics),
            "subscribedTopics": list(self.topics),
            "heartbeatIntervalSec": self.heartbeat_interval,
            "lastPongAgoSec": last_pong_ago,
            "pongRttMs": self.last_pong_rtt_ms,
            "messages_received": self.messages_received,
            "pings_sent": self.pings_sent,
            "confirmed_bars_received": self.confirmed_bars_received,
            "reconnects": self.reconnects,
            "reconnects24h": self.reconnects,
            "queue_depth": self.confirmed_kline_queue.qsize(),
            "buffered_streams": buffered_streams,
            "warmup_enabled": self.warmup_enabled,
            "warmup_bars": self.warmup_bars,
            "warmed_topics_count": self.warmed_topics_count,
            "warmed_bars_total": self.warmed_bars_total,
            "last_message_at": self.last_message_at,
            "last_error": self.last_error,
        }


_manager_lock = threading.Lock()
_stream_manager: Optional[BybitPublicStreamManager] = None


def get_stream_manager() -> BybitPublicStreamManager:
    """Return the process-wide BybitPublicStreamManager singleton."""
    global _stream_manager
    with _manager_lock:
        if _stream_manager is None:
            _stream_manager = BybitPublicStreamManager()
        return _stream_manager


def set_stream_manager(manager: Optional[BybitPublicStreamManager]) -> None:
    """Override the process-wide stream manager singleton (primarily for tests)."""
    global _stream_manager
    with _manager_lock:
        _stream_manager = manager


def reset_stream_manager() -> None:
    """Reset the module-level stream manager singleton."""
    global _stream_manager
    with _manager_lock:
        _stream_manager = None
