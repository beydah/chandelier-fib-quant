# ----- HEADER --------------------------------------------------
# File: message_repository.py
# Description: SQLite repository for bot message templates and menu buttons.

# ----- LIBRARY --------------------------------------------------

from contextlib import closing
from typing import Any, Dict

from backend.core import database as DB

# ----- VARIABLE --------------------------------------------------

MESSAGE_FILE_PATH = "SQLite Database"

# ----- FUNCTION --------------------------------------------------


def F_Get_Message_File() -> Dict[str, dict]:
    return {}


def F_Add_Message_File(p_data: Dict[str, Any]) -> bool:
    return False


def F_Get_Message(p_message_key: str) -> str:
    """Retrieve the message text for the specified key."""
    if not p_message_key:
        return "Error: Invalid message key"
    return DB.kv_get("messages", p_message_key, "Message not found.")


def F_Get_All_Messages() -> Dict[str, str]:
    """Retrieve all stored messages as a dictionary."""
    return DB.kv_get_all("messages")


def F_Add_Message(p_key: str, p_value: str) -> bool:
    """Add a new message or update an existing one."""
    if not p_key:
        return False
    DB.kv_set("messages", p_key, p_value)
    return True


def F_Del_Message(p_key: str) -> bool:
    """Delete the message with the specified key."""
    if not p_key:
        return False
    try:
        with DB.write_transaction() as conn:
            cursor = conn.cursor()
            cursor.execute("DELETE FROM messages WHERE key = ?", (p_key,))
        return True
    except Exception as e:
        print(f"Error F_Del_Message: {e}")
        return False


def F_Get_Button_Menu(p_menu_name: str) -> Dict[str, str]:
    """Retrieve buttons and commands for the specified menu name."""
    with closing(DB.get_connection()) as conn:
        cursor = conn.cursor()
        cursor.execute(
            "SELECT button_text, command FROM buttons WHERE menu_name = ?",
            (p_menu_name,),
        )
        rows = cursor.fetchall()
    return {row["button_text"]: row["command"] for row in rows}


def F_Get_All_Buttons() -> Dict[str, Dict[str, str]]:
    """Retrieve all button menus."""
    with closing(DB.get_connection()) as conn:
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


def F_Add_Button(p_menu_name: str, p_button_text: str, p_command: str) -> bool:
    """Add or update a button in the specified menu."""
    try:
        with DB.write_transaction() as conn:
            cursor = conn.cursor()
            cursor.execute(
                "INSERT OR REPLACE INTO buttons (menu_name, button_text, command) VALUES (?, ?, ?)",
                (p_menu_name, p_button_text, p_command),
            )
        return True
    except Exception as e:
        print(f"Error F_Add_Button: {e}")
        return False


def F_Del_Button(p_menu_name: str, p_button_text: str) -> bool:
    """Delete a button from the specified menu."""
    try:
        with DB.write_transaction() as conn:
            cursor = conn.cursor()
            cursor.execute(
                "DELETE FROM buttons WHERE menu_name = ? AND button_text = ?",
                (p_menu_name, p_button_text),
            )
        return True
    except Exception as e:
        print(f"Error F_Del_Button: {e}")
        return False
