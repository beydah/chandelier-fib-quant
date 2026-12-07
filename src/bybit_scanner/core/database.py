"""SQLite WAL database access layer, KV helpers, and signal persistence."""

from contextlib import closing, contextmanager
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sqlite3
from threading import Lock
from typing import Any, Dict, Iterator, List, Optional

DB_NAME = "bot_data.db"
DEFAULT_DB_PATH = str(Path(__file__).resolve().parents[3] / "data" / DB_NAME)
DB_PATH = os.getenv("BYBIT_DB_PATH") or DEFAULT_DB_PATH

ALLOWED_KV_TABLES = frozenset({"settings", "messages"})

DEFAULT_SETTINGS: Dict[str, Any] = {
    "parity": "USDT",
    "min_leverage": 10,
    "min_volume": 5000000,
    "max_volume": 10000000000,
    "zigzag_period": 10,
    "period_1": "15m",
    "period_2": "1h",
    "wait_time": 60,
    "mtf_enabled": True,
    "ws_trigger_enabled": True,
    "strategy_version": "v3",
    "trailing_stop_enabled": True,
    "auto_execute_signals": False,
    "default_exchange": "bybit",
    "default_market_type": "swap",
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

        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS execution_orders (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                client_order_id TEXT UNIQUE NOT NULL,
                exchange_order_id TEXT,
                exchange TEXT NOT NULL,
                ccxt_exchange_id TEXT,
                market_type TEXT NOT NULL DEFAULT 'swap',
                mode TEXT NOT NULL DEFAULT 'paper',
                symbol TEXT NOT NULL,
                ccxt_symbol TEXT,
                direction TEXT NOT NULL,
                side TEXT NOT NULL,
                order_type TEXT NOT NULL DEFAULT 'market',
                status TEXT NOT NULL,
                quantity REAL NOT NULL,
                entry_price REAL,
                executed_price REAL,
                notional_usd REAL,
                stop_loss REAL,
                take_profit REAL,
                leverage INTEGER,
                sl_order_id TEXT,
                tp_order_id TEXT,
                realized_pnl_usd REAL NOT NULL DEFAULT 0.0,
                reason TEXT,
                raw_response TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
        cursor.execute(
            "CREATE INDEX IF NOT EXISTS idx_execution_orders_exchange_symbol "
            "ON execution_orders (exchange, symbol)"
        )
        cursor.execute(
            "CREATE INDEX IF NOT EXISTS idx_execution_orders_status ON execution_orders (status)"
        )

        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS execution_positions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                position_key TEXT UNIQUE NOT NULL,
                exchange TEXT NOT NULL,
                ccxt_exchange_id TEXT,
                market_type TEXT NOT NULL DEFAULT 'swap',
                mode TEXT NOT NULL DEFAULT 'paper',
                symbol TEXT NOT NULL,
                ccxt_symbol TEXT,
                direction TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'OPEN',
                quantity REAL NOT NULL,
                entry_price REAL NOT NULL,
                notional_usd REAL NOT NULL,
                stop_loss REAL,
                take_profit REAL,
                leverage INTEGER,
                client_order_id TEXT,
                realized_pnl_usd REAL NOT NULL DEFAULT 0.0,
                opened_at TEXT NOT NULL,
                closed_at TEXT,
                updated_at TEXT NOT NULL
            )
            """
        )
        cursor.execute(
            "CREATE INDEX IF NOT EXISTS idx_execution_positions_status_mode "
            "ON execution_positions (status, mode)"
        )
        cursor.execute(
            "CREATE INDEX IF NOT EXISTS idx_execution_positions_exchange_symbol "
            "ON execution_positions (exchange, symbol)"
        )

        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS v3_profiles (
                symbol TEXT PRIMARY KEY,
                chandelier_atr_mult REAL NOT NULL,
                breakeven_r REAL NOT NULL,
                trailing_entry_offset_pct REAL NOT NULL,
                source TEXT NOT NULL DEFAULT 'sqlite',
                updated_at TEXT NOT NULL
            )
            """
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


def _row_to_execution_order(row: sqlite3.Row) -> Dict[str, Any]:
    """Convert a SQLite execution_orders row into a JSON-serializable dictionary."""
    raw_payload = row["raw_response"]
    parsed_raw: Optional[Any] = None
    if raw_payload:
        try:
            parsed_raw = json.loads(raw_payload)
        except (json.JSONDecodeError, TypeError):
            parsed_raw = raw_payload

    return {
        "id": row["id"],
        "client_order_id": row["client_order_id"],
        "exchange_order_id": row["exchange_order_id"],
        "exchange": row["exchange"],
        "ccxt_exchange_id": row["ccxt_exchange_id"],
        "market_type": row["market_type"],
        "mode": row["mode"],
        "symbol": row["symbol"],
        "ccxt_symbol": row["ccxt_symbol"],
        "direction": row["direction"],
        "side": row["side"],
        "order_type": row["order_type"],
        "status": row["status"],
        "quantity": row["quantity"],
        "entry_price": row["entry_price"],
        "executed_price": row["executed_price"],
        "notional_usd": row["notional_usd"],
        "stop_loss": row["stop_loss"],
        "take_profit": row["take_profit"],
        "leverage": row["leverage"],
        "sl_order_id": row["sl_order_id"],
        "tp_order_id": row["tp_order_id"],
        "realized_pnl_usd": row["realized_pnl_usd"],
        "reason": row["reason"],
        "raw_response": parsed_raw,
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def _row_to_execution_position(row: sqlite3.Row) -> Dict[str, Any]:
    """Convert a SQLite execution_positions row into a dictionary."""
    return {
        "id": row["id"],
        "position_key": row["position_key"],
        "exchange": row["exchange"],
        "ccxt_exchange_id": row["ccxt_exchange_id"],
        "market_type": row["market_type"],
        "mode": row["mode"],
        "symbol": row["symbol"],
        "ccxt_symbol": row["ccxt_symbol"],
        "direction": row["direction"],
        "status": row["status"],
        "quantity": row["quantity"],
        "entry_price": row["entry_price"],
        "notional_usd": row["notional_usd"],
        "stop_loss": row["stop_loss"],
        "take_profit": row["take_profit"],
        "leverage": row["leverage"],
        "client_order_id": row["client_order_id"],
        "realized_pnl_usd": row["realized_pnl_usd"],
        "opened_at": row["opened_at"],
        "closed_at": row["closed_at"],
        "updated_at": row["updated_at"],
    }


def get_order_by_client_id(
    client_order_id: str,
    db_path: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    """Fetch a persisted execution order by its unique client_order_id."""
    if not client_order_id:
        return None
    with closing(get_connection(db_path=db_path)) as conn:
        cursor = conn.cursor()
        cursor.execute(
            """
            SELECT id, client_order_id, exchange_order_id, exchange, ccxt_exchange_id,
                   market_type, mode, symbol, ccxt_symbol, direction, side, order_type,
                   status, quantity, entry_price, executed_price, notional_usd,
                   stop_loss, take_profit, leverage, sl_order_id, tp_order_id,
                   realized_pnl_usd, reason, raw_response, created_at, updated_at
            FROM execution_orders
            WHERE client_order_id = ?
            """,
            (str(client_order_id),),
        )
        row = cursor.fetchone()
    return _row_to_execution_order(row) if row is not None else None


def save_or_update_order(
    client_order_id: str,
    exchange: str,
    symbol: str,
    direction: str,
    side: str,
    quantity: float,
    status: str,
    market_type: str = "swap",
    mode: str = "paper",
    order_type: str = "market",
    ccxt_exchange_id: Optional[str] = None,
    ccxt_symbol: Optional[str] = None,
    exchange_order_id: Optional[str] = None,
    entry_price: Any = None,
    executed_price: Any = None,
    notional_usd: Any = None,
    stop_loss: Any = None,
    take_profit: Any = None,
    leverage: Optional[int] = None,
    sl_order_id: Optional[str] = None,
    tp_order_id: Optional[str] = None,
    realized_pnl_usd: Any = 0.0,
    reason: Optional[str] = None,
    raw_response: Optional[Any] = None,
    created_at: Optional[str] = None,
    updated_at: Optional[str] = None,
    db_path: Optional[str] = None,
) -> Dict[str, Any]:
    """Insert or update an execution order atomically keyed by client_order_id."""
    now_iso = datetime.now(timezone.utc).isoformat()
    created_ts = created_at or now_iso
    updated_ts = updated_at or now_iso
    raw_json = (
        json.dumps(raw_response, ensure_ascii=False, default=str)
        if raw_response is not None
        else None
    )
    pnl_val = _to_float_or_none(realized_pnl_usd)
    safe_pnl = pnl_val if pnl_val is not None else 0.0

    with write_transaction(db_path=db_path) as conn:
        cursor = conn.cursor()
        cursor.execute(
            """
            INSERT INTO execution_orders (
                client_order_id, exchange_order_id, exchange, ccxt_exchange_id,
                market_type, mode, symbol, ccxt_symbol, direction, side, order_type,
                status, quantity, entry_price, executed_price, notional_usd,
                stop_loss, take_profit, leverage, sl_order_id, tp_order_id,
                realized_pnl_usd, reason, raw_response, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(client_order_id) DO UPDATE SET
                exchange_order_id = COALESCE(excluded.exchange_order_id, execution_orders.exchange_order_id),
                exchange = excluded.exchange,
                ccxt_exchange_id = COALESCE(excluded.ccxt_exchange_id, execution_orders.ccxt_exchange_id),
                market_type = excluded.market_type,
                mode = excluded.mode,
                symbol = excluded.symbol,
                ccxt_symbol = COALESCE(excluded.ccxt_symbol, execution_orders.ccxt_symbol),
                direction = excluded.direction,
                side = excluded.side,
                order_type = excluded.order_type,
                status = excluded.status,
                quantity = excluded.quantity,
                entry_price = COALESCE(excluded.entry_price, execution_orders.entry_price),
                executed_price = COALESCE(excluded.executed_price, execution_orders.executed_price),
                notional_usd = COALESCE(excluded.notional_usd, execution_orders.notional_usd),
                stop_loss = COALESCE(excluded.stop_loss, execution_orders.stop_loss),
                take_profit = COALESCE(excluded.take_profit, execution_orders.take_profit),
                leverage = COALESCE(excluded.leverage, execution_orders.leverage),
                sl_order_id = COALESCE(excluded.sl_order_id, execution_orders.sl_order_id),
                tp_order_id = COALESCE(excluded.tp_order_id, execution_orders.tp_order_id),
                realized_pnl_usd = excluded.realized_pnl_usd,
                reason = COALESCE(excluded.reason, execution_orders.reason),
                raw_response = COALESCE(excluded.raw_response, execution_orders.raw_response),
                updated_at = excluded.updated_at
            """,
            (
                str(client_order_id),
                exchange_order_id,
                str(exchange).strip().lower(),
                ccxt_exchange_id,
                str(market_type).strip().lower(),
                str(mode).strip().lower(),
                str(symbol).strip().upper(),
                ccxt_symbol,
                str(direction).strip().upper(),
                str(side).strip().lower(),
                str(order_type).strip().lower(),
                str(status).strip().lower(),
                float(quantity),
                _to_float_or_none(entry_price),
                _to_float_or_none(executed_price),
                _to_float_or_none(notional_usd),
                _to_float_or_none(stop_loss),
                _to_float_or_none(take_profit),
                int(leverage) if leverage is not None else None,
                sl_order_id,
                tp_order_id,
                safe_pnl,
                reason,
                raw_json,
                created_ts,
                updated_ts,
            ),
        )
        cursor.execute(
            """
            SELECT id, client_order_id, exchange_order_id, exchange, ccxt_exchange_id,
                   market_type, mode, symbol, ccxt_symbol, direction, side, order_type,
                   status, quantity, entry_price, executed_price, notional_usd,
                   stop_loss, take_profit, leverage, sl_order_id, tp_order_id,
                   realized_pnl_usd, reason, raw_response, created_at, updated_at
            FROM execution_orders
            WHERE client_order_id = ?
            """,
            (str(client_order_id),),
        )
        row = cursor.fetchone()
    return _row_to_execution_order(row)


def list_execution_orders(
    limit: int = 50,
    exchange: Optional[str] = None,
    symbol: Optional[str] = None,
    status: Optional[str] = None,
    mode: Optional[str] = None,
    db_path: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Query recent persisted execution orders ordered newest first."""
    bounded_limit = max(1, min(int(limit), 1000))
    norm_exchange = exchange.strip().lower() if exchange else None
    norm_symbol = symbol.strip().upper() if symbol else None
    norm_status = status.strip().lower() if status else None
    norm_mode = mode.strip().lower() if mode else None

    with closing(get_connection(db_path=db_path)) as conn:
        cursor = conn.cursor()
        cursor.execute(
            """
            SELECT id, client_order_id, exchange_order_id, exchange, ccxt_exchange_id,
                   market_type, mode, symbol, ccxt_symbol, direction, side, order_type,
                   status, quantity, entry_price, executed_price, notional_usd,
                   stop_loss, take_profit, leverage, sl_order_id, tp_order_id,
                   realized_pnl_usd, reason, raw_response, created_at, updated_at
            FROM execution_orders
            WHERE (? IS NULL OR exchange = ?)
              AND (? IS NULL OR symbol = ?)
              AND (? IS NULL OR status = ?)
              AND (? IS NULL OR mode = ?)
            ORDER BY id DESC
            LIMIT ?
            """,
            (
                norm_exchange,
                norm_exchange,
                norm_symbol,
                norm_symbol,
                norm_status,
                norm_status,
                norm_mode,
                norm_mode,
                bounded_limit,
            ),
        )
        rows = cursor.fetchall()
    return [_row_to_execution_order(row) for row in rows]


def upsert_execution_position(
    position_key: str,
    exchange: str,
    symbol: str,
    direction: str,
    quantity: float,
    entry_price: float,
    notional_usd: float,
    market_type: str = "swap",
    mode: str = "paper",
    status: str = "OPEN",
    ccxt_exchange_id: Optional[str] = None,
    ccxt_symbol: Optional[str] = None,
    stop_loss: Any = None,
    take_profit: Any = None,
    leverage: Optional[int] = None,
    client_order_id: Optional[str] = None,
    realized_pnl_usd: Any = 0.0,
    opened_at: Optional[str] = None,
    closed_at: Optional[str] = None,
    updated_at: Optional[str] = None,
    db_path: Optional[str] = None,
) -> Dict[str, Any]:
    """Insert or update an execution position atomically keyed by position_key."""
    now_iso = datetime.now(timezone.utc).isoformat()
    opened_ts = opened_at or now_iso
    updated_ts = updated_at or now_iso
    pnl_val = _to_float_or_none(realized_pnl_usd)
    safe_pnl = pnl_val if pnl_val is not None else 0.0

    with write_transaction(db_path=db_path) as conn:
        cursor = conn.cursor()
        cursor.execute(
            """
            INSERT INTO execution_positions (
                position_key, exchange, ccxt_exchange_id, market_type, mode,
                symbol, ccxt_symbol, direction, status, quantity, entry_price,
                notional_usd, stop_loss, take_profit, leverage, client_order_id,
                realized_pnl_usd, opened_at, closed_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(position_key) DO UPDATE SET
                exchange = excluded.exchange,
                ccxt_exchange_id = COALESCE(excluded.ccxt_exchange_id, execution_positions.ccxt_exchange_id),
                market_type = excluded.market_type,
                mode = excluded.mode,
                symbol = excluded.symbol,
                ccxt_symbol = COALESCE(excluded.ccxt_symbol, execution_positions.ccxt_symbol),
                direction = excluded.direction,
                status = excluded.status,
                quantity = excluded.quantity,
                entry_price = excluded.entry_price,
                notional_usd = excluded.notional_usd,
                stop_loss = COALESCE(excluded.stop_loss, execution_positions.stop_loss),
                take_profit = COALESCE(excluded.take_profit, execution_positions.take_profit),
                leverage = COALESCE(excluded.leverage, execution_positions.leverage),
                client_order_id = COALESCE(excluded.client_order_id, execution_positions.client_order_id),
                realized_pnl_usd = excluded.realized_pnl_usd,
                closed_at = excluded.closed_at,
                updated_at = excluded.updated_at
            """,
            (
                str(position_key),
                str(exchange).strip().lower(),
                ccxt_exchange_id,
                str(market_type).strip().lower(),
                str(mode).strip().lower(),
                str(symbol).strip().upper(),
                ccxt_symbol,
                str(direction).strip().upper(),
                str(status).strip().upper(),
                float(quantity),
                float(entry_price),
                float(notional_usd),
                _to_float_or_none(stop_loss),
                _to_float_or_none(take_profit),
                int(leverage) if leverage is not None else None,
                client_order_id,
                safe_pnl,
                opened_ts,
                closed_at,
                updated_ts,
            ),
        )
        cursor.execute(
            """
            SELECT id, position_key, exchange, ccxt_exchange_id, market_type, mode,
                   symbol, ccxt_symbol, direction, status, quantity, entry_price,
                   notional_usd, stop_loss, take_profit, leverage, client_order_id,
                   realized_pnl_usd, opened_at, closed_at, updated_at
            FROM execution_positions
            WHERE position_key = ?
            """,
            (str(position_key),),
        )
        row = cursor.fetchone()
    return _row_to_execution_position(row)


def list_execution_positions(
    status: Optional[str] = "OPEN",
    exchange: Optional[str] = None,
    market_type: Optional[str] = None,
    mode: Optional[str] = None,
    symbol: Optional[str] = None,
    limit: int = 100,
    db_path: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """List persisted execution positions with optional status and market filters."""
    bounded_limit = max(1, min(int(limit), 1000))
    norm_status = status.strip().upper() if status else None
    norm_exchange = exchange.strip().lower() if exchange else None
    norm_market = market_type.strip().lower() if market_type else None
    norm_mode = mode.strip().lower() if mode else None
    norm_symbol = symbol.strip().upper() if symbol else None

    with closing(get_connection(db_path=db_path)) as conn:
        cursor = conn.cursor()
        cursor.execute(
            """
            SELECT id, position_key, exchange, ccxt_exchange_id, market_type, mode,
                   symbol, ccxt_symbol, direction, status, quantity, entry_price,
                   notional_usd, stop_loss, take_profit, leverage, client_order_id,
                   realized_pnl_usd, opened_at, closed_at, updated_at
            FROM execution_positions
            WHERE (? IS NULL OR status = ?)
              AND (? IS NULL OR exchange = ?)
              AND (? IS NULL OR market_type = ?)
              AND (? IS NULL OR mode = ?)
              AND (? IS NULL OR symbol = ?)
            ORDER BY id DESC
            LIMIT ?
            """,
            (
                norm_status,
                norm_status,
                norm_exchange,
                norm_exchange,
                norm_market,
                norm_market,
                norm_mode,
                norm_mode,
                norm_symbol,
                norm_symbol,
                bounded_limit,
            ),
        )
        rows = cursor.fetchall()
    return [_row_to_execution_position(row) for row in rows]


def close_execution_position(
    position_key: str,
    exit_price: Optional[float] = None,
    realized_pnl_usd: Optional[float] = None,
    closed_at: Optional[str] = None,
    db_path: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    """Mark an execution position as CLOSED and record realized PnL in USD."""
    now_iso = closed_at or datetime.now(timezone.utc).isoformat()
    with write_transaction(db_path=db_path) as conn:
        cursor = conn.cursor()
        cursor.execute(
            """
            SELECT id, position_key, exchange, ccxt_exchange_id, market_type, mode,
                   symbol, ccxt_symbol, direction, status, quantity, entry_price,
                   notional_usd, stop_loss, take_profit, leverage, client_order_id,
                   realized_pnl_usd, opened_at, closed_at, updated_at
            FROM execution_positions
            WHERE position_key = ?
            """,
            (str(position_key),),
        )
        existing = cursor.fetchone()
        if existing is None:
            return None

        computed_pnl = realized_pnl_usd
        if computed_pnl is None:
            if exit_price is not None:
                entry = float(existing["entry_price"])
                qty = float(existing["quantity"])
                if str(existing["direction"]).upper() == "SHORT":
                    computed_pnl = (entry - float(exit_price)) * qty
                else:
                    computed_pnl = (float(exit_price) - entry) * qty
            else:
                computed_pnl = float(existing["realized_pnl_usd"] or 0.0)

        cursor.execute(
            """
            UPDATE execution_positions
            SET status = 'CLOSED',
                realized_pnl_usd = ?,
                closed_at = ?,
                updated_at = ?
            WHERE position_key = ?
            """,
            (float(computed_pnl), now_iso, now_iso, str(position_key)),
        )
        cursor.execute(
            """
            SELECT id, position_key, exchange, ccxt_exchange_id, market_type, mode,
                   symbol, ccxt_symbol, direction, status, quantity, entry_price,
                   notional_usd, stop_loss, take_profit, leverage, client_order_id,
                   realized_pnl_usd, opened_at, closed_at, updated_at
            FROM execution_positions
            WHERE position_key = ?
            """,
            (str(position_key),),
        )
        updated = cursor.fetchone()
    return _row_to_execution_position(updated) if updated is not None else None


def get_daily_realized_pnl_usd(
    mode: Optional[str] = None,
    date_prefix: Optional[str] = None,
    db_path: Optional[str] = None,
) -> float:
    """Return cumulative realized PnL in USD for the specified UTC day (default today)."""
    day_prefix = date_prefix or datetime.now(timezone.utc).strftime("%Y-%m-%d")
    like_pattern = f"{day_prefix}%"
    norm_mode = mode.strip().lower() if mode else None

    with closing(get_connection(db_path=db_path)) as conn:
        cursor = conn.cursor()
        cursor.execute(
            """
            SELECT COALESCE(SUM(realized_pnl_usd), 0.0)
            FROM execution_positions
            WHERE status = 'CLOSED'
              AND COALESCE(closed_at, updated_at) LIKE ?
              AND (? IS NULL OR mode = ?)
            """,
            (like_pattern, norm_mode, norm_mode),
        )
        positions_pnl = float(cursor.fetchone()[0] or 0.0)

        cursor.execute(
            """
            SELECT COALESCE(SUM(o.realized_pnl_usd), 0.0)
            FROM execution_orders o
            WHERE o.realized_pnl_usd != 0.0
              AND o.created_at LIKE ?
              AND (? IS NULL OR o.mode = ?)
              AND NOT EXISTS (
                  SELECT 1 FROM execution_positions p
                  WHERE p.client_order_id = o.client_order_id
                    AND p.status = 'CLOSED'
              )
            """,
            (like_pattern, norm_mode, norm_mode),
        )
        orders_pnl = float(cursor.fetchone()[0] or 0.0)

    return round(positions_pnl + orders_pnl, 8)


def _ensure_v3_profiles_schema(cursor: sqlite3.Cursor) -> None:
    """Create the v3_profiles table if it does not yet exist in the active database."""
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS v3_profiles (
            symbol TEXT PRIMARY KEY,
            chandelier_atr_mult REAL NOT NULL,
            breakeven_r REAL NOT NULL,
            trailing_entry_offset_pct REAL NOT NULL,
            source TEXT NOT NULL DEFAULT 'sqlite',
            updated_at TEXT NOT NULL
        )
        """
    )


def _row_to_v3_profile(row: sqlite3.Row) -> Dict[str, Any]:
    """Convert a SQLite v3_profiles row into a dictionary."""
    return {
        "symbol": row["symbol"],
        "chandelier_atr_mult": float(row["chandelier_atr_mult"]),
        "breakeven_r": float(row["breakeven_r"]),
        "trailing_entry_offset_pct": float(row["trailing_entry_offset_pct"]),
        "source": str(row["source"] or "sqlite"),
        "updated_at": row["updated_at"],
    }


def get_v3_profile(
    symbol: str,
    db_path: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    """Fetch a persisted symbol-level v3 profile override from SQLite."""
    norm_symbol = str(symbol or "").strip().upper()
    if not norm_symbol:
        return None
    with closing(get_connection(db_path=db_path)) as conn:
        cursor = conn.cursor()
        try:
            cursor.execute(
                """
                SELECT symbol, chandelier_atr_mult, breakeven_r,
                       trailing_entry_offset_pct, source, updated_at
                FROM v3_profiles
                WHERE symbol = ?
                """,
                (norm_symbol,),
            )
            row = cursor.fetchone()
        except sqlite3.OperationalError:
            return None
    return _row_to_v3_profile(row) if row is not None else None


def list_v3_profiles_db(
    db_path: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """List all persisted symbol-level v3 profile overrides from SQLite."""
    with closing(get_connection(db_path=db_path)) as conn:
        cursor = conn.cursor()
        try:
            cursor.execute(
                """
                SELECT symbol, chandelier_atr_mult, breakeven_r,
                       trailing_entry_offset_pct, source, updated_at
                FROM v3_profiles
                ORDER BY symbol ASC
                """
            )
            rows = cursor.fetchall()
        except sqlite3.OperationalError:
            return []
    return [_row_to_v3_profile(row) for row in rows]


def upsert_v3_profile(
    symbol: str,
    chandelier_atr_mult: float,
    breakeven_r: float,
    trailing_entry_offset_pct: float,
    source: str = "sqlite",
    db_path: Optional[str] = None,
) -> Dict[str, Any]:
    """Insert or update a symbol-level v3 profile override atomically in SQLite."""
    norm_symbol = str(symbol or "").strip().upper()
    if not norm_symbol:
        raise ValueError("symbol must not be empty")
    now_iso = datetime.now(timezone.utc).isoformat()
    norm_source = str(source or "sqlite").strip() or "sqlite"

    with write_transaction(db_path=db_path) as conn:
        cursor = conn.cursor()
        _ensure_v3_profiles_schema(cursor)
        cursor.execute(
            """
            INSERT INTO v3_profiles (
                symbol, chandelier_atr_mult, breakeven_r,
                trailing_entry_offset_pct, source, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(symbol) DO UPDATE SET
                chandelier_atr_mult = excluded.chandelier_atr_mult,
                breakeven_r = excluded.breakeven_r,
                trailing_entry_offset_pct = excluded.trailing_entry_offset_pct,
                source = excluded.source,
                updated_at = excluded.updated_at
            """,
            (
                norm_symbol,
                float(chandelier_atr_mult),
                float(breakeven_r),
                float(trailing_entry_offset_pct),
                norm_source,
                now_iso,
            ),
        )
        cursor.execute(
            """
            SELECT symbol, chandelier_atr_mult, breakeven_r,
                   trailing_entry_offset_pct, source, updated_at
            FROM v3_profiles
            WHERE symbol = ?
            """,
            (norm_symbol,),
        )
        row = cursor.fetchone()
    return _row_to_v3_profile(row)


def delete_v3_profile(
    symbol: str,
    db_path: Optional[str] = None,
) -> bool:
    """Delete a persisted symbol-level v3 profile override from SQLite."""
    norm_symbol = str(symbol or "").strip().upper()
    if not norm_symbol:
        return False
    with write_transaction(db_path=db_path) as conn:
        cursor = conn.cursor()
        _ensure_v3_profiles_schema(cursor)
        cursor.execute("DELETE FROM v3_profiles WHERE symbol = ?", (norm_symbol,))
        return cursor.rowcount > 0


def apply_reconciliation_updates(
    *,
    order_upserts: Optional[List[Dict[str, Any]]] = None,
    position_upserts: Optional[List[Dict[str, Any]]] = None,
    position_closes: Optional[List[Dict[str, Any]]] = None,
    db_path: Optional[str] = None,
) -> Dict[str, int]:
    """Atomically apply order and position reconciliation updates in a single WAL transaction."""
    orders_list = list(order_upserts or [])
    pos_upserts_list = list(position_upserts or [])
    pos_closes_list = list(position_closes or [])

    if not orders_list and not pos_upserts_list and not pos_closes_list:
        return {"orders_updated": 0, "positions_upserted": 0, "positions_closed": 0}

    now_iso = datetime.now(timezone.utc).isoformat()
    orders_updated = 0
    positions_upserted = 0
    positions_closed = 0

    with write_transaction(db_path=db_path) as conn:
        cursor = conn.cursor()

        for item in orders_list:
            raw_resp = item.get("raw_response")
            raw_json = (
                json.dumps(raw_resp, ensure_ascii=False, default=str)
                if raw_resp is not None
                else None
            )
            pnl_val = _to_float_or_none(item.get("realized_pnl_usd"))
            safe_pnl = pnl_val if pnl_val is not None else 0.0
            created_ts = item.get("created_at") or now_iso
            updated_ts = item.get("updated_at") or now_iso
            cursor.execute(
                """
                INSERT INTO execution_orders (
                    client_order_id, exchange_order_id, exchange, ccxt_exchange_id,
                    market_type, mode, symbol, ccxt_symbol, direction, side, order_type,
                    status, quantity, entry_price, executed_price, notional_usd,
                    stop_loss, take_profit, leverage, sl_order_id, tp_order_id,
                    realized_pnl_usd, reason, raw_response, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(client_order_id) DO UPDATE SET
                    exchange_order_id = COALESCE(excluded.exchange_order_id, execution_orders.exchange_order_id),
                    exchange = excluded.exchange,
                    ccxt_exchange_id = COALESCE(excluded.ccxt_exchange_id, execution_orders.ccxt_exchange_id),
                    market_type = excluded.market_type,
                    mode = excluded.mode,
                    symbol = excluded.symbol,
                    ccxt_symbol = COALESCE(excluded.ccxt_symbol, execution_orders.ccxt_symbol),
                    direction = excluded.direction,
                    side = excluded.side,
                    order_type = excluded.order_type,
                    status = excluded.status,
                    quantity = excluded.quantity,
                    entry_price = COALESCE(excluded.entry_price, execution_orders.entry_price),
                    executed_price = COALESCE(excluded.executed_price, execution_orders.executed_price),
                    notional_usd = COALESCE(excluded.notional_usd, execution_orders.notional_usd),
                    stop_loss = COALESCE(excluded.stop_loss, execution_orders.stop_loss),
                    take_profit = COALESCE(excluded.take_profit, execution_orders.take_profit),
                    leverage = COALESCE(excluded.leverage, execution_orders.leverage),
                    sl_order_id = COALESCE(excluded.sl_order_id, execution_orders.sl_order_id),
                    tp_order_id = COALESCE(excluded.tp_order_id, execution_orders.tp_order_id),
                    realized_pnl_usd = excluded.realized_pnl_usd,
                    reason = COALESCE(excluded.reason, execution_orders.reason),
                    raw_response = COALESCE(excluded.raw_response, execution_orders.raw_response),
                    updated_at = excluded.updated_at
                """,
                (
                    str(item["client_order_id"]),
                    item.get("exchange_order_id"),
                    str(item["exchange"]).strip().lower(),
                    item.get("ccxt_exchange_id"),
                    str(item.get("market_type") or "swap").strip().lower(),
                    str(item.get("mode") or "paper").strip().lower(),
                    str(item["symbol"]).strip().upper(),
                    item.get("ccxt_symbol"),
                    str(item["direction"]).strip().upper(),
                    str(item["side"]).strip().lower(),
                    str(item.get("order_type") or "market").strip().lower(),
                    str(item["status"]).strip().lower(),
                    float(item["quantity"]),
                    _to_float_or_none(item.get("entry_price")),
                    _to_float_or_none(item.get("executed_price")),
                    _to_float_or_none(item.get("notional_usd")),
                    _to_float_or_none(item.get("stop_loss")),
                    _to_float_or_none(item.get("take_profit")),
                    int(item["leverage"]) if item.get("leverage") is not None else None,
                    item.get("sl_order_id"),
                    item.get("tp_order_id"),
                    safe_pnl,
                    item.get("reason"),
                    raw_json,
                    created_ts,
                    updated_ts,
                ),
            )
            orders_updated += 1

        for pos in pos_upserts_list:
            pnl_val = _to_float_or_none(pos.get("realized_pnl_usd"))
            safe_pnl = pnl_val if pnl_val is not None else 0.0
            opened_ts = pos.get("opened_at") or now_iso
            updated_ts = pos.get("updated_at") or now_iso
            cursor.execute(
                """
                INSERT INTO execution_positions (
                    position_key, exchange, ccxt_exchange_id, market_type, mode,
                    symbol, ccxt_symbol, direction, status, quantity, entry_price,
                    notional_usd, stop_loss, take_profit, leverage, client_order_id,
                    realized_pnl_usd, opened_at, closed_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(position_key) DO UPDATE SET
                    exchange = excluded.exchange,
                    ccxt_exchange_id = COALESCE(excluded.ccxt_exchange_id, execution_positions.ccxt_exchange_id),
                    market_type = excluded.market_type,
                    mode = excluded.mode,
                    symbol = excluded.symbol,
                    ccxt_symbol = COALESCE(excluded.ccxt_symbol, execution_positions.ccxt_symbol),
                    direction = excluded.direction,
                    status = excluded.status,
                    quantity = excluded.quantity,
                    entry_price = excluded.entry_price,
                    notional_usd = excluded.notional_usd,
                    stop_loss = COALESCE(excluded.stop_loss, execution_positions.stop_loss),
                    take_profit = COALESCE(excluded.take_profit, execution_positions.take_profit),
                    leverage = COALESCE(excluded.leverage, execution_positions.leverage),
                    client_order_id = COALESCE(excluded.client_order_id, execution_positions.client_order_id),
                    realized_pnl_usd = excluded.realized_pnl_usd,
                    closed_at = excluded.closed_at,
                    updated_at = excluded.updated_at
                """,
                (
                    str(pos["position_key"]),
                    str(pos["exchange"]).strip().lower(),
                    pos.get("ccxt_exchange_id"),
                    str(pos.get("market_type") or "swap").strip().lower(),
                    str(pos.get("mode") or "paper").strip().lower(),
                    str(pos["symbol"]).strip().upper(),
                    pos.get("ccxt_symbol"),
                    str(pos["direction"]).strip().upper(),
                    str(pos.get("status") or "OPEN").strip().upper(),
                    float(pos["quantity"]),
                    float(pos["entry_price"]),
                    float(pos["notional_usd"]),
                    _to_float_or_none(pos.get("stop_loss")),
                    _to_float_or_none(pos.get("take_profit")),
                    int(pos["leverage"]) if pos.get("leverage") is not None else None,
                    pos.get("client_order_id"),
                    safe_pnl,
                    opened_ts,
                    pos.get("closed_at"),
                    updated_ts,
                ),
            )
            positions_upserted += 1

        for close_item in pos_closes_list:
            pkey = str(close_item["position_key"])
            close_ts = close_item.get("closed_at") or now_iso
            cursor.execute(
                """
                SELECT direction, quantity, entry_price, realized_pnl_usd
                FROM execution_positions
                WHERE position_key = ?
                """,
                (pkey,),
            )
            existing = cursor.fetchone()
            if existing is None:
                continue

            computed_pnl = close_item.get("realized_pnl_usd")
            if computed_pnl is None:
                exit_px = close_item.get("exit_price")
                if exit_px is not None:
                    entry = float(existing["entry_price"])
                    qty = float(existing["quantity"])
                    if str(existing["direction"]).upper() == "SHORT":
                        computed_pnl = (entry - float(exit_px)) * qty
                    else:
                        computed_pnl = (float(exit_px) - entry) * qty
                else:
                    computed_pnl = float(existing["realized_pnl_usd"] or 0.0)

            cursor.execute(
                """
                UPDATE execution_positions
                SET status = 'CLOSED',
                    realized_pnl_usd = ?,
                    closed_at = ?,
                    updated_at = ?
                WHERE position_key = ?
                """,
                (float(computed_pnl), close_ts, close_ts, pkey),
            )
            positions_closed += 1

    return {
        "orders_updated": orders_updated,
        "positions_upserted": positions_upserted,
        "positions_closed": positions_closed,
    }


init_db()
