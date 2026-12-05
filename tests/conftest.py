"""Shared pytest fixtures ensuring isolated SQLite WAL databases and zero warnings."""

import atexit
import os
import shutil
import tempfile
from pathlib import Path

# Set a temporary database path before importing backend.core.database so module-level init_db()
# never creates or mutates the repository's data/bot_data.db file during test collection.
_BOOT_TMP_DIR = tempfile.mkdtemp(prefix="bybit_scanner_pytest_")
os.environ["BYBIT_DB_PATH"] = os.path.join(_BOOT_TMP_DIR, "bootstrap.db")


def _cleanup_boot_dir() -> None:
    shutil.rmtree(_BOOT_TMP_DIR, ignore_errors=True)


atexit.register(_cleanup_boot_dir)

import pytest  # noqa: E402

# Import backend.api.app before backend.mcp.server so MCPServer resolves cleanly across all tests.
import backend.api.app  # noqa: E402, F401
from backend.api import routes as api_routes  # noqa: E402
from backend.core import config as core_config  # noqa: E402
from backend.core import database as db  # noqa: E402
from backend.market import bybit_service  # noqa: E402
from backend.market import scanner_engine  # noqa: E402


@pytest.fixture(autouse=True)
def isolated_runtime_state(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Isolate SQLite DB path, caches, credentials, and background threads per test."""
    test_db = tmp_path / "test_bot_data.db"
    monkeypatch.setenv("BYBIT_DB_PATH", str(test_db))
    for env_key in (
        "API_SECRET_KEY",
        "GEMINI_API_KEY",
        "GEMINI_MODEL",
        "BYBIT_MAIN_API_KEY",
        "BYBIT_MAIN_SECRET_KEY",
        "BYBIT_WS_URL",
        "TELEGRAM_BOT_TOKEN",
        "TELEGRAM_USER_ID",
        "METRICS_ENABLED",
        "OTEL_ENABLED",
        "CORS_ORIGINS",
        "API_CORS_ORIGINS",
    ):
        monkeypatch.delenv(env_key, raising=False)

    core_config.clear_config_cache()
    core_config.get_settings.cache_clear()
    bybit_service.reset_session()
    scanner_engine.clear_signal_cooldowns()
    api_routes._stream_manager = None
    db.init_db(str(test_db))

    yield test_db

    status = scanner_engine.F_Get_Status_Scanner()
    if status.get("status") in ("running", "waiting"):
        scanner_engine.F_Stop_Scanner()
    scanner_engine.clear_signal_cooldowns()
    bybit_service.reset_session()
    api_routes._stream_manager = None
    core_config.clear_config_cache()
    core_config.get_settings.cache_clear()
