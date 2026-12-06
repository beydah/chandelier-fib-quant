"""Module entrypoint enabling `python -m bybit_scanner`."""

from bybit_scanner.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
