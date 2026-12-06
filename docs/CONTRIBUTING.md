# Contributing to Bybit Scanner Bot

Thank you for contributing! Please follow the environment, architecture, code quality, security, and verification standards below before opening a pull request.

---

## Development Environment Setup

1. **Fork & Clone**
   ```bash
   git clone https://github.com/beydah/ByBit-Scanner-Bot.git
   cd ByBit-Scanner-Bot
   ```
2. **Create a Python `.venv` (Python 3.11+)**
   ```bash
   python -m venv .venv
   # Windows PowerShell: .\.venv\Scripts\Activate.ps1
   # Linux / macOS: source .venv/bin/activate
   pip install -e ".[dev]"
   pip install pip-audit
   ```
3. **Configure Local Environment**
   ```bash
   cp .env.example .env
   ```
4. **Install Web Control-Plane Dependencies (Optional for Frontend Work)**
   ```bash
   npm --prefix web install
   ```

---

## Required Verification Checks

All pull requests targeting `main` or `master` must pass these checks cleanly:

### 1. Python Lint (`ruff`)
```bash
ruff check .
```
- Follows `pyproject.toml` (`line-length = 120`, `target-version = "py311"`, rules `E`, `F`, `W`, `B`). Zero errors allowed.

### 2. Static Security Scan (`bandit`)
```bash
bandit -r src scripts -ll -q
```
- Must report zero medium/high security findings in `src/` and `scripts/`.

### 3. Dependency Vulnerability Audit (`pip-audit`)
```bash
pip-audit -r requirements.txt
```
- Ensures no known high-risk CVEs are introduced via Python dependencies.

### 4. Zero-Warning Test Suite (`pytest`)
```bash
PYTHONPATH=src pytest -v tests
```
- **Zero-Warning Requirement**: Every test in `tests/` must pass with **0 warnings** (`-W error` compatible; do not suppress new deprecation warnings globally).
- All tests must be deterministic and offline-safe (mock Bybit REST, Gemini, and `ccxt.async_support` calls; use `tmp_path` SQLite databases and loopback WebSockets).
- Respect package boundaries: `src/bybit_scanner/interfaces/mcp/server.py` must never import `bybit_scanner.interfaces.api`.

### 5. Next.js Production Build
```bash
npm --prefix web run build
```
- Must compile cleanly without TypeScript or Next.js bundler errors across all 5 views.

---

## Pull Request Conventions

- **Branching**: Branch from `main` using descriptive names (`feat/...`, `fix/...`, `docs/...`, `test/...`).
- **Scope**: Keep commits focused and free of generated artifacts (`.env`, `data/*.db*`, `web/.next/`, `*.log`).
- **Package Layout**: Keep application code inside `src/bybit_scanner/` (`core`, `domain`, `execution`, `integrations`, `market`, `strategy`, `interfaces`) with zero `.py` or `.md` files in the repository root.
- **Documentation**: Keep the canonical 5-file layout in `docs/` (`README.md`, `ARCHITECTURE.md`, `DEPLOYMENT.md`, `CONTRIBUTING.md`, `SECURITY.md`).
- **Language**: All code, comments, tests, and documentation must be written in English.
- **License**: By submitting a contribution, you agree that your work is licensed under the [MIT License](../LICENSE).
