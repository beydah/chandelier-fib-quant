# ----- HEADER --------------------------------------------------
# File: user_repository.py
# Description: SQLite repository for Telegram user permissions and state.

# ----- LIBRARY --------------------------------------------------

from contextlib import closing
from datetime import datetime as L_Date
from typing import Any, Dict, Optional

from backend.core import config as M_Config
from backend.core import database as DB

# ----- VARIABLE --------------------------------------------------

TELEGRAM_FILE_PATH = "SQLite Database"

# ----- FUNCTION --------------------------------------------------


def F_Add_Telegram_Path(p_path: Any) -> None:
    pass


def F_Get_Telegram_Path() -> str:
    return TELEGRAM_FILE_PATH


def F_Get_Telegram_File() -> Dict[str, Any]:
    return {}


def F_Add_Telegram_File(p_data: Any) -> bool:
    return False


def F_Get_Bot_Token() -> Optional[str]:
    """Retrieve the Telegram bot token from environment configuration."""
    keys = M_Config.F_Get_Telegram_Keys()
    return keys.get("token")


def F_Add_Bot_Token(p_token: str) -> bool:
    """Deprecated token setter; configure TELEGRAM_BOT_TOKEN in .env instead."""
    print("WARNING: Setting token via DB is deprecated. Please use TELEGRAM_BOT_TOKEN in .env")
    return False


def F_Get_All_Users() -> Dict[str, Dict[str, Any]]:
    """Retrieve all registered Telegram users."""
    with closing(DB.get_connection()) as conn:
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


def F_Get_Admin_Users() -> Dict[str, Dict[str, Any]]:
    """Retrieve all active admin Telegram users."""
    with closing(DB.get_connection()) as conn:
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


def F_Get_User(p_user_id: Any) -> Optional[Dict[str, Any]]:
    """Retrieve a single Telegram user by ID."""
    with closing(DB.get_connection()) as conn:
        cursor = conn.cursor()
        cursor.execute(
            "SELECT user_name, user_type, user_active, user_add_date FROM users WHERE user_id = ?",
            (str(p_user_id),),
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


def F_Add_User(
    p_user_id: Any,
    p_user_name: str,
    p_user_type: bool = False,
    p_user_active: bool = True,
) -> bool:
    """Add a new Telegram user if not already present."""
    user_id_str = str(p_user_id)
    if F_Get_User(user_id_str):
        return False

    add_date = L_Date.now().strftime("%Y-%m-%d")
    try:
        with DB.write_transaction() as conn:
            cursor = conn.cursor()
            cursor.execute(
                "INSERT INTO users (user_id, user_name, user_type, user_active, user_add_date) VALUES (?, ?, ?, ?, ?)",
                (user_id_str, p_user_name, 1 if p_user_type else 0, 1 if p_user_active else 0, add_date),
            )
        return True
    except Exception as e:
        print(f"Error adding user: {e}")
        return False


def F_Update_User(
    p_user_id: Any,
    p_user_name: Optional[str] = None,
    p_user_type: Optional[bool] = None,
    p_user_active: Optional[bool] = None,
) -> bool:
    """Update an existing Telegram user's attributes."""
    user_id_str = str(p_user_id)
    current_user = F_Get_User(user_id_str)
    if not current_user:
        return False

    if p_user_name is None and p_user_type is None and p_user_active is None:
        return True

    new_name = p_user_name if p_user_name is not None else current_user["user_name"]
    new_type = 1 if (p_user_type if p_user_type is not None else current_user["user_type"]) else 0
    new_active = 1 if (p_user_active if p_user_active is not None else current_user["user_active"]) else 0

    try:
        with DB.write_transaction() as conn:
            cursor = conn.cursor()
            cursor.execute(
                "UPDATE users SET user_name = ?, user_type = ?, user_active = ? WHERE user_id = ?",
                (new_name, new_type, new_active, user_id_str),
            )
        return True
    except Exception as e:
        print(f"Error updating user: {e}")
        return False


def F_Del_User(p_user_id: Any) -> bool:
    """Delete a Telegram user by ID."""
    try:
        with DB.write_transaction() as conn:
            cursor = conn.cursor()
            cursor.execute("DELETE FROM users WHERE user_id = ?", (str(p_user_id),))
            return cursor.rowcount > 0
    except Exception as e:
        print(f"Error deleting user: {e}")
        return False
