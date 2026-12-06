"""Shared pytest fixtures ensuring isolated SQLite WAL databases and zero warnings."""

import atexit
import os
import shutil
import tempfile
from pathlib import Path

# Set a temporary database path before importing bybit_scanner.core.database so module-level init_db()
# never creates or mutates the repository's data/bot_data.db file during test collection.
_BOOT_TMP_DIR = tempfile.mkdtemp(prefix="bybit_scanner_pytest_")
os.environ["BYBIT_DB_PATH"] = os.path.join(_BOOT_TMP_DIR, "bootstrap.db")


def _cleanup_boot_dir() -> None:
    shutil.rmtree(_BOOT_TMP_DIR, ignore_errors=True)


atexit.register(_cleanup_boot_dir)

import pytest  # noqa: E402

from bybit_scanner.core import config as core_config  # noqa: E402
from bybit_scanner.core import database as db  # noqa: E402
from bybit_scanner.market import bybit_client, scanner_service, stream_manager  # noqa: E402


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
    bybit_client.reset_session()
    scanner_service.clear_signal_cooldowns()
    stream_manager.reset_stream_manager()
    db.init_db(str(test_db))

    yield test_db

    status = scanner_service.get_scanner_status()
    if status.get("status") in ("running", "waiting"):
        scanner_service.stop_scanner()
    scanner_service.clear_signal_cooldowns()
    bybit_client.reset_session()
    stream_manager.reset_stream_manager()
    core_config.clear_config_cache()
