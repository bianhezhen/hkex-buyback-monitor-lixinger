"""Generate the v1 watchlist trade details from Lixinger."""
from report_cli import run


def main() -> int:
    return run(detail=True)


if __name__ == "__main__":
    raise SystemExit(main())
