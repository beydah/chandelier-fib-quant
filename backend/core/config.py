# ----- HEADER --------------------------------------------------
# File: config.py
# Description: Pydantic runtime settings and legacy SQLite config/period helpers.

# ----- LIBRARY --------------------------------------------------

from contextlib import closing
from functools import lru_cache
import json
import os as L_OS
from typing import Any, Dict, List, Optional

from dotenv import load_dotenv as L_Load_Dotenv
from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from backend.core import database as DB

# Load environment variables from .env file
L_Load_Dotenv()

# ----- PYDANTIC SETTINGS -----------------------------------------


class Settings(BaseSettings):
    """Typed application configuration loaded from environment variables."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # Bybit configuration
    bybit_main_api_key: Optional[str] = None
    bybit_main_secret_key: Optional[str] = None
    bybit_testnet: bool = False
    bybit_ws_url: Optional[str] = None

    # Database
    bybit_db_path: Optional[str] = None

    # Telegram
    telegram_bot_token: Optional[str] = None
    telegram_user_id: Optional[str] = None

    # FastAPI server
    api_host: str = "0.0.0.0"  # nosec B104
    api_port: int = 8000
    cors_origins: str = Field(
        default="http://localhost:3000,http://127.0.0.1:3000",
        validation_alias=AliasChoices("CORS_ORIGINS", "API_CORS_ORIGINS"),
    )

    # Telemetry & observability
    metrics_enabled: bool = True
    otel_enabled: bool = False
    otel_service_name: str = "bybit-scanner-bot"
    otel_exporter_otlp_endpoint: Optional[str] = None

    # Gemini AI
    gemini_api_key: Optional[str] = None
    gemini_model: str = "gemini-2.5-flash"

    # Scanner tuning
    scanner_max_workers: int = 5
    signal_cooldown_seconds: int = 300

    @property
    def cors_origins_list(self) -> List[str]:
        """Return CORS origins parsed as a stripped list of strings."""
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached Pydantic Settings instance."""
    return Settings()


# ----- VALIDATION --------------------------------------------------


def F_Validate_Environment() -> bool:
    """Validate that essential environment variables are set."""
    required_keys = [
        "BYBIT_MAIN_API_KEY",
        "BYBIT_MAIN_SECRET_KEY",
        "TELEGRAM_BOT_TOKEN",
        "TELEGRAM_USER_ID",
    ]
    missing = [key for key in required_keys if not L_OS.getenv(key)]
    if missing:
        return False
    return True


# ----- VARIABLE --------------------------------------------------

# Cache for settings to avoid db hits on every read, scoped by active DB path
_settings_cache: Optional[Dict[str, Any]] = None
_settings_cache_db_path: Optional[str] = None
_period_cache: Optional[Dict[str, str]] = None
_period_cache_db_path: Optional[str] = None

# ----- FUNCTION --------------------------------------------------


def clear_config_cache() -> None:
    """Clear in-memory settings and period caches."""
    global _settings_cache, _settings_cache_db_path, _period_cache, _period_cache_db_path
    _settings_cache = None
    _settings_cache_db_path = None
    _period_cache = None
    _period_cache_db_path = None


# Legacy Path Functions (kept for compatibility)
def F_Add_Bybit_Path(p_path: Any) -> None:
    pass


def F_Get_Bybit_Path() -> str:
    return "SQLite Database"


def F_Get_Telegram_Keys() -> Dict[str, Optional[str]]:
    """Retrieve Telegram Bot Token and User ID from environment."""
    token = L_OS.getenv("TELEGRAM_BOT_TOKEN")
    user_id = L_OS.getenv("TELEGRAM_USER_ID")
    return {"token": token, "user_id": user_id}


def F_Get_Bot_Keys() -> Dict[str, str]:
    """Retrieve stored Bybit API and Secret keys from environment variables."""
    api_key = L_OS.getenv("BYBIT_MAIN_API_KEY")
    secret_key = L_OS.getenv("BYBIT_MAIN_SECRET_KEY")

    if api_key and secret_key:
        return {"main_api_key": api_key, "main_secret_key": secret_key}
    return {}


def F_Add_Bot_Keys(p_api_key: str, p_secret_key: str) -> bool:
    """Deprecated key setter; credentials belong in environment variables."""
    print(
        "WARNING: Saving keys to file is deprecated. "
        "Please set BYBIT_MAIN_API_KEY and BYBIT_MAIN_SECRET_KEY in .env file."
    )
    return False


def F_Get_Settings() -> Dict[str, Any]:
    """Retrieve all scanner settings as a dictionary."""
    global _settings_cache, _settings_cache_db_path
    active_db = DB.get_db_path()
    if _settings_cache is None or _settings_cache_db_path != active_db:
        _settings_cache = DB.kv_get_all("settings")
        _settings_cache_db_path = active_db
    return _settings_cache


def F_Update_Settings(
    p_parity: Optional[str] = None,
    p_min_leverage: Optional[int] = None,
    p_min_volume: Optional[int] = None,
    p_zigzag_period: Optional[int] = None,
    p_period_1: Optional[str] = None,
    p_period_2: Optional[str] = None,
    p_max_volume: Optional[int] = None,
    p_wait_time: Optional[int] = None,
) -> bool:
    """Update settings atomically; only non-None arguments are persisted."""
    global _settings_cache, _settings_cache_db_path

    current = F_Get_Settings()
    updates = {
        "parity": p_parity,
        "min_leverage": p_min_leverage,
        "min_volume": p_min_volume,
        "zigzag_period": p_zigzag_period,
        "period_1": p_period_1,
        "period_2": p_period_2,
        "max_volume": p_max_volume,
        "wait_time": p_wait_time,
    }

    try:
        with DB.write_transaction() as conn:
            cursor = conn.cursor()
            for key, value in updates.items():
                if value is not None:
                    current[key] = value
                    cursor.execute(
                        "INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)",
                        (key, json.dumps(value, ensure_ascii=False)),
                    )
        _settings_cache = current
        _settings_cache_db_path = DB.get_db_path()
        return True
    except Exception as e:
        print(f"Error updating settings: {e}")
        return False


def F_Get_All_Periods() -> Dict[str, str]:
    """Retrieve all configured timeframe periods mapped to Bybit intervals."""
    global _period_cache, _period_cache_db_path
    active_db = DB.get_db_path()
    if _period_cache is None or _period_cache_db_path != active_db:
        with closing(DB.get_connection()) as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT name, seconds FROM periods")
            rows = cursor.fetchall()
        _period_cache = {row["name"]: str(row["seconds"]) for row in rows}
        _period_cache_db_path = active_db
    return _period_cache


# Alias for backward compatibility
F_Get_Period = F_Get_All_Periods


def F_Get_Period_Value(p_period_name: str) -> Optional[str]:
    """Retrieve the interval value for a specific period name."""
    all_periods = F_Get_All_Periods()
    return all_periods.get(p_period_name)


def F_Add_Period(p_period_name: str, p_seconds: Any) -> bool:
    """Add or update a timeframe period."""
    global _period_cache, _period_cache_db_path
    try:
        with DB.write_transaction() as conn:
            cursor = conn.cursor()
            cursor.execute(
                "INSERT OR REPLACE INTO periods (name, seconds) VALUES (?, ?)",
                (p_period_name, p_seconds),
            )
        if _period_cache is None or _period_cache_db_path != DB.get_db_path():
            _period_cache = {}
            _period_cache_db_path = DB.get_db_path()
        _period_cache[p_period_name] = str(p_seconds)
        return True
    except Exception as e:
        print(f"Error adding period: {e}")
        return False


def F_Del_Period(p_period_name: str) -> bool:
    """Delete the specified timeframe period."""
    global _period_cache
    try:
        with DB.write_transaction() as conn:
            cursor = conn.cursor()
            cursor.execute("DELETE FROM periods WHERE name = ?", (p_period_name,))
        if _period_cache and p_period_name in _period_cache:
            del _period_cache[p_period_name]
        return True
    except Exception as e:
        print(f"Error deleting period: {e}")
        return False
