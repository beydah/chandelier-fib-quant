"""Unified CLI entrypoint supporting api, mcp, headless, and gui runtime modes."""

import argparse
import sys
from typing import Optional, Sequence

import uvicorn

from backend.core import config as M_Bybit


def build_parser() -> argparse.ArgumentParser:
    """Create the argument parser for the Bybit Scanner Bot CLI."""
    settings = M_Bybit.get_settings()
    parser = argparse.ArgumentParser(
        prog="bybit-scanner-bot",
        description="Run the Bybit ZigZag-Fibonacci Scanner Bot in API, MCP, headless, or GUI mode.",
    )
    parser.add_argument(
        "--mode",
        choices=["api", "mcp", "headless", "gui"],
        default="api",
        help="Runtime mode to launch (default: api).",
    )
    parser.add_argument(
        "--host",
        default=settings.api_host,
        help="Bind host for FastAPI mode.",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=settings.api_port,
        help="Bind port for FastAPI mode.",
    )
    return parser


def _run_api(host: str, port: int) -> int:
    uvicorn.run("backend.api.app:app", host=host, port=port, reload=False)
    return 0


def _run_mcp() -> int:
    from backend.mcp.server import mcp

    mcp.run(transport="stdio")
    return 0


def _run_headless() -> int:
    import headless_main

    return int(headless_main.main())


def _run_gui() -> int:
    from PyQt6.QtWidgets import QApplication
    from frontend.controller import C_Main_Window

    qt_app = QApplication(sys.argv)
    M_Bybit.F_Get_Settings()
    window = C_Main_Window()
    window.show()
    return int(qt_app.exec())


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Dispatch execution based on the selected CLI runtime mode."""
    parser = build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)

    if args.mode == "api":
        return _run_api(host=args.host, port=args.port)
    if args.mode == "mcp":
        return _run_mcp()
    if args.mode == "headless":
        return _run_headless()
    if args.mode == "gui":
        return _run_gui()
    return 1


if __name__ == "__main__":
    sys.exit(main())
