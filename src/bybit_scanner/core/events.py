"""Thread-safe and asyncio-compatible in-process EventBus for live SSE streaming."""

from __future__ import annotations

import asyncio
from collections import deque
from contextlib import suppress
from datetime import datetime, timezone
import threading
from typing import Any, Deque, Dict, List, Optional, Tuple
import uuid


def _enqueue_nowait(queue: asyncio.Queue[Dict[str, Any]], event: Dict[str, Any]) -> None:
    """Push an event into a bounded asyncio.Queue, dropping the oldest entry if full."""
    try:
        queue.put_nowait(event)
    except asyncio.QueueFull:
        with suppress(asyncio.QueueEmpty):
            queue.get_nowait()
        with suppress(asyncio.QueueFull):
            queue.put_nowait(event)


class EventBus:
    """Thread-safe pub/sub event bus bridging sync scanner threads and async SSE streams."""

    def __init__(self, max_history: int = 200, subscriber_queue_size: int = 256) -> None:
        self._lock = threading.Lock()
        self._history: Deque[Dict[str, Any]] = deque(maxlen=max(1, int(max_history)))
        self._subscriber_queue_size = max(1, int(subscriber_queue_size))
        self._subscribers: Dict[int, Tuple[asyncio.AbstractEventLoop, asyncio.Queue[Dict[str, Any]]]] = {}

    @property
    def subscriber_count(self) -> int:
        """Return the number of active subscribed async queues."""
        with self._lock:
            return len(self._subscribers)

    def publish(self, event_type: str, data: Optional[Any] = None) -> Dict[str, Any]:
        """Publish an event from any thread or coroutine to history and all live subscribers."""
        clean_type = str(event_type or "message").strip() or "message"
        payload: Any = dict(data) if isinstance(data, dict) else (data if data is not None else {})
        event: Dict[str, Any] = {
            "id": uuid.uuid4().hex[:16],
            "event": clean_type,
            "type": clean_type,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "data": payload,
        }

        with self._lock:
            self._history.append(event)
            subscribers = list(self._subscribers.items())

        try:
            running_loop: Optional[asyncio.AbstractEventLoop] = asyncio.get_running_loop()
        except RuntimeError:
            running_loop = None

        stale_ids: List[int] = []
        for sub_id, (sub_loop, sub_queue) in subscribers:
            if sub_loop.is_closed():
                stale_ids.append(sub_id)
                continue
            if running_loop is sub_loop:
                _enqueue_nowait(sub_queue, event)
            else:
                try:
                    sub_loop.call_soon_threadsafe(_enqueue_nowait, sub_queue, event)
                except RuntimeError:
                    stale_ids.append(sub_id)

        if stale_ids:
            with self._lock:
                for sub_id in stale_ids:
                    self._subscribers.pop(sub_id, None)

        return event

    def subscribe(self, maxsize: Optional[int] = None) -> asyncio.Queue[Dict[str, Any]]:
        """Register a new async subscriber queue bound to the caller's running event loop."""
        loop = asyncio.get_running_loop()
        q_size = max(1, int(maxsize)) if maxsize is not None else self._subscriber_queue_size
        queue: asyncio.Queue[Dict[str, Any]] = asyncio.Queue(maxsize=q_size)
        with self._lock:
            self._subscribers[id(queue)] = (loop, queue)
        return queue

    def unsubscribe(self, queue: asyncio.Queue[Dict[str, Any]]) -> None:
        """Remove a previously subscribed queue from the EventBus."""
        with self._lock:
            self._subscribers.pop(id(queue), None)

    def recent_events(
        self,
        limit: int = 50,
        event_type: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """Return up to `limit` recent events in chronological order."""
        if limit <= 0:
            return []
        with self._lock:
            items = list(self._history)
        if event_type:
            clean_type = str(event_type).strip()
            items = [item for item in items if item.get("type") == clean_type]
        return items[-int(limit) :]

    def clear(self) -> None:
        """Clear buffered event history and subscriber registrations."""
        with self._lock:
            self._history.clear()
            self._subscribers.clear()


_bus_lock = threading.Lock()
_event_bus: Optional[EventBus] = None


def get_event_bus() -> EventBus:
    """Return the process-wide EventBus singleton."""
    global _event_bus
    with _bus_lock:
        if _event_bus is None:
            _event_bus = EventBus()
        return _event_bus


def reset_event_bus() -> None:
    """Reset the process-wide EventBus singleton (primarily for tests)."""
    global _event_bus
    with _bus_lock:
        if _event_bus is not None:
            _event_bus.clear()
        _event_bus = None


__all__ = ["EventBus", "get_event_bus", "reset_event_bus"]
