"""Pydantic runtime settings and SQLite-backed scanner configuration helpers."""

from contextlib import closing
from functools import lru_cache
import json
import os
from typing import Any, Dict, List, Optional

from dotenv import load_dotenv
from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from bybit_scanner.core import database as db

load_dotenv()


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
    gemini_model: str = "gemini-3.8-flash"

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


_settings_cache: Optional[Dict[str, Any]] = None
_settings_cache_db_path: Optional[str] = None
_period_cache: Optional[Dict[str, str]] = None
_period_cache_db_path: Optional[str] = None


def clear_config_cache() -> None:
    """Clear in-memory Pydantic settings, scanner settings, and period caches."""
    global _settings_cache, _settings_cache_db_path, _period_cache, _period_cache_db_path
    get_settings.cache_clear()
    _settings_cache = None
    _settings_cache_db_path = None
    _period_cache = None
    _period_cache_db_path = None


def validate_environment() -> bool:
    """Validate that essential trading and notification environment variables are set."""
    required_keys = (
        "BYBIT_MAIN_API_KEY",
        "BYBIT_MAIN_SECRET_KEY",
        "TELEGRAM_BOT_TOKEN",
        "TELEGRAM_USER_ID",
    )
    return all(bool(os.getenv(key)) for key in required_keys)


def get_bybit_credentials() -> Dict[str, str]:
    """Retrieve stored Bybit API and Secret keys from environment variables."""
    api_key = os.getenv("BYBIT_MAIN_API_KEY")
    secret_key = os.getenv("BYBIT_MAIN_SECRET_KEY")
    if api_key and secret_key:
        return {"main_api_key": api_key, "main_secret_key": secret_key}
    return {}


def get_telegram_credentials() -> Dict[str, Optional[str]]:
    """Retrieve Telegram Bot Token and User ID from environment variables."""
    return {
        "token": os.getenv("TELEGRAM_BOT_TOKEN"),
        "user_id": os.getenv("TELEGRAM_USER_ID"),
    }


def get_scanner_settings() -> Dict[str, Any]:
    """Retrieve all scanner settings merged with defaults as a dictionary."""
    global _settings_cache, _settings_cache_db_path
    active_db = db.get_db_path()
    if _settings_cache is None or _settings_cache_db_path != active_db:
        merged = dict(db.DEFAULT_SETTINGS)
        merged.update(db.kv_get_all("settings"))
        _settings_cache = merged
        _settings_cache_db_path = active_db
    return dict(_settings_cache)


def update_scanner_settings(**kwargs: Any) -> bool:
    """Update scanner settings atomically; only non-None arguments are persisted."""
    global _settings_cache, _settings_cache_db_path

    allowed_keys = frozenset(db.DEFAULT_SETTINGS.keys())
    unknown_keys = [key for key in kwargs if key not in allowed_keys]
    if unknown_keys:
        raise ValueError(f"Unsupported scanner setting keys: {sorted(unknown_keys)}")

    current = get_scanner_settings()
    try:
        with db.write_transaction() as conn:
            cursor = conn.cursor()
            for key, value in kwargs.items():
                if value is not None:
                    current[key] = value
                    cursor.execute(
                        "INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)",
                        (key, json.dumps(value, ensure_ascii=False)),
                    )
        _settings_cache = current
        _settings_cache_db_path = db.get_db_path()
        return True
    except Exception as exc:
        print(f"Error updating scanner settings: {exc}")
        return False


def get_all_periods() -> Dict[str, str]:
    """Retrieve all configured timeframe periods mapped to Bybit intervals."""
    global _period_cache, _period_cache_db_path
    active_db = db.get_db_path()
    if _period_cache is None or _period_cache_db_path != active_db:
        with closing(db.get_connection()) as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT name, seconds FROM periods")
            rows = cursor.fetchall()
        _period_cache = {row["name"]: str(row["seconds"]) for row in rows}
        _period_cache_db_path = active_db
    return dict(_period_cache)


def get_period_value(name: str) -> Optional[str]:
    """Retrieve the interval value for a specific period name."""
    return get_all_periods().get(name)
