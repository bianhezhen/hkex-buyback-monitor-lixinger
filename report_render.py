"""The v1 six-column disclosure digest and fourteen-column trade report."""

from __future__ import annotations

import html
from collections import defaultdict
from datetime import date, datetime

from collect_market import share_class, unique_filings
from fetch_lixinger import HK, Announcement, BuybackRecord

WEEKDAY_CN = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]

# ---------------------------- CSS (identical to v1) ----------------------------
REPORT_CSS = """
<style>
  body {
    font-family: "PingFang TC", "Microsoft JhengHei", "Helvetica Neue", Arial, sans-serif;
    background: #f5f6f8;
    color: #222;
    margin: 24px;
    font-size: 13px;
  }
  h1 { font-size: 20px; margin-bottom: 4px; }
  h2 { font-size: 16px; margin-top: 28px; color: #1a365d; }
  .meta { color: #6b7280; font-size: 12px; margin: 4px 0 16px; }
  .empty { color: #888; font-style: italic; }

  /* ---- Digest (summary) table — matches hkex-monitor-main ---- */
  .digest-table {
    border-collapse: collapse;
    width: 100%;
    background: #ffffff;
    box-shadow: 0 1px 3px rgba(0,0,0,0.08);
    border: 1px solid #d0d4da;
    margin-bottom: 20px;
    font-size: 13px;
  }
  .digest-table thead th {
    background: #e5e8ec;
    color: #1a1a1a;
    font-weight: 600;
    padding: 10px 12px;
    text-align: center;
    border-bottom: 1px solid #c5c9d0;
    white-space: nowrap;
  }
  .digest-table tbody td {
    padding: 8px 12px;
    border-bottom: 1px solid #e6e8ec;
    text-align: center;
    vertical-align: middle;
    white-space: nowrap;
  }
  .digest-table tbody tr:nth-child(even) td { background: #fafbfc; }
  .digest-table tbody tr:hover td { background: #eef4fb; }
  .digest-table td.idx { color: #6b7280; width: 36px; }
  .digest-table td.name { text-align: center; font-weight: 500; }
  .digest-table td.num { text-align: right; font-variant-numeric: tabular-nums; }
  .digest-table td.title {
    text-align: left;
    white-space: normal;
    max-width: 420px;
    line-height: 1.45;
  }
  .digest-table td.code {
    font-family: "SFMono-Regular", Menlo, Consolas, monospace;
    color: #6b7280;
    font-size: 12px;
  }
  .digest-table td.serial a { color: #2563eb; text-decoration: none; }
  .digest-table td.serial a:hover { text-decoration: underline; }
</style>
"""

DETAIL_CSS = """
<style>
  body {
    font-family: "PingFang TC", "Microsoft JhengHei", "Helvetica Neue", Arial, sans-serif;
    background: #f5f6f8;
    color: #222;
    margin: 24px;
    font-size: 13px;
  }
  h1 { font-size: 20px; margin-bottom: 4px; }
  h2 { font-size: 16px; margin-top: 28px; color: #1a365d; }
  .meta { color: #6b7280; font-size: 12px; margin: 4px 0 16px; }
  .empty { color: #888; font-style: italic; }

  .detail-table {
    border-collapse: collapse;
    width: 100%;
    background: #ffffff;
    box-shadow: 0 1px 3px rgba(0,0,0,0.08);
    border: 1px solid #d0d4da;
    margin-bottom: 20px;
    font-size: 12px;
  }
  .detail-table thead th {
    background: #e5e8ec;
    color: #1a1a1a;
    font-weight: 600;
    padding: 8px 10px;
    text-align: center;
    border-bottom: 1px solid #c5c9d0;
    white-space: normal;
    vertical-align: middle;
    line-height: 1.35;
  }
  .detail-table tbody td {
    padding: 8px 10px;
    border-bottom: 1px solid #e6e8ec;
    text-align: center;
    vertical-align: middle;
    white-space: nowrap;
  }
  .detail-table tbody tr:nth-child(even) td { background: #fafbfc; }
  .detail-table tbody tr:hover td { background: #eef4fb; }
  .detail-table td.date { font-family: "SFMono-Regular", Menlo, Consolas, monospace; color: #444; }
  .detail-table td.num { text-align: right; font-variant-numeric: tabular-nums; }
  .detail-table td.num.green { color: #17a672; }
  .detail-table td.num.red   { color: #d0021b; }
  .detail-table td.pct.red   { color: #d0021b; font-variant-numeric: tabular-nums; }
</style>
"""

# ---------------------------- Formatting ----------------------------
def _fmt_cn_amount(v: float | None, currency: str = "") -> str:
    if v is None:
        return "—"
    a = abs(v)
    suffix = currency  # e.g. "港幣" / "美元"; empty for HKEX-default
    if a >= 1e8:
        return f"{v/1e8:.2f}億{suffix}"
    if a >= 1e4:
        return f"{v/1e4:.2f}萬{suffix}"
    return f"{v:,.0f}{suffix}"


def _fmt_cn_shares(v: int | None) -> str:
    if v is None:
        return "—"
    a = abs(v)
    if a >= 1e8:
        return f"{v/1e8:.2f}億"
    if a >= 1e4:
        return f"{v/1e4:.2f}萬"
    return f"{v:,}"


def _fmt_price(v: float | None, currency: str = "") -> str:
    if v is None:
        return "—"
    return f"{v:,.3f}{currency}"


def _fmt_pct(v: float | None) -> str:
    if v is None:
        return "—"
    return f"{v:.3f}%"


def _fmt_date(d: date | None) -> str:
    if d is None:
        return "—"
    return f"{d.isoformat()} ({WEEKDAY_CN[d.weekday()]})"


_CCY_CN = {
    "HKD": "港幣",
    "USD": "美元",
    "CNY": "人民幣",
    "RMB": "人民幣",
    "GBP": "英鎊",
    "EUR": "歐元",
    "SGD": "新加坡元",
    "JPY": "日圓",
}

_METHOD_CN = {
    "exchange": "於本交易所進行",
    "private arrangement": "私人安排",
}


def method_label(method: str | None) -> str:
    if not method:
        return "—"
    if method.lower() in _METHOD_CN:
        return _METHOD_CN[method.lower()]
    # Venue names other than SEHK (e.g. "london stock exchange") are kept
    # for reference, under v1's generic label.
    return f"於其他證券交易所進行({method})"


def _currency_label(method: str | None, ccy: str | None) -> str:
    """Non-HKD or off-exchange buybacks get a Chinese currency label.

    Same convention as v1: SEHK + HKD is the default and shown bare.
    """
    label = method_label(method)
    is_sehk_hkd = ("本交易所" in label) and (ccy or "HKD") == "HKD"
    if is_sehk_hkd:
        return ""
    return _CCY_CN.get(ccy or "", ccy or "")


# ---------------------------- Digest (summary) ----------------------------
def _digest_row(idx: int, r: Announcement) -> str:
    serial = ""
    if r.file_link:
        serial = (
            f'<a href="{html.escape(r.file_link)}" target="_blank" rel="noopener noreferrer" '
            f'title="公告 PDF 文件编号">{html.escape(r.serial)}</a>'
        )
    return (
        "<tr>"
        f'<td class="idx">{idx}</td>'
        f"<td>{r.published:%d/%m/%Y}</td>"
        f'<td class="code">{html.escape(r.stock_code or "")}</td>'
        f'<td class="name">{html.escape(r.stock_name or "")}</td>'
        f'<td class="title">{html.escape(r.title or "(无标题)")}</td>'
        f'<td class="serial">{serial}</td>'
        "</tr>"
    )


def build_digest_html(
    by_stock: dict[str, list[Announcement]],
    start_label: str,
    end_label: str,
) -> tuple[str, int]:
    """Render the summary digest. Returns (html_body, total_records_kept)."""
    today_str = datetime.now(HK).strftime("%Y-%m-%d")

    parts = [
        "<html><head><meta charset='utf-8'>",
        f"<title>HKEX 回购公告 — {today_str}</title>",
        REPORT_CSS,
        "</head><body>",
        f"<h1>HKEX 回购公告监控 — {today_str}</h1>",
        (
            '<div class="meta">'
            f"窗口：{html.escape(start_label)} → {html.escape(end_label)}"
            " · 数据源：理杏仁 API · 表格序号为公告 PDF 文件编号</div>"
        ),
    ]

    total = 0
    any_kept = False
    for code, items in unique_filings(by_stock).items():
        any_kept = True
        total += len(items)
        items_sorted = sorted(
            items, key=lambda r: (r.published, r.serial), reverse=True
        )
        display_name = items_sorted[0].stock_name or ""
        parts.append(f"<h2>{html.escape(display_name)}(股份代號：{html.escape(code)})</h2>")
        parts.append("<table class='digest-table'>")
        parts.append(
            "<thead><tr>"
            "<th>#</th><th>日期</th><th>股份代號</th><th>公司</th>"
            "<th>公告標題</th><th>表格序號</th>"
            "</tr></thead><tbody>"
        )
        for i, r in enumerate(items_sorted, 1):
            parts.append(_digest_row(i, r))
        parts.append("</tbody></table>")

    if not any_kept:
        parts.append('<div class="empty">窗口内无新回购公告。</div>')

    parts.append("</body></html>")
    return "\n".join(parts), total


# ---------------------------- Detail ----------------------------
def _render_stock_table(
    code: str,
    name: str,
    rows: list[BuybackRecord],
    bases: dict[str, int | None],
) -> str:
    # Compute in ascending trade order. Never add USD and HKD together.
    amounts = defaultdict(float)
    shares = defaultdict(int)
    incomplete = set()
    totals = []
    for row in sorted(rows, key=lambda r: r.trade_date or date.min):
        kind = share_class(row)
        currency = row.currency or "HKD"
        if row.total_amount is None:
            incomplete.add(currency)
        else:
            amounts[currency] += row.total_amount
        shares[kind] += row.shares or 0
        base = bases.get(kind)
        ratio = shares[kind] / base * 100 if base and shares[kind] else None
        amount = None if currency in incomplete else amounts[currency]
        totals.append((row, amount, shares[kind], ratio))

    parts: list[str] = []
    parts.append(f"<h2>{html.escape(name)}(股份代號：{html.escape(code)})</h2>")
    parts.append("<table class='detail-table'><thead><tr>")
    for h in [
        "日期", "回購方式", "最高價", "最低價", "成交均價",
        "回購股數", "回購用於註銷", "回購作為庫存股", "總金額",
        "本年内至今（自決議案通過以來）在交易所購回的股數",
        "本年内至今（自決議案通過以來）在交易所購回金額",
        "自決議通過以來回購股數佔通過決議時股本百分比",
        "本年内累計回購股數<br>(窗口內逐日累加)",
        "年内回購比例<br>(累計回購股數 / 窗口起始已發行股份)",
    ]:
        parts.append(f"<th>{h}</th>")
    parts.append("</tr></thead><tbody>")

    for r, cum_amt, cum_shares, ytd_ratio in reversed(totals):
        ccy = _currency_label(r.method, r.currency)
        cells = [
            ("date", _fmt_date(r.trade_date)),
            ("", method_label(r.method)),
            ("num", _fmt_price(r.high_price, ccy)),
            ("num", _fmt_price(r.low_price, ccy)),
            ("num green", _fmt_price(r.avg_price, ccy)),
            ("num", _fmt_cn_shares(r.shares)),
            ("num green", _fmt_cn_shares(r.cancel_shares)),
            ("num", _fmt_cn_shares(r.treasury_shares)),
            ("num red", _fmt_cn_amount(r.total_amount, ccy)),
            ("num", _fmt_cn_shares(r.ytd_shares)),
            ("num red", _fmt_cn_amount(cum_amt, ccy)),
            ("pct red", _fmt_pct(r.ytd_pct * 100 if r.ytd_pct is not None else None)),
            ("num red", _fmt_cn_shares(cum_shares)),
            ("pct red", _fmt_pct(ytd_ratio)),
        ]
        parts.append("<tr>")
        for cls, val in cells:
            cls_attr = f" class='{cls}'" if cls else ""
            parts.append(f"<td{cls_attr}>{html.escape(val)}</td>")
        parts.append("</tr>")

    parts.append("</tbody></table>")
    return "\n".join(parts)


def render_detail_html(
    by_stock: dict[str, list[BuybackRecord]],
    start_label: str,
    end_label: str,
    bases: dict[str, dict[str, int | None]] | None = None,
) -> str:
    bases = bases or {}
    today_str = datetime.now(HK).strftime("%Y-%m-%d")
    parts = [
        "<html><head><meta charset='utf-8'>",
        f"<title>HKEX 回購詳情 — {today_str}</title>",
        DETAIL_CSS,
        "</head><body>",
        f"<h1>HKEX 回購詳情 — {today_str}</h1>",
        (
            '<div class="meta">'
            f"窗口：{html.escape(start_label)} → {html.escape(end_label)}"
            " · 数据源：理杏仁 API · 金额按币种累计，比例按首笔回购前的股本估算</div>"
        ),
    ]
    any_kept = False
    for code in sorted(by_stock):
        rows = by_stock[code]
        if not rows:
            continue
        any_kept = True
        name = next((r.stock_name for r in rows if r.stock_name), "")
        parts.append(_render_stock_table(code, name, rows, bases.get(code, {})))
    if not any_kept:
        parts.append("<div class='empty'>窗口內無可解析的回購詳情公告。</div>")
    parts.append("</body></html>")
    return "\n".join(parts)
