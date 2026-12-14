"""Generate the v1 full-market disclosure digest from Lixinger."""
from report_cli import run


def main() -> int:
    return run(market=True)


if __name__ == "__main__":
    raise SystemExit(main())
