"""FastAPI REST control plane and mounted MCP transport."""

from .app import app, create_app

__all__ = ["app", "create_app"]
