# ----- HEADER --------------------------------------------------
# File: log_service.py
# Description: SQLite-backed centralized logging and exception handler decorator.

# ----- LIBRARY --------------------------------------------------

from contextlib import closing
from datetime import datetime as L_Date, timedelta as L_Delta
import functools
import traceback
from typing import Any, Dict, Literal, Optional

from backend.core import database as DB

# ----- VARIABLE --------------------------------------------------

LOG_FILE_PATH: str = "SQLite Database"
LogType = Literal["error", "alert", "transaction"]

# ----- FUNCTION --------------------------------------------------


def F_Error_Handler(p_title: str):
    """Decorator to catch and log exceptions automatically."""

    def decorator(p_func):
        @functools.wraps(p_func)
        def wrapper(*args, **kwargs):
            try:
                return p_func(*args, **kwargs)
            except Exception as e:
                stack = traceback.format_exc()
                F_Add_Log("error", p_title, f"Exception in {p_func.__name__}: {str(e)}\n{stack}")
                return None

        return wrapper

    return decorator


def F_Add_Log_Path(p_path: str) -> str:
    return LOG_FILE_PATH


def F_Get_Log_Path() -> str:
    return LOG_FILE_PATH


def F_Get_Log_File() -> Dict[str, Dict[str, Dict[str, Dict[str, str]]]]:
    """Legacy stub retained for backward compatibility."""
    return {}


def F_Add_Log_File(p_data: Dict[str, Any]) -> bool:
    """Deprecated file-based log writer."""
    return False


def F_Add_Log(
    p_log_type: LogType,
    p_title: str,
    p_description: str,
    p_timestamp: Optional[L_Date] = None,
) -> bool:
    """Persist a structured log entry in SQLite."""
    if p_log_type not in ("error", "alert", "transaction"):
        print(f"Error: Invalid log type: {p_log_type}")
        return False

    if not p_title:
        print("Error: Log title is required")
        return False

    timestamp = p_timestamp if p_timestamp is not None else L_Date.now()
    timestamp_str = timestamp.isoformat()

    try:
        with DB.write_transaction() as conn:
            cursor = conn.cursor()
            cursor.execute(
                "INSERT INTO logs (type, title, description, timestamp) VALUES (?, ?, ?, ?)",
                (p_log_type, str(p_title), str(p_description), timestamp_str),
            )
        return True
    except Exception as e:
        print(f"Error adding log: {e}")
        return False


def F_Get_Log(
    p_date: Optional[str] = None,
    p_log_type: Optional[LogType] = None,
) -> Dict[str, Any]:
    """Retrieve logs filtered by YYYY-MM-DD date and optional log type."""
    if p_date is None:
        p_date = L_Date.now().strftime("%Y-%m-%d")
    try:
        L_Date.strptime(p_date, "%Y-%m-%d")
    except ValueError:
        print(f"Error: Invalid date format. Expected 'YYYY-MM-DD', got: {p_date}")
        return {}

    with closing(DB.get_connection()) as conn:
        cursor = conn.cursor()
        if p_log_type:
            cursor.execute(
                "SELECT type, title, description, timestamp FROM logs WHERE timestamp LIKE ? AND type = ?",
                (f"{p_date}%", p_log_type),
            )
        else:
            cursor.execute(
                "SELECT type, title, description, timestamp FROM logs WHERE timestamp LIKE ?",
                (f"{p_date}%",),
            )
        rows = cursor.fetchall()

    if p_log_type:
        result: Dict[str, Any] = {}
        for row in rows:
            dt = L_Date.fromisoformat(row["timestamp"])
            time_str = dt.strftime("%H:%M:%S")
            result[time_str] = {
                "title": row["title"],
                "description": row["description"],
                "timestamp": row["timestamp"],
            }
        return result

    grouped: Dict[str, Dict[str, Any]] = {"error": {}, "alert": {}, "transaction": {}}
    for row in rows:
        l_type = row["type"]
        if l_type not in grouped:
            grouped[l_type] = {}
        dt = L_Date.fromisoformat(row["timestamp"])
        time_str = dt.strftime("%H:%M:%S")
        grouped[l_type][time_str] = {
            "title": row["title"],
            "description": row["description"],
            "timestamp": row["timestamp"],
        }
    return grouped


def F_Del_Log(p_date: str, p_log_type: LogType, p_time: str) -> bool:
    """Delete a specific log entry matching date, type, and HH:MM:SS prefix."""
    try:
        timestamp_pattern = f"{p_date}T{p_time}%"
        with DB.write_transaction() as conn:
            cursor = conn.cursor()
            cursor.execute(
                "DELETE FROM logs WHERE type = ? AND timestamp LIKE ?",
                (p_log_type, timestamp_pattern),
            )
            return cursor.rowcount > 0
    except Exception as e:
        print(f"Error deleting log: {e}")
        return False


def F_Del_Historical_Log(p_days_ago: int) -> bool:
    """Delete log entries older than p_days_ago days."""
    if not isinstance(p_days_ago, int) or p_days_ago < 0:
        return False
    if p_days_ago == 0:
        return True

    try:
        cutoff_date = L_Date.now() - L_Delta(days=p_days_ago)
        cutoff_str = cutoff_date.isoformat()
        with DB.write_transaction() as conn:
            cursor = conn.cursor()
            cursor.execute("DELETE FROM logs WHERE timestamp < ?", (cutoff_str,))
        return True
    except Exception as e:
        print(f"Error deleting historical logs: {e}")
        return False
