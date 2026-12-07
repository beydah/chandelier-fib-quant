"""Architecture, layout, import-boundary, and fresh-subprocess CLI smoke tests."""

import ast
import json
import os
from pathlib import Path
import subprocess  # nosec B404
import sys

REPO_ROOT = Path(__file__).resolve().parent.parent
SRC_PKG = REPO_ROOT / "src" / "bybit_scanner"


def _collect_imported_modules(py_file: Path) -> set[str]:
    tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
    modules: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                modules.add(alias.name)
        elif isinstance(node, ast.ImportFrom) and node.module:
            modules.add(node.module)
    return modules


def test_clean_root_and_src_package_layout() -> None:
    root_py = list(REPO_ROOT.glob("*.py"))
    root_md = list(REPO_ROOT.glob("*.md"))
    assert root_py == [], f"Unexpected root Python files: {[p.name for p in root_py]}"
    assert root_md == [], f"Unexpected root Markdown files: {[p.name for p in root_md]}"

    assert not (REPO_ROOT / "backend").exists(), "Legacy backend/ directory must not exist"
    assert not (REPO_ROOT / "frontend").exists(), "Legacy frontend/ directory must not exist"

    expected_subdirs = [
        SRC_PKG,
        SRC_PKG / "core",
        SRC_PKG / "domain",
        SRC_PKG / "execution",
        SRC_PKG / "integrations",
        SRC_PKG / "strategy",
        SRC_PKG / "market",
        SRC_PKG / "interfaces" / "api",
        SRC_PKG / "interfaces" / "mcp",
    ]
    for subdir in expected_subdirs:
        assert subdir.is_dir(), f"Missing package directory: {subdir}"
        assert (subdir / "__init__.py").is_file(), f"Missing __init__.py in {subdir}"


def test_mcp_and_api_import_isolation() -> None:
    mcp_server_py = SRC_PKG / "interfaces" / "mcp" / "server.py"
    mcp_imports = _collect_imported_modules(mcp_server_py)
    assert not any("interfaces.api" in mod for mod in mcp_imports), (
        f"interfaces/mcp/server.py must not import interfaces.api: {sorted(mcp_imports)}"
    )

    api_routes_py = SRC_PKG / "interfaces" / "api" / "routes.py"
    routes_imports = _collect_imported_modules(api_routes_py)
    assert not any("interfaces.mcp" in mod for mod in routes_imports), (
        f"interfaces/api/routes.py must not import interfaces.mcp: {sorted(routes_imports)}"
    )


def test_fresh_subprocess_mcp_import_and_cli_walk_forward(tmp_path: Path) -> None:
    env = os.environ.copy()
    env["PYTHONPATH"] = str(REPO_ROOT / "src")
    env["BYBIT_DB_PATH"] = str(tmp_path / "subprocess_test.db")

    mcp_check = subprocess.run(  # nosec B603
        [
            sys.executable,
            "-c",
            (
                "import asyncio, bybit_scanner.interfaces.mcp.server as s; "
                "tools = asyncio.run(s.mcp.list_tools()); "
                "assert len(tools) == 19, f'Expected 19 tools, got {len(tools)}'"
            ),
        ],
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert mcp_check.returncode == 0, f"MCP import check failed:\n{mcp_check.stderr}"

    wf_cmd = subprocess.run(  # nosec B603
        [
            sys.executable,
            "-m",
            "bybit_scanner",
            "--mode",
            "walk-forward",
            "--symbol",
            "BTCUSDT",
            "--use-synthetic",
            "--json",
        ],
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert wf_cmd.returncode == 0, f"CLI walk-forward failed:\n{wf_cmd.stderr}"
    payload = json.loads(wf_cmd.stdout)
    assert payload["symbol"] == "BTCUSDT"
    assert payload["source"] == "synthetic"
    assert "sensitivity_matrix" in payload
    assert "walk_forward" in payload
    assert "oos_summary" in payload
    assert "stability_ratio" in payload
