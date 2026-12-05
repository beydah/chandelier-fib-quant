# ----- HEADER --------------------------------------------------
# File: database.py
# Description: SQLite WAL database access layer, KV helpers, and signal persistence.

# ----- LIBRARY --------------------------------------------------

from contextlib import closing, contextmanager
from datetime import datetime, timezone
import json
import os
import sqlite3
from threading import Lock
from typing import Any, Dict, Iterator, List, Optional

# ----- CONSTANT --------------------------------------------------

DB_NAME = "bot_data.db"
DEFAULT_DB_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(__file__))),
    "data",
    DB_NAME,
)
DB_PATH = os.getenv("BYBIT_DB_PATH") or DEFAULT_DB_PATH

ALLOWED_KV_TABLES = frozenset({"settings", "messages"})

DEFAULT_SETTINGS: Dict[str, Any] = {
    "parity": "USDT",
    "min_leverage": 10,
    "min_volume": 5000000,
    "zigzag_period": 10,
    "period_1": "15m",
    "period_2": "1h",
    "max_volume": 10000000000,
    "wait_time": 60,
}

DEFAULT_PERIODS: List[tuple] = [
    ("1m", 1),
    ("3m", 3),
    ("5m", 5),
    ("15m", 15),
    ("30m", 30),
    ("1h", 60),
    ("2h", 120),
    ("4h", 240),
    ("6h", 360),
    ("12h", 720),
    ("1d", "D"),
    ("1w", "W"),
]

_KV_SELECT_ONE = {
    "settings": "SELECT value FROM settings WHERE key = ?",
    "messages": "SELECT value FROM messages WHERE key = ?",
}
_KV_UPSERT = {
    "settings": "INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)",
    "messages": "INSERT OR REPLACE INTO messages (key, value) VALUES (?, ?)",
}
_KV_SELECT_ALL = {
    "settings": "SELECT key, value FROM settings",
    "messages": "SELECT key, value FROM messages",
}

_db_lock = Lock()

# ----- FUNCTION --------------------------------------------------


def get_db_path(db_path: Optional[str] = None) -> str:
    """Resolve the active SQLite database path with env and parameter overrides."""
    if db_path:
        return db_path
    env_path = os.getenv("BYBIT_DB_PATH")
    if env_path:
        return env_path
    return DB_PATH


def get_connection(db_path: Optional[str] = None) -> sqlite3.Connection:
    """Return a WAL-enabled, thread-safe SQLite connection."""
    resolved_path = get_db_path(db_path)
    if resolved_path != ":memory:":
        parent_dir = os.path.dirname(os.path.abspath(resolved_path))
        if parent_dir:
            os.makedirs(parent_dir, exist_ok=True)

    conn = sqlite3.connect(resolved_path, timeout=30.0, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA synchronous=NORMAL;")
    conn.execute("PRAGMA busy_timeout=30000;")
    return conn


@contextmanager
def write_transaction(db_path: Optional[str] = None) -> Iterator[sqlite3.Connection]:
    """Acquire the process lock and execute a BEGIN IMMEDIATE write transaction."""
    with _db_lock:
        with closing(get_connection(db_path=db_path)) as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                yield conn
                conn.commit()
            except Exception:
                conn.rollback()
                raise


def _validate_kv_table(table: str) -> str:
    """Ensure key-value helpers only access allowlisted tables."""
    if table not in ALLOWED_KV_TABLES:
        raise ValueError(
            f"Unsupported KV table: {table!r}. Allowed tables: {sorted(ALLOWED_KV_TABLES)}"
        )
    return table


def _to_float_or_none(value: Any) -> Optional[float]:
    """Convert numeric values to float, returning None for empty or sentinel inputs."""
    if value is None or value == "-":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def init_db(db_path: Optional[str] = None) -> None:
    """Initialize schema tables, indexes, and default seed records."""
    with write_transaction(db_path=db_path) as conn:
        cursor = conn.cursor()

        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT
            )
            """
        )

        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS periods (
                name TEXT PRIMARY KEY,
                seconds INTEGER
            )
            """
        )

        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                type TEXT,
                title TEXT,
                description TEXT,
                timestamp TEXT
            )
            """
        )

        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                user_id TEXT PRIMARY KEY,
                user_name TEXT,
                user_type BOOLEAN,
                user_active BOOLEAN,
                user_add_date TEXT
            )
            """
        )

        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS messages (
                key TEXT PRIMARY KEY,
                value TEXT
            )
            """
        )

        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS buttons (
                menu_name TEXT,
                button_text TEXT,
                command TEXT,
                PRIMARY KEY (menu_name, button_text)
            )
            """
        )

        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS signals (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                symbol TEXT NOT NULL,
                period TEXT NOT NULL,
                direction TEXT NOT NULL,
                price REAL,
                stop_loss REAL,
                take_profit REAL,
                volume REAL,
                pattern TEXT,
                fib_levels TEXT,
                reason TEXT,
                risk_reward REAL,
                created_at TEXT NOT NULL
            )
            """
        )

        cursor.execute(
            "CREATE INDEX IF NOT EXISTS idx_signals_symbol_direction ON signals (symbol, direction)"
        )

        for key, value in DEFAULT_SETTINGS.items():
            cursor.execute(
                "INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)",
                (key, json.dumps(value, ensure_ascii=False)),
            )

        cursor.executemany(
            "INSERT OR IGNORE INTO periods (name, seconds) VALUES (?, ?)",
            DEFAULT_PERIODS,
        )


def kv_get(table: str, key: str, default: Any = None, db_path: Optional[str] = None) -> Any:
    """Get a JSON-decoded value from an allowlisted key-value table."""
    safe_table = _validate_kv_table(table)
    with closing(get_connection(db_path=db_path)) as conn:
        cursor = conn.cursor()
        cursor.execute(_KV_SELECT_ONE[safe_table], (key,))
        row = cursor.fetchone()

    if row is None:
        return default
    try:
        return json.loads(row[0])
    except (json.JSONDecodeError, TypeError):
        return row[0]


def kv_set(table: str, key: str, value: Any, db_path: Optional[str] = None) -> None:
    """Set a JSON-encoded value in an allowlisted key-value table."""
    safe_table = _validate_kv_table(table)
    val_str = json.dumps(value, ensure_ascii=False)
    with write_transaction(db_path=db_path) as conn:
        cursor = conn.cursor()
        cursor.execute(_KV_UPSERT[safe_table], (key, val_str))


def kv_get_all(table: str, db_path: Optional[str] = None) -> Dict[str, Any]:
    """Get all key-value pairs from an allowlisted table."""
    safe_table = _validate_kv_table(table)
    with closing(get_connection(db_path=db_path)) as conn:
        cursor = conn.cursor()
        cursor.execute(_KV_SELECT_ALL[safe_table])
        rows = cursor.fetchall()

    result: Dict[str, Any] = {}
    for row in rows:
        try:
            result[row["key"]] = json.loads(row["value"])
        except (json.JSONDecodeError, TypeError):
            result[row["key"]] = row["value"]
    return result


def save_signal(
    symbol: str,
    period: str,
    direction: str,
    price: Any = None,
    stop_loss: Any = None,
    take_profit: Any = None,
    volume: Any = None,
    pattern: Optional[str] = None,
    fib_levels: Optional[Dict[str, Any]] = None,
    reason: Optional[str] = None,
    risk_reward: Any = None,
    created_at: Optional[str] = None,
    db_path: Optional[str] = None,
) -> int:
    """Persist a generated trading signal into the SQLite signals table."""
    timestamp = created_at or datetime.now(timezone.utc).isoformat()
    fib_json = json.dumps(fib_levels, ensure_ascii=False) if fib_levels is not None else None

    with write_transaction(db_path=db_path) as conn:
        cursor = conn.cursor()
        cursor.execute(
            """
            INSERT INTO signals (
                symbol, period, direction, price, stop_loss, take_profit,
                volume, pattern, fib_levels, reason, risk_reward, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                str(symbol).upper(),
                str(period),
                str(direction).upper(),
                _to_float_or_none(price),
                _to_float_or_none(stop_loss),
                _to_float_or_none(take_profit),
                _to_float_or_none(volume),
                pattern,
                fib_json,
                reason,
                _to_float_or_none(risk_reward),
                timestamp,
            ),
        )
        return int(cursor.lastrowid or 0)


def get_recent_signals(
    limit: int = 50,
    symbol: Optional[str] = None,
    direction: Optional[str] = None,
    db_path: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Query recent persisted signals ordered from newest to oldest."""
    bounded_limit = max(1, min(int(limit), 1000))
    base_sql = (
        "SELECT id, symbol, period, direction, price, stop_loss, take_profit, "
        "volume, pattern, fib_levels, reason, risk_reward, created_at FROM signals"
    )
    if symbol and direction:
        query = base_sql + " WHERE symbol = ? AND direction = ? ORDER BY id DESC LIMIT ?"
        params: tuple = (symbol.upper(), direction.upper(), bounded_limit)
    elif symbol:
        query = base_sql + " WHERE symbol = ? ORDER BY id DESC LIMIT ?"
        params = (symbol.upper(), bounded_limit)
    elif direction:
        query = base_sql + " WHERE direction = ? ORDER BY id DESC LIMIT ?"
        params = (direction.upper(), bounded_limit)
    else:
        query = base_sql + " ORDER BY id DESC LIMIT ?"
        params = (bounded_limit,)

    with closing(get_connection(db_path=db_path)) as conn:
        cursor = conn.cursor()
        cursor.execute(query, params)
        rows = cursor.fetchall()

    signals: List[Dict[str, Any]] = []
    for row in rows:
        raw_fib = row["fib_levels"]
        parsed_fib: Optional[Dict[str, Any]] = None
        if raw_fib:
            try:
                parsed_fib = json.loads(raw_fib)
            except (json.JSONDecodeError, TypeError):
                parsed_fib = None
        signals.append(
            {
                "id": row["id"],
                "symbol": row["symbol"],
                "period": row["period"],
                "direction": row["direction"],
                "price": row["price"],
                "stop_loss": row["stop_loss"],
                "take_profit": row["take_profit"],
                "volume": row["volume"],
                "pattern": row["pattern"],
                "fib_levels": parsed_fib,
                "reason": row["reason"],
                "risk_reward": row["risk_reward"],
                "created_at": row["created_at"],
            }
        )
    return signals


# Initialize DB on module import
init_db()
