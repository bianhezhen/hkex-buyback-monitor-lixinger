"""The v1 per-stock variant reads all_tickers.txt when present."""
from report_cli import run


def main() -> int:
    return run(market=True, detail=True, v2=True)


if __name__ == "__main__":
    raise SystemExit(main())
