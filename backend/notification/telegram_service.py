# ----- HEADER --------------------------------------------------
# File: telegram_service.py
# Description: Lazy Telegram bot client with command handlers and bounded retries.

# ----- LIBRARY --------------------------------------------------

import threading as L_Threading
import time as L_Time
from typing import Dict, Optional

import requests as L_Requests
from telebot import TeleBot as L_Telebot
from telebot.types import InlineKeyboardButton, InlineKeyboardMarkup

from backend.core import config as M_Bybit
from backend.core import database as DB
from backend.logger import log_service as M_Log
from backend.notification import user_repository as M_Telegram

# ----- VARIABLE --------------------------------------------------

_bot_lock = L_Threading.Lock()
_bot_instance: Optional[L_Telebot] = None
_bot_token_cached: Optional[str] = None
_bot_stop_event = L_Threading.Event()
_bot_thread: Optional[L_Threading.Thread] = None

_PLACEHOLDER_TOKENS = frozenset({"", "YOUR_BOT_TOKEN_HERE"})
_MAX_SEND_RETRIES = 3
_RETRY_BASE_SECONDS = 1.0

# ----- HELPER --------------------------------------------------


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
    from backend.market import scanner_engine as S_Scanner

    status = S_Scanner.F_Get_Status_Scanner()
    return (
        f"Scanner Status: {str(status.get('status', 'stopped')).upper()}\n"
        f"Symbols: {status.get('scanned_symbols', 0)}/{status.get('total_symbols', 0)}\n"
        f"Current: {status.get('current_symbol', '-')} ({status.get('current_period', '-')})\n"
        f"Found Signals: {status.get('found_signals', 0)}\n"
        f"Last Signal: {status.get('last_signal_time') or '-'}"
    )


def _format_signals_text(limit: int = 10) -> str:
    signals = DB.get_recent_signals(limit=limit)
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


def _handle_command_text(bot: L_Telebot, chat_id: str, user_name: str, text: str) -> None:
    cmd = text.strip().split()[0].lower() if text and text.strip() else ""
    if "@" in cmd:
        cmd = cmd.split("@", 1)[0]

    keys = M_Bybit.F_Get_Telegram_Keys()
    admin_user_id = keys.get("user_id")

    if cmd == "/start":
        is_admin = bool(admin_user_id and str(admin_user_id) == str(chat_id))
        M_Telegram.F_Add_User(chat_id, user_name or "User", p_user_type=is_admin, p_user_active=True)
        bot.send_message(chat_id, f"Welcome {user_name or 'trader'}!\n\n{_format_help_text()}")
    elif cmd == "/help":
        bot.send_message(chat_id, _format_help_text())
    elif cmd == "/status":
        bot.send_message(chat_id, _format_status_text())
    elif cmd == "/signals":
        bot.send_message(chat_id, _format_signals_text())
    else:
        bot.send_message(chat_id, f"Unknown command.\n\n{_format_help_text()}")


def _register_handlers(bot: L_Telebot) -> None:
    @bot.message_handler(commands=["start", "help", "status", "signals"])
    def _on_known_command(message):
        try:
            chat_id = str(message.chat.id)
            user_name = getattr(message.from_user, "first_name", "") or "User"
            _handle_command_text(bot, chat_id, user_name, message.text or "")
        except Exception as e:
            M_Log.F_Add_Log("error", "TelegramCommandError", str(e))

    @bot.message_handler(func=lambda message: True)
    def _on_any_message(message):
        try:
            chat_id = str(message.chat.id)
            user_name = getattr(message.from_user, "first_name", "") or "User"
            _handle_command_text(bot, chat_id, user_name, message.text or "")
        except Exception as e:
            M_Log.F_Add_Log("error", "MessageProcessError", str(e))

    @bot.callback_query_handler(func=lambda call: True)
    def _on_callback(call):
        try:
            bot.answer_callback_query(call.id)
            chat_id = str(call.from_user.id)
            user_name = getattr(call.from_user, "first_name", "") or "User"
            _handle_command_text(bot, chat_id, user_name, call.data or "")
        except Exception as e:
            M_Log.F_Add_Log("error", "CallbackProcessError", str(e))


def _get_bot() -> Optional[L_Telebot]:
    """Lazily construct and cache the TeleBot client when a valid token is configured."""
    global _bot_instance, _bot_token_cached
    keys = M_Bybit.F_Get_Telegram_Keys()
    token = keys.get("token")
    if not _is_valid_token(token):
        return None

    with _bot_lock:
        if _bot_instance is None or _bot_token_cached != token:
            bot = L_Telebot(token)
            _register_handlers(bot)
            _bot_instance = bot
            _bot_token_cached = token
        return _bot_instance


# ----- FUNCTION --------------------------------------------------


def F_Send_Message(chat_id: str, text: str, parse_mode: Optional[str] = None) -> bool:
    """Send a text message with bounded retries."""
    bot = _get_bot()
    if bot is None:
        M_Log.F_Add_Log("alert", "TelegramConfigMissing", "TELEGRAM_BOT_TOKEN is not configured.")
        return False

    for attempt in range(_MAX_SEND_RETRIES):
        try:
            bot.send_message(chat_id, text, parse_mode=parse_mode)
            return True
        except L_Requests.exceptions.RequestException as e:
            M_Log.F_Add_Log(
                "error",
                "SendMessageError",
                f"ChatID: {chat_id} - Network Error (attempt {attempt + 1}/{_MAX_SEND_RETRIES}): {e}",
            )
            if attempt < _MAX_SEND_RETRIES - 1:
                L_Time.sleep(_RETRY_BASE_SECONDS * (2**attempt))
        except Exception as e:
            M_Log.F_Add_Log("error", "SendMessageError", f"ChatID: {chat_id} - Error: {e}")
            return False
    return False


def F_Send_Button(chat_id: str, text: str, buttons: Dict[str, str]) -> bool:
    """Send a message with inline buttons arranged in rows of 3 with bounded retries."""
    bot = _get_bot()
    if bot is None:
        M_Log.F_Add_Log("alert", "TelegramConfigMissing", "TELEGRAM_BOT_TOKEN is not configured.")
        return False

    keyboard = InlineKeyboardMarkup()
    button_items = list(buttons.items())
    for i in range(0, len(button_items), 3):
        row = [InlineKeyboardButton(txt, callback_data=data) for txt, data in button_items[i : i + 3]]
        keyboard.row(*row)

    for attempt in range(_MAX_SEND_RETRIES):
        try:
            bot.send_message(chat_id, text, reply_markup=keyboard)
            return True
        except L_Requests.exceptions.RequestException as e:
            M_Log.F_Add_Log(
                "error",
                "SendButtonError",
                f"ChatID: {chat_id} - Network Error (attempt {attempt + 1}/{_MAX_SEND_RETRIES}): {e}",
            )
            if attempt < _MAX_SEND_RETRIES - 1:
                L_Time.sleep(_RETRY_BASE_SECONDS * (2**attempt))
        except Exception as e:
            M_Log.F_Add_Log("error", "SendButtonError", f"ChatID: {chat_id} - Error: {e}")
            return False
    return False


def F_Start_Bot() -> bool:
    """Start the Telegram bot polling loop in a background daemon thread."""
    global _bot_thread
    bot = _get_bot()
    if bot is None:
        M_Log.F_Add_Log("alert", "TelegramStartSkipped", "TELEGRAM_BOT_TOKEN is missing or placeholder.")
        return False

    if _bot_thread is not None and _bot_thread.is_alive():
        return True

    _bot_stop_event.clear()

    def run() -> None:
        consecutive_errors = 0
        max_consecutive_errors = 5
        while not _bot_stop_event.is_set() and consecutive_errors < max_consecutive_errors:
            try:
                M_Log.F_Add_Log("transaction", "BotStart", "Telegram bot started with polling method.")
                bot.polling(none_stop=False, interval=1, timeout=30)
                consecutive_errors = 0
            except L_Requests.exceptions.RequestException as e:
                consecutive_errors += 1
                delay = min(30.0, 2.0**consecutive_errors)
                M_Log.F_Add_Log(
                    "error",
                    "BotPollingError",
                    f"Network Error ({consecutive_errors}/{max_consecutive_errors}): {e}. Retrying in {delay}s.",
                )
                _bot_stop_event.wait(delay)
            except Exception as e:
                consecutive_errors += 1
                delay = min(30.0, 2.0**consecutive_errors)
                M_Log.F_Add_Log(
                    "error",
                    "BotPollingError",
                    f"Polling Error ({consecutive_errors}/{max_consecutive_errors}): {e}. Retrying in {delay}s.",
                )
                _bot_stop_event.wait(delay)

    _bot_thread = L_Threading.Thread(target=run, name="TelegramBot", daemon=True)
    _bot_thread.start()
    return True


def F_Stop_Bot() -> None:
    """Signal the Telegram polling loop to stop."""
    _bot_stop_event.set()
    bot = _bot_instance
    if bot is not None:
        try:
            bot.stop_polling()
        except Exception as e:
            M_Log.F_Add_Log("alert", "BotStopError", str(e))
