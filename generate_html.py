"""Generate the v1 watchlist disclosure digest from Lixinger."""
from datetime import date
from pathlib import Path

from report_cli import run, write_report


def generate_html_report(tickers: list[str], start: date, end: date,
                         output_path: Path, use_cache: bool = True) -> int:
    return write_report(tickers, start, end, output_path, use_cache=use_cache)


def main() -> int:
    return run()


if __name__ == "__main__":
    raise SystemExit(main())
