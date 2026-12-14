"""The v1 activity signals, based on Lixinger on-exchange trades."""
from __future__ import annotations

from datetime import date, timedelta
import json
from pathlib import Path

from collect_market import MarketData, capital_history, opening_balance
from fetch_lixinger import BuybackRecord


def analyze(data: MarketData, today: date):
    start = today.replace(month=1, day=1)
    week, month = today - timedelta(days=6), today - timedelta(days=29)
    lookback = start - timedelta(days=90)

    def window(rows: list[BuybackRecord], first: date, last=today):
        subset = [r for r in rows if first <= r.trade_date <= last]
        return {
            "days": len({r.trade_date for r in subset}),
            "shares": sum(r.shares for r in subset),
            "hkd": round(sum(r.total_amount or 0 for r in subset if r.currency == "HKD"), 2),
            "other": sum(r.currency != "HKD" or r.total_amount is None for r in subset),
        }

    companies = []
    stats = {k: {"companies": 0, "hkd": 0, "other": 0} for k in ("y", "m", "w", "prevWeek", "prevMonth")}
    active_days = set()
    for code, records in sorted(data.trades.items()):
        rows = [r for r in records if (r.method or "").lower() == "exchange"
                and r.shares and r.trade_date and lookback <= r.trade_date <= today]
        if not rows:
            continue
        rows.sort(key=lambda r: r.trade_date)
        active_days.update(r.trade_date for r in rows if r.currency == "HKD" and r.total_amount)
        samples = {"y": window(rows, start), "m": window(rows, month), "w": window(rows, week),
                   "prevWeek": window(rows, week - timedelta(days=7), week - timedelta(days=1)),
                   "prevMonth": window(rows, month - timedelta(days=30), month - timedelta(days=1))}
        for k, sub in samples.items():
            stats[k]["companies"] += int(sub["days"] > 0)
            stats[k]["hkd"] += sub["hkd"]
            stats[k]["other"] += sub["other"]
        if not any(samples[k]["days"] for k in ("y", "m", "w")):
            continue
        y, m, w = samples["y"], samples["m"], samples["w"]
        days = sorted({r.trade_date for r in rows})
        last = days[-1]
        first = next((d for d in days if d >= start), None)
        age = (today - last).days
        history = capital_history(data.equity.get(code, []))
        base_day, base = opening_balance(history, first) if first else (None, None)
        bases = [value for day, value in history if base_day and base_day <= day <= last]
        unstable = bool(bases and max(bases) > 1.25 * min(bases))
        ratio = (100 * y["shares"] / base) if base and not unstable and y["days"] else None
        # Distinct trading dates prevent multiple fills on one day from counting as persistence.
        buckets = {(today - d).days // 7 for d in days if 0 <= (today - d).days < 28}
        preceding = sum(0 <= (last - d).days < 30 for d in days)
        signals = {}
        event = None
        for i, d in enumerate(days):
            if d < month:
                continue
            gap = (d - days[i-1]).days if i else None
            if gap is None or gap >= 60:
                event = d
                signals["start"] = f"{d:%m-%d} " + ("前90天未见" if gap is None else f"间隔{gap}天恢复")
        if ratio is not None and ratio >= 1:
            signals["large"] = f"年内回购 {ratio:.2f}%"
        if m["days"] >= 8 and w["days"] and len(buckets) >= 3:
            signals["steady"] = f"近4周覆盖{len(buckets)}周"
        if age >= 7 and preceding >= 4:
            signals["pause"] = f"{age}天未见 · 此前{preceding}天有回购"
        if (first and (today - first).days >= 30 and y["days"] <= 3 and ratio is not None
                and 0 < ratio < 0.01 and not y["other"] and 0 < y["hkd"] <= 1_000_000):
            signals["small"] = f"年内仅{y['days']}天"
        companies.append(dict(code=code, name=rows[-1].stock_name or code, security=rows[-1].security_type or "",
                              first=first, last=last, event=event, age=age, ratio=ratio, base=base,
                              baseDay=base_day, unstable=unstable, signals=signals, y=y, m=m, w=w,
                              months=len({d.month for d in days if d >= start}),
                              ticks=[(today - d).days for d in days if d >= month]))
    if not companies:
        raise ValueError("No current market transactions available")
    stats["w"]["dates"] = sum(day >= week for day in active_days)
    stats["prevWeek"]["dates"] = sum(week - timedelta(days=7) <= day < week for day in active_days)
    return {"date": today,
            "latest": max(c["last"] for c in companies), "stats": stats, "companies": companies,
            "week": week, "month": month, "start": start}


def write_insights(data: MarketData, output: Path, today: date):
    result = analyze(data, today)
    payload = json.dumps(result, ensure_ascii=False, separators=(",", ":"), default=str, allow_nan=False)
    templates = Path(__file__).resolve().parent / "templates"
    html = (templates / "insights.html").read_text(encoding="utf-8")
    html = html.replace("/* SCRIPT */", (templates / "insights.js").read_text(encoding="utf-8"))
    output.write_text(html.replace("{{data}}", payload.replace("<", r"\u003c")), encoding="utf-8")
    print(f"Insights: {len(result['companies'])} stocks. Latest transaction: {result['latest']}")
