# ----- HEADER --------------------------------------------------
# File: websocket_service.py
# Description: Async Bybit V5 public linear WebSocket stream manager with heartbeat.

# ----- LIBRARY --------------------------------------------------

import asyncio
from datetime import datetime, timezone
import inspect
import json
from typing import Any, Callable, Dict, Iterable, List, Optional

from websockets.asyncio.client import connect

from backend.logger import log_service as M_Log

# ----- CONSTANT --------------------------------------------------

MAINNET_PUBLIC_LINEAR_WS = "wss://stream.bybit.com/v5/public/linear"
TESTNET_PUBLIC_LINEAR_WS = "wss://stream-testnet.bybit.com/v5/public/linear"
DEFAULT_HEARTBEAT_SECONDS = 20.0

# ----- CLASS --------------------------------------------------


class BybitPublicStreamManager:
    """Manage a Bybit V5 public linear WebSocket connection with automatic ping heartbeats."""

    def __init__(
        self,
        topics: Optional[Iterable[str]] = None,
        testnet: bool = False,
        base_ws_url: Optional[str] = None,
        heartbeat_interval: float = DEFAULT_HEARTBEAT_SECONDS,
        reconnect_delay: float = 2.0,
        max_reconnect_delay: float = 30.0,
        on_message: Optional[Callable[[Dict[str, Any]], Any]] = None,
    ) -> None:
        self.topics: List[str] = list(dict.fromkeys(topics or []))
        self.testnet = bool(testnet)
        self.base_ws_url = base_ws_url
        self.heartbeat_interval = max(0.05, float(heartbeat_interval))
        self.reconnect_delay = max(0.1, float(reconnect_delay))
        self.max_reconnect_delay = max(self.reconnect_delay, float(max_reconnect_delay))
        self.on_message = on_message

        self.message_queue: asyncio.Queue[Dict[str, Any]] = asyncio.Queue(maxsize=1000)
        self._stop_event: Optional[asyncio.Event] = None
        self._task: Optional[asyncio.Task[None]] = None
        self._ws: Any = None

        self._connected: bool = False
        self._messages_received: int = 0
        self._pings_sent: int = 0
        self._last_message_at: Optional[str] = None
        self._last_error: Optional[str] = None

    @property
    def ws_url(self) -> str:
        """Resolve the target WebSocket URL with optional base override."""
        if self.base_ws_url:
            return self.base_ws_url
        return TESTNET_PUBLIC_LINEAR_WS if self.testnet else MAINNET_PUBLIC_LINEAR_WS

    def get_status(self) -> Dict[str, Any]:
        """Return current stream connection and telemetry status."""
        return {
            "connected": self._connected,
            "ws_url": self.ws_url,
            "topics": list(self.topics),
            "messages_received": self._messages_received,
            "pings_sent": self._pings_sent,
            "last_message_at": self._last_message_at,
            "last_error": self._last_error,
        }

    async def subscribe(self, new_topics: Iterable[str]) -> None:
        """Subscribe to additional Bybit stream topics."""
        added = [t for t in new_topics if t not in self.topics]
        if not added:
            return
        self.topics.extend(added)
        if self._ws is not None and self._connected:
            await self._ws.send(json.dumps({"op": "subscribe", "args": added}))

    async def unsubscribe(self, topics_to_remove: Iterable[str]) -> None:
        """Unsubscribe from existing Bybit stream topics."""
        removed = [t for t in topics_to_remove if t in self.topics]
        if not removed:
            return
        self.topics = [t for t in self.topics if t not in removed]
        if self._ws is not None and self._connected:
            await self._ws.send(json.dumps({"op": "unsubscribe", "args": removed}))

    async def _heartbeat_loop(self, ws: Any, stop_event: asyncio.Event) -> None:
        while not stop_event.is_set():
            try:
                await asyncio.wait_for(stop_event.wait(), timeout=self.heartbeat_interval)
                break
            except asyncio.TimeoutError:
                await ws.send(json.dumps({"op": "ping"}))
                self._pings_sent += 1

    async def _dispatch_message(self, payload: Dict[str, Any]) -> None:
        if self.message_queue.full():
            try:
                self.message_queue.get_nowait()
            except asyncio.QueueEmpty:
                pass
        self.message_queue.put_nowait(payload)

        if self.on_message is not None:
            result = self.on_message(payload)
            if inspect.isawaitable(result):
                await result

    async def _receive_loop(self, ws: Any, stop_event: asyncio.Event) -> None:
        while not stop_event.is_set():
            raw = await ws.recv()
            try:
                payload = json.loads(raw)
            except (TypeError, json.JSONDecodeError):
                continue

            self._messages_received += 1
            self._last_message_at = datetime.now(timezone.utc).isoformat()
            if isinstance(payload, dict):
                await self._dispatch_message(payload)

    async def run(self) -> None:
        """Connect to Bybit WebSocket and run heartbeat/receiver loops until stopped."""
        if self._stop_event is None:
            self._stop_event = asyncio.Event()
        stop_event = self._stop_event
        delay = self.reconnect_delay

        while not stop_event.is_set():
            try:
                async with connect(self.ws_url, ping_interval=None) as ws:
                    self._ws = ws
                    self._connected = True
                    self._last_error = None
                    delay = self.reconnect_delay

                    if self.topics:
                        await ws.send(json.dumps({"op": "subscribe", "args": list(self.topics)}))

                    hb_task = asyncio.create_task(self._heartbeat_loop(ws, stop_event))
                    rx_task = asyncio.create_task(self._receive_loop(ws, stop_event))
                    try:
                        done, pending = await asyncio.wait(
                            {hb_task, rx_task},
                            return_when=asyncio.FIRST_COMPLETED,
                        )
                        for task in pending:
                            task.cancel()
                        await asyncio.gather(*pending, return_exceptions=True)
                        for task in done:
                            exc = task.exception()
                            if exc is not None and not isinstance(exc, asyncio.CancelledError):
                                raise exc
                    finally:
                        self._ws = None
                        self._connected = False
            except asyncio.CancelledError:
                self._connected = False
                self._ws = None
                raise
            except Exception as e:
                self._connected = False
                self._ws = None
                self._last_error = str(e)
                M_Log.F_Add_Log("alert", "WebSocketStreamError", f"{self.ws_url}: {e}")
                if stop_event.is_set():
                    break
                try:
                    await asyncio.wait_for(stop_event.wait(), timeout=delay)
                    break
                except asyncio.TimeoutError:
                    delay = min(self.max_reconnect_delay, delay * 2)

    async def start(self) -> asyncio.Task[None]:
        """Start the WebSocket manager in a background asyncio task."""
        if self._task is not None and not self._task.done():
            return self._task
        self._stop_event = asyncio.Event()
        self._task = asyncio.create_task(self.run())
        return self._task

    async def stop(self) -> None:
        """Stop the WebSocket manager and close any open socket."""
        if self._stop_event is not None:
            self._stop_event.set()
        if self._ws is not None:
            try:
                await self._ws.close()
            except Exception as e:
                M_Log.F_Add_Log("alert", "WebSocketCloseError", str(e))
        if self._task is not None and not self._task.done():
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
        self._task = None
        self._ws = None
        self._connected = False
