"""Command-line options and output names shared by the v1 HTML entry points."""
from __future__ import annotations

import argparse
import sys
from datetime import date, datetime
from pathlib import Path

from collect_market import collect, report_bases
from fetch_lixinger import HK, load_tickers
from report_dates import periods, resolve_window
from report_render import build_digest_html, render_detail_html

ROOT = Path(__file__).resolve().parent
OUTPUT_DIR = Path.home() / "HK_Reports" / "hkex-buyback-monitor"


def parse_date(value: str) -> date:
    value = value.strip().replace("/", "-")
    return datetime.strptime(value, "%Y-%m-%d" if "-" in value else "%Y%m%d").date()


def write_report(tickers: list[str] | None, start: date, end: date, output_path: Path,
                 *, detail: bool = False, use_cache: bool = True) -> int:
    data = collect(start, end, tickers, announcements=not detail, details=detail,
                   use_cache=use_cache)
    if detail:
        body = render_detail_html(data.trades, start.isoformat(), end.isoformat(), report_bases(data))
        count = sum(map(len, data.trades.values()))
    else:
        body, count = build_digest_html(data.announcements, start.isoformat(), end.isoformat())
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(body, encoding="utf-8")
    print(f"{count} 条记录 → {output_path}")
    return count


def run(*, market: bool = False, detail: bool = False, v2: bool = False) -> int:
    today = datetime.now(HK).date()
    label = "回购明细（按交易日）" if detail else "回购公告汇总（按公告日）"
    parser = argparse.ArgumentParser(description=f"理杏仁港股{label}")
    window = parser.add_mutually_exclusive_group()
    window.add_argument("--period", choices=list(periods(today)), help="以结束日期为基准，默认 ytd")
    # Watchlist scripts historically allow --days to override --start.
    start_options = window if market and not v2 else parser
    start_options.add_argument("--start", type=parse_date, help="开始日期 YYYY-MM-DD")
    window.add_argument("--days", type=int, help="含结束日期在内的自然日数")
    parser.add_argument("--end", type=parse_date, default=today, help="结束日期，默认香港今天")
    parser.add_argument("--no-cache", action="store_true", help="直接查询理杏仁")
    parser.add_argument("-o", "--output", type=Path, help="HTML 输出文件")
    if not market:
        parser.add_argument("tickers", nargs="*", help="港股代码，默认读取 tickers.txt")
    elif detail:
        parser.add_argument("--no-filter", action="store_true", help="忽略股票名单，扫描全市场")
    args = parser.parse_args()
    if args.start and args.period:
        parser.error("--period 和 --start 不能同时使用")
    try:
        start, end = resolve_window(args.end, period=args.period, start=args.start, days=args.days)
        tickers = None
        if not market:
            tickers = args.tickers or load_tickers()
        elif detail and not args.no_filter:
            path = ROOT / ("all_tickers.txt" if v2 else "filter_tickers.txt")
            if path.is_file():
                tickers = load_tickers(path) or None
        prefix = "hkex_buyback"
        if market:
            prefix += "_all"
        if detail:
            prefix += "_detail"
        if v2:
            prefix += "_v2"
        output = args.output or OUTPUT_DIR / f"{prefix}_{start:%Y%m%d}_{end:%Y%m%d}.html"
        write_report(tickers, start, end, output, detail=detail, use_cache=not args.no_cache)
    except (OSError, ValueError, RuntimeError) as exc:
        print(f"[error] {exc}", file=sys.stderr)
        return 2
    return 0
