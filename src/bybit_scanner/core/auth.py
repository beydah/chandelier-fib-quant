"""Pure Python constant-time API token authentication helpers (zero FastAPI imports)."""

import os
import secrets
from typing import Optional


def get_api_secret_key() -> str:
    """Read API_SECRET_KEY dynamically from the environment on every check."""
    return os.getenv("API_SECRET_KEY", "").strip()


def is_valid_api_token(
    x_api_key: Optional[str] = None,
    authorization: Optional[str] = None,
) -> bool:
    """Perform constant-time validation against API_SECRET_KEY when configured."""
    secret = get_api_secret_key()
    if not secret:
        return True

    candidate = ""
    if x_api_key and x_api_key.strip():
        candidate = x_api_key.strip()
    elif authorization:
        auth_val = authorization.strip()
        if auth_val.lower().startswith("bearer "):
            candidate = auth_val[7:].strip()

    if not candidate:
        return False

    return secrets.compare_digest(candidate.encode("utf-8"), secret.encode("utf-8"))
