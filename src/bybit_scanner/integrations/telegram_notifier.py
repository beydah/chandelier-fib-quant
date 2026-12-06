"""Lazy Telegram bot client with subscriber management, message templates, and bounded retries."""

from contextlib import closing
from datetime import datetime, timezone
import threading
import time
from typing import Any, Dict, Optional

import requests

from bybit_scanner.core import config as core_config
from bybit_scanner.core import database as db
from bybit_scanner.core import logging_utils

_bot_lock = threading.Lock()
_bot_instance: Any = None
_bot_token_cached: Optional[str] = None
_bot_stop_event = threading.Event()
_bot_thread: Optional[threading.Thread] = None

_PLACEHOLDER_TOKENS = frozenset({"", "YOUR_BOT_TOKEN_HERE"})
_MAX_SEND_RETRIES = 3
_RETRY_BASE_SECONDS = 1.0


# ----- SUBSCRIBER HELPERS -----------------------------------------


def get_all_users() -> Dict[str, Dict[str, Any]]:
    """Retrieve all registered Telegram users from SQLite."""
    with closing(db.get_connection()) as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT user_id, user_name, user_type, user_active, user_add_date FROM users")
        rows = cursor.fetchall()

    users: Dict[str, Dict[str, Any]] = {}
    for row in rows:
        users[row["user_id"]] = {
            "user_name": row["user_name"],
            "user_type": bool(row["user_type"]),
            "user_active": bool(row["user_active"]),
            "user_add_date": row["user_add_date"],
        }
    return users


def get_admin_users() -> Dict[str, Dict[str, Any]]:
    """Retrieve all active admin Telegram users from SQLite."""
    with closing(db.get_connection()) as conn:
        cursor = conn.cursor()
        cursor.execute(
            "SELECT user_id, user_name, user_add_date FROM users WHERE user_type = 1 AND user_active = 1"
        )
        rows = cursor.fetchall()

    admin_users: Dict[str, Dict[str, Any]] = {}
    for row in rows:
        admin_users[row["user_id"]] = {
            "user_name": row["user_name"],
            "user_type": True,
            "user_active": True,
            "user_add_date": row["user_add_date"],
        }
    return admin_users


def get_user(user_id: Any) -> Optional[Dict[str, Any]]:
    """Retrieve a single Telegram user by ID."""
    with closing(db.get_connection()) as conn:
        cursor = conn.cursor()
        cursor.execute(
            "SELECT user_name, user_type, user_active, user_add_date FROM users WHERE user_id = ?",
            (str(user_id),),
        )
        row = cursor.fetchone()

    if row:
        return {
            "user_name": row["user_name"],
            "user_type": bool(row["user_type"]),
            "user_active": bool(row["user_active"]),
            "user_add_date": row["user_add_date"],
        }
    return None


def add_user(
    user_id: Any,
    user_name: str,
    user_type: bool = False,
    user_active: bool = True,
) -> bool:
    """Register a new Telegram user if not already present."""
    user_id_str = str(user_id)
    if get_user(user_id_str):
        return False

    add_date = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    try:
        with db.write_transaction() as conn:
            cursor = conn.cursor()
            cursor.execute(
                "INSERT INTO users (user_id, user_name, user_type, user_active, user_add_date) VALUES (?, ?, ?, ?, ?)",
                (user_id_str, user_name, 1 if user_type else 0, 1 if user_active else 0, add_date),
            )
        return True
    except Exception as exc:
        logging_utils.add_log("error", "AddUserError", str(exc))
        return False


def update_user(
    user_id: Any,
    user_name: Optional[str] = None,
    user_type: Optional[bool] = None,
    user_active: Optional[bool] = None,
) -> bool:
    """Update an existing Telegram user's attributes."""
    user_id_str = str(user_id)
    current_user = get_user(user_id_str)
    if not current_user:
        return False

    if user_name is None and user_type is None and user_active is None:
        return True

    new_name = user_name if user_name is not None else current_user["user_name"]
    new_type = 1 if (user_type if user_type is not None else current_user["user_type"]) else 0
    new_active = 1 if (user_active if user_active is not None else current_user["user_active"]) else 0

    try:
        with db.write_transaction() as conn:
            cursor = conn.cursor()
            cursor.execute(
                "UPDATE users SET user_name = ?, user_type = ?, user_active = ? WHERE user_id = ?",
                (new_name, new_type, new_active, user_id_str),
            )
        return True
    except Exception as exc:
        logging_utils.add_log("error", "UpdateUserError", str(exc))
        return False


def delete_user(user_id: Any) -> bool:
    """Delete a Telegram user by ID."""
    try:
        with db.write_transaction() as conn:
            cursor = conn.cursor()
            cursor.execute("DELETE FROM users WHERE user_id = ?", (str(user_id),))
            return cursor.rowcount > 0
    except Exception as exc:
        logging_utils.add_log("error", "DeleteUserError", str(exc))
        return False


# ----- MESSAGE & BUTTON TEMPLATE HELPERS --------------------------


def get_message(message_key: str) -> str:
    """Retrieve stored message template text for the specified key."""
    if not message_key:
        return "Error: Invalid message key"
    return str(db.kv_get("messages", message_key, "Message not found."))


def get_all_messages() -> Dict[str, str]:
    """Retrieve all stored message templates as a dictionary."""
    return db.kv_get_all("messages")


def add_message(key: str, value: str) -> bool:
    """Create or update a message template."""
    if not key:
        return False
    db.kv_set("messages", key, value)
    return True


def delete_message(key: str) -> bool:
    """Delete a message template by key."""
    if not key:
        return False
    try:
        with db.write_transaction() as conn:
            cursor = conn.cursor()
            cursor.execute("DELETE FROM messages WHERE key = ?", (key,))
            return cursor.rowcount > 0
    except Exception as exc:
        logging_utils.add_log("error", "DeleteMessageError", str(exc))
        return False


def get_button_menu(menu_name: str) -> Dict[str, str]:
    """Retrieve button labels and callback commands for the specified menu."""
    with closing(db.get_connection()) as conn:
        cursor = conn.cursor()
        cursor.execute(
            "SELECT button_text, command FROM buttons WHERE menu_name = ?",
            (menu_name,),
        )
        rows = cursor.fetchall()
    return {row["button_text"]: row["command"] for row in rows}


def get_all_buttons() -> Dict[str, Dict[str, str]]:
    """Retrieve all configured Telegram button menus."""
    with closing(db.get_connection()) as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT menu_name, button_text, command FROM buttons")
        rows = cursor.fetchall()

    result: Dict[str, Dict[str, str]] = {}
    for row in rows:
        menu = row["menu_name"]
        if menu not in result:
            result[menu] = {}
        result[menu][row["button_text"]] = row["command"]
    return result


def add_button(menu_name: str, button_text: str, command: str) -> bool:
    """Add or update a button in the specified menu."""
    try:
        with db.write_transaction() as conn:
            cursor = conn.cursor()
            cursor.execute(
                "INSERT OR REPLACE INTO buttons (menu_name, button_text, command) VALUES (?, ?, ?)",
                (menu_name, button_text, command),
            )
        return True
    except Exception as exc:
        logging_utils.add_log("error", "AddButtonError", str(exc))
        return False


def delete_button(menu_name: str, button_text: str) -> bool:
    """Delete a button from the specified menu."""
    try:
        with db.write_transaction() as conn:
            cursor = conn.cursor()
            cursor.execute(
                "DELETE FROM buttons WHERE menu_name = ? AND button_text = ?",
                (menu_name, button_text),
            )
            return cursor.rowcount > 0
    except Exception as exc:
        logging_utils.add_log("error", "DeleteButtonError", str(exc))
        return False


# ----- LAZY TELEBOT CLIENT & DELIVERY ------------------------------


def _is_valid_token(token: Optional[str]) -> bool:
    return bool(token and token.strip() and token.strip() not in _PLACEHOLDER_TOKENS)


def _format_help_text() -> str:
    return (
        "Available commands:\n"
        "/start - Register your chat and show welcome info\n"
        "/status - Show current scanner status and progress\n"
        "/signals - Show the most recent detected signals\n"
        "/help - Show this command list"
    )


def _format_status_text() -> str:
    try:
        from bybit_scanner.market import scanner_service

        get_status = getattr(scanner_service, "get_scanner_status", None) or getattr(
            scanner_service, "F_Get_Status_Scanner", None
        )
        status = get_status() if callable(get_status) else {}
    except Exception:
        status = {}

    return (
        f"Scanner Status: {str(status.get('status', 'stopped')).upper()}\n"
        f"Symbols: {status.get('scanned_symbols', 0)}/{status.get('total_symbols', 0)}\n"
        f"Current: {status.get('current_symbol', '-')} ({status.get('current_period', '-')})\n"
        f"Found Signals: {status.get('found_signals', 0)}\n"
        f"Last Signal: {status.get('last_signal_time') or '-'}"
    )


def _format_signals_text(limit: int = 10) -> str:
    signals = db.get_recent_signals(limit=limit)
    if not signals:
        return "No recent signals recorded."

    lines = ["Recent Signals:"]
    for sig in signals:
        price = sig.get("price")
        sl = sig.get("stop_loss")
        tp = sig.get("take_profit")
        price_str = f"{price:.6f}" if isinstance(price, (int, float)) else "-"
        sl_str = f"{sl:.6f}" if isinstance(sl, (int, float)) else "-"
        tp_str = f"{tp:.6f}" if isinstance(tp, (int, float)) else "-"
        lines.append(
            f"- {sig.get('direction')} {sig.get('symbol')} ({sig.get('period')}) "
            f"@ {price_str} | SL: {sl_str} | TP: {tp_str}"
        )
    return "\n".join(lines)


def _handle_command_text(bot: Any, chat_id: str, user_name: str, text: str) -> None:
    cmd = text.strip().split()[0].lower() if text and text.strip() else ""
    if "@" in cmd:
        cmd = cmd.split("@", 1)[0]

    keys = core_config.get_telegram_credentials()
    admin_user_id = keys.get("user_id")

    if cmd == "/start":
        is_admin = bool(admin_user_id and str(admin_user_id) == str(chat_id))
        add_user(chat_id, user_name or "User", user_type=is_admin, user_active=True)
        bot.send_message(chat_id, f"Welcome {user_name or 'trader'}!\n\n{_format_help_text()}")
    elif cmd == "/help":
        bot.send_message(chat_id, _format_help_text())
    elif cmd == "/status":
        bot.send_message(chat_id, _format_status_text())
    elif cmd == "/signals":
        bot.send_message(chat_id, _format_signals_text())
    else:
        bot.send_message(chat_id, f"Unknown command.\n\n{_format_help_text()}")


def _register_handlers(bot: Any) -> None:
    @bot.message_handler(commands=["start", "help", "status", "signals"])
    def _on_known_command(message: Any) -> None:
        try:
            chat_id = str(message.chat.id)
            user_name = getattr(message.from_user, "first_name", "") or "User"
            _handle_command_text(bot, chat_id, user_name, message.text or "")
        except Exception as exc:
            logging_utils.add_log("error", "TelegramCommandError", str(exc))

    @bot.message_handler(func=lambda _message: True)
    def _on_any_message(message: Any) -> None:
        try:
            chat_id = str(message.chat.id)
            user_name = getattr(message.from_user, "first_name", "") or "User"
            _handle_command_text(bot, chat_id, user_name, message.text or "")
        except Exception as exc:
            logging_utils.add_log("error", "MessageProcessError", str(exc))

    @bot.callback_query_handler(func=lambda _call: True)
    def _on_callback(call: Any) -> None:
        try:
            bot.answer_callback_query(call.id)
            chat_id = str(call.from_user.id)
            user_name = getattr(call.from_user, "first_name", "") or "User"
            _handle_command_text(bot, chat_id, user_name, call.data or "")
        except Exception as exc:
            logging_utils.add_log("error", "CallbackProcessError", str(exc))


def _get_bot() -> Any:
    """Lazily import and construct the TeleBot client when a valid token is configured."""
    global _bot_instance, _bot_token_cached
    keys = core_config.get_telegram_credentials()
    token = keys.get("token")
    if not _is_valid_token(token):
        return None

    with _bot_lock:
        if _bot_instance is None or _bot_token_cached != token:
            from telebot import TeleBot

            bot = TeleBot(token)
            _register_handlers(bot)
            _bot_instance = bot
            _bot_token_cached = token
        return _bot_instance


def send_message(chat_id: str, text: str, parse_mode: Optional[str] = None) -> bool:
    """Send a text message with bounded exponential-backoff retries."""
    bot = _get_bot()
    if bot is None:
        logging_utils.add_log("alert", "TelegramConfigMissing", "TELEGRAM_BOT_TOKEN is not configured.")
        return False

    for attempt in range(_MAX_SEND_RETRIES):
        try:
            bot.send_message(chat_id, text, parse_mode=parse_mode)
            return True
        except requests.exceptions.RequestException as exc:
            logging_utils.add_log(
                "error",
                "SendMessageError",
                f"ChatID: {chat_id} - Network Error (attempt {attempt + 1}/{_MAX_SEND_RETRIES}): {exc}",
            )
            if attempt < _MAX_SEND_RETRIES - 1:
                time.sleep(_RETRY_BASE_SECONDS * (2**attempt))
        except Exception as exc:
            logging_utils.add_log("error", "SendMessageError", f"ChatID: {chat_id} - Error: {exc}")
            return False
    return False


def send_button(chat_id: str, text: str, buttons: Dict[str, str]) -> bool:
    """Send a message with inline buttons arranged in rows of 3 with bounded retries."""
    bot = _get_bot()
    if bot is None:
        logging_utils.add_log("alert", "TelegramConfigMissing", "TELEGRAM_BOT_TOKEN is not configured.")
        return False

    from telebot.types import InlineKeyboardButton, InlineKeyboardMarkup

    keyboard = InlineKeyboardMarkup()
    button_items = list(buttons.items())
    for idx in range(0, len(button_items), 3):
        row = [InlineKeyboardButton(label, callback_data=data) for label, data in button_items[idx : idx + 3]]
        keyboard.row(*row)

    for attempt in range(_MAX_SEND_RETRIES):
        try:
            bot.send_message(chat_id, text, reply_markup=keyboard)
            return True
        except requests.exceptions.RequestException as exc:
            logging_utils.add_log(
                "error",
                "SendButtonError",
                f"ChatID: {chat_id} - Network Error (attempt {attempt + 1}/{_MAX_SEND_RETRIES}): {exc}",
            )
            if attempt < _MAX_SEND_RETRIES - 1:
                time.sleep(_RETRY_BASE_SECONDS * (2**attempt))
        except Exception as exc:
            logging_utils.add_log("error", "SendButtonError", f"ChatID: {chat_id} - Error: {exc}")
            return False
    return False


def notify_active_subscribers(text: str, parse_mode: Optional[str] = None) -> int:
    """Deliver a notification to all active subscribers or fallback admin user_id."""
    users = get_all_users()
    targets = [uid for uid, info in users.items() if info.get("user_active")]
    if not targets:
        admin_id = (core_config.get_telegram_credentials().get("user_id") or "").strip()
        if admin_id and admin_id != "YOUR_TELEGRAM_ID_HERE":
            targets = [admin_id]

    sent = 0
    for chat_id in targets:
        if send_message(chat_id, text, parse_mode=parse_mode):
            sent += 1
    return sent


def start_bot() -> bool:
    """Start the Telegram bot polling loop in a background daemon thread."""
    global _bot_thread
    bot = _get_bot()
    if bot is None:
        logging_utils.add_log("alert", "TelegramStartSkipped", "TELEGRAM_BOT_TOKEN is missing or placeholder.")
        return False

    if _bot_thread is not None and _bot_thread.is_alive():
        return True

    _bot_stop_event.clear()

    def _run() -> None:
        consecutive_errors = 0
        max_consecutive_errors = 5
        while not _bot_stop_event.is_set() and consecutive_errors < max_consecutive_errors:
            try:
                logging_utils.add_log("transaction", "BotStart", "Telegram bot started with polling method.")
                bot.polling(none_stop=False, interval=1, timeout=30)
                consecutive_errors = 0
            except requests.exceptions.RequestException as exc:
                consecutive_errors += 1
                delay = min(30.0, 2.0**consecutive_errors)
                logging_utils.add_log(
                    "error",
                    "BotPollingError",
                    f"Network Error ({consecutive_errors}/{max_consecutive_errors}): {exc}. Retrying in {delay}s.",
                )
                _bot_stop_event.wait(delay)
            except Exception as exc:
                consecutive_errors += 1
                delay = min(30.0, 2.0**consecutive_errors)
                logging_utils.add_log(
                    "error",
                    "BotPollingError",
                    f"Polling Error ({consecutive_errors}/{max_consecutive_errors}): {exc}. Retrying in {delay}s.",
                )
                _bot_stop_event.wait(delay)

    _bot_thread = threading.Thread(target=_run, name="TelegramBot", daemon=True)
    _bot_thread.start()
    return True


def stop_bot() -> None:
    """Signal the Telegram polling loop to stop."""
    _bot_stop_event.set()
    bot = _bot_instance
    if bot is not None:
        try:
            bot.stop_polling()
        except Exception as exc:
            logging_utils.add_log("alert", "BotStopError", str(exc))
