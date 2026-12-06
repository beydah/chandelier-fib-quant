"""SQLite-backed structured logging and exception handling utilities."""

from contextlib import closing
from datetime import datetime, timedelta, timezone
import functools
import traceback
from typing import Any, Callable, Dict, List, Optional, TypeVar

from bybit_scanner.core import database as db

VALID_LOG_TYPES = frozenset({"error", "alert", "transaction", "info", "warning"})
_F = TypeVar("_F", bound=Callable[..., Any])


def error_handler(title: str) -> Callable[[_F], _F]:
    """Decorator to catch and log exceptions into SQLite automatically."""

    def decorator(func: _F) -> _F:
        @functools.wraps(func)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            try:
                return func(*args, **kwargs)
            except Exception as exc:
                stack = traceback.format_exc()
                add_log("error", title, f"Exception in {func.__name__}: {exc}\n{stack}")
                return None

        return wrapper  # type: ignore[return-value]

    return decorator


def add_log(
    log_type: str,
    title: str,
    description: str,
    timestamp: Optional[datetime] = None,
    db_path: Optional[str] = None,
) -> bool:
    """Persist a structured log entry into SQLite."""
    normalized_type = str(log_type).strip().lower()
    if normalized_type not in VALID_LOG_TYPES:
        return False
    if not title:
        return False

    ts = timestamp if timestamp is not None else datetime.now(timezone.utc)
    ts_str = ts.isoformat()

    try:
        with db.write_transaction(db_path=db_path) as conn:
            cursor = conn.cursor()
            cursor.execute(
                "INSERT INTO logs (type, title, description, timestamp) VALUES (?, ?, ?, ?)",
                (normalized_type, str(title), str(description), ts_str),
            )
        return True
    except Exception as exc:
        print(f"Error adding log: {exc}")
        return False


def get_logs(
    limit: int = 100,
    log_type: Optional[str] = None,
    date: Optional[str] = None,
    db_path: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Retrieve recent structured logs ordered from newest to oldest."""
    bounded_limit = max(1, min(int(limit), 1000))
    base_sql = "SELECT id, type, title, description, timestamp FROM logs"
    clauses: List[str] = []
    params: List[Any] = []

    if log_type:
        clauses.append("type = ?")
        params.append(str(log_type).strip().lower())
    if date:
        clauses.append("timestamp LIKE ?")
        params.append(f"{date}%")

    where_sql = f" WHERE {' AND '.join(clauses)}" if clauses else ""
    query = f"{base_sql}{where_sql} ORDER BY id DESC LIMIT ?"
    params.append(bounded_limit)

    with closing(db.get_connection(db_path=db_path)) as conn:
        cursor = conn.cursor()
        cursor.execute(query, tuple(params))
        rows = cursor.fetchall()

    return [
        {
            "id": row["id"],
            "type": row["type"],
            "title": row["title"],
            "description": row["description"],
            "timestamp": row["timestamp"],
        }
        for row in rows
    ]


def delete_historical_logs(days_ago: int, db_path: Optional[str] = None) -> bool:
    """Delete log entries older than `days_ago` days."""
    if not isinstance(days_ago, int) or days_ago < 0:
        return False
    if days_ago == 0:
        return True

    try:
        cutoff = (datetime.now(timezone.utc) - timedelta(days=days_ago)).isoformat()
        with db.write_transaction(db_path=db_path) as conn:
            cursor = conn.cursor()
            cursor.execute("DELETE FROM logs WHERE timestamp < ?", (cutoff,))
        return True
    except Exception as exc:
        print(f"Error deleting historical logs: {exc}")
        return False
