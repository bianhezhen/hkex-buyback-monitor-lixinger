"""Generate the v1 full-market trade details, optionally using filter_tickers.txt."""
from report_cli import run


def main() -> int:
    return run(market=True, detail=True)


if __name__ == "__main__":
    raise SystemExit(main())
