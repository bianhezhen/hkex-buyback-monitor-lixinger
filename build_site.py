"""Build the v1 HTML reports, usable locally without a web server."""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
import json
from pathlib import Path

from collect_market import MarketData, collect, report_bases, unique_filings
from fetch_lixinger import HK
from insights import write_insights
from report_dates import periods
from report_render import build_digest_html, method_label, render_detail_html

TEMPLATES = Path(__file__).with_name("templates")
LABELS = {"announcements": "回购公告汇总", "details": "回购明细"}


def market_rows(data: MarketData) -> dict[str, list]:
    filings, trades = [], []
    by_day = defaultdict(list)
    for code, items in data.announcements.items():
        for item in items:
            by_day[code, item.published].append(item)
    for code, items in unique_filings(data.announcements).items():
        for item in items:
            filings.append([item.published.isoformat(), code, item.stock_name,
                            item.title, item.serial, item.file_link])
    for code, rows in data.trades.items():
        form_counts = Counter(r.form_date for r in rows)
        day_counts = Counter(r.trade_date for r in rows)
        for r in rows:
            # formDate belongs to the repurchase dataset and is not a publication date.
            matches = by_day.get((code, r.trade_date), [])
            same_day = (
                len(matches) == 1 and (r.method or "").lower() == "exchange"
                and day_counts[r.trade_date] == 1 and r.form_date and form_counts[r.form_date] == 1
                and 0 < (r.form_date - r.trade_date).days <= 7
                and not any((code, r.trade_date + timedelta(days=i)) in by_day
                            for i in range(1, (r.form_date - r.trade_date).days))
            )
            item = matches[0] if same_day else None
            trades.append([
                r.trade_date.isoformat(), code, r.stock_name, method_label(r.method), r.currency,
                r.high_price, r.low_price, r.shares, r.total_amount, r.cancel_shares,
                r.treasury_shares, r.ytd_shares, r.ytd_pct * 100 if r.ytd_pct is not None else None,
                item.published.isoformat() if item else None, r.avg_price, item.file_link if item else None,
            ])
    filings.sort(key=lambda r: (r[0], r[1], r[4]), reverse=True)
    trades.sort(key=lambda r: (r[0], r[1]), reverse=True)
    return {"announcements": filings, "details": trades}


def write_archives(data: MarketData, dest: Path) -> tuple[int, int]:
    """Regenerate the two v1 examples using the same issuers and date bounds."""
    april = {
        code: [r for r in data.announcements.get(code, [])
               if date(2026, 4, 4) <= r.published <= date(2026, 4, 11)]
        for code in ("00700", "01810")
    }
    digest, count = build_digest_html(april, "2026-04-04", "2026-04-11")
    march = [r for r in data.trades.get("00700", [])
             if date(2026, 3, 1) <= r.trade_date <= date(2026, 3, 31)]
    snapshot = MarketData(trades={"00700": march}, equity=data.equity)
    detail = render_detail_html(snapshot.trades, "2026-03-01", "2026-03-31", report_bases(snapshot))
    (dest / "hkex_buyback_20260404_20260411.html").write_text(digest, encoding="utf-8")
    (dest / "hkex_buyback_detail_20260301_20260331.html").write_text(detail, encoding="utf-8")
    return count, len(march)


def build(now: datetime, data: MarketData, dest: Path) -> None:
    today = now.date()
    rows = market_rows(data)
    if not all(rows.values()):
        raise ValueError("未获取到有效公告或明细，保留原有报告")
    dest.mkdir(parents=True, exist_ok=True)
    write_insights(data, dest / "insights.html", today)
    filing_count, trade_count = write_archives(data, dest)
    stamp = now.strftime("%Y-%m-%d %H:%M")
    template = (TEMPLATES / "report.html").read_text(encoding="utf-8")
    css = (TEMPLATES / "report.css").read_text(encoding="utf-8")
    js = (TEMPLATES / "report.js").read_text(encoding="utf-8")
    template = template.replace('<link rel="stylesheet" href="report.css">', f"<style>{css}</style>")
    template = template.replace('<script src="report.js"></script>', f"<script>{js}</script>")
    links = ['<a href="insights.html"><span><strong>回购洞察</strong>'
             '<small>启动与恢复、高比例、持续性、停顿和小额回购</small></span>'
             '<span class="dates">今年 · 30 天 · 7 天</span></a>']
    for kind, records in rows.items():
        label = LABELS[kind]
        unit = "份公告" if kind == "announcements" else "条回购记录"
        count = sum(r[0][:4] == str(today.year) for r in records)
        links.append(f'<a href="{kind}.html"><span><strong>{label}</strong>'
                     f'<small>今年以来 · {count:,} {unit}</small></span>'
                     '<span class="dates">可查近 5 年</span></a>')
        config = {"kind": kind, "ranges": periods(today), "stamp": stamp}
        page = template.replace("{{kind}}", kind).replace("{{title}}", label)
        page = page.replace("{{config}}", json.dumps(config, default=str))
        payload = json.dumps(records, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
        page = page.replace("{{records}}", payload.replace("<", r"\u003c"))
        (dest / f"{kind}.html").write_text(page, encoding="utf-8")
        print(f"{label} · 年内 {count:,} · 近五年 {len(records):,}")
    index = (TEMPLATES / "index.html").read_text(encoding="utf-8")
    index = index.replace("<!-- updated -->", f" · 更新于 {stamp}（香港时间）")
    index = index.replace("<!-- latest -->", '<nav class="latest" aria-label="全市场动态报告">'
                          + "".join(links) + "</nav>")
    index = index.replace("{{filings}}", str(filing_count)).replace("{{trades}}", str(trade_count))
    (dest / "index.html").write_text(index, encoding="utf-8")
    print(f"报告首页 → {dest / 'index.html'}")


def main() -> None:
    parser = argparse.ArgumentParser(description="用理杏仁近五年的数据生成港股回购报告")
    parser.add_argument("dest", type=Path, nargs="?", default=Path("site"))
    parser.add_argument("--no-cache", action="store_true", help="直接查询理杏仁")
    args = parser.parse_args()
    now = datetime.now(HK)
    data = collect(*periods(now.date())["5y"], use_cache=not args.no_cache)
    build(now, data, args.dest)


if __name__ == "__main__":
    main()
