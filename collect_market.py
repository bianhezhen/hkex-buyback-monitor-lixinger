"""Shared Lixinger data collection for the v1 reports and local HTML site."""
from __future__ import annotations

from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Callable

import httpx

from fetch_lixinger import (
    DEFAULT_MAX_WORKERS, DEFAULT_RPS, HEADERS, HK, HTTP_LIMITS, HTTP_TIMEOUT,
    Announcement, BuybackRecord, RateLimiter, api_date, fetch_all_codes,
    fetch_announcement_candidates, fetch_company_info, fetch_history, fetch_repurchase,
    normalize_stock_code,
)
from report_dates import month_shift, periods


@dataclass
class MarketData:
    announcements: dict[str, list[Announcement]] = field(default_factory=dict)
    trades: dict[str, list[BuybackRecord]] = field(default_factory=dict)
    equity: dict[str, list[dict]] = field(default_factory=dict)


def share_class(row: BuybackRecord) -> str:
    return "A" if (row.security_type or "").upper() == "A SHARES" else "HK"


def capital_history(equity: list[dict], kind: str = "HK") -> list[tuple[date, int]]:
    """Balances by effective date. Do not divide A-share trades by H-share capital."""
    balances = {}
    for row in equity:
        day = api_date(row.get("date"))
        total, hk = row.get("capitalization"), row.get("capitalizationH")
        if kind == "A":
            value = total - hk if total and hk else None
        else:
            value = hk if hk is not None else total
        if day and value and value > 0:
            balances.setdefault(day, int(value))
    return sorted(balances.items())


def opening_balance(history: list[tuple[date, int]], first_trade: date) -> tuple[date | None, int | None]:
    return next((entry for entry in reversed(history) if entry[0] < first_trade), (None, None))


def report_bases(data: MarketData) -> dict[str, dict[str, int | None]]:
    bases = {}
    for code, rows in data.trades.items():
        first = {}
        for row in rows:
            kind = share_class(row)
            first[kind] = min(row.trade_date, first.get(kind, row.trade_date))
        bases[code] = {
            kind: opening_balance(capital_history(data.equity.get(code, []), kind), day)[1]
            for kind, day in first.items()
        }
    return bases


def buyback_filings(candidates: list[Announcement], trades: list[BuybackRecord]) -> list[Announcement]:
    """Keep srp and unambiguous same-day combined filings, not every next-day report."""
    reported = {a.published for a in candidates if not a.needs_trade}
    traded = {r.trade_date for r in trades if (r.method or "").lower() == "exchange"}
    counts = Counter(a.published for a in candidates)
    missing = traded - reported
    return [a for a in candidates if not a.needs_trade
            or (a.published in missing and counts[a.published] == 1)]


def unique_filings(by_stock: dict[str, list[Announcement]]) -> dict[str, list[Announcement]]:
    """A single filing can cover multiple counters. Keep the first selected code."""
    seen = set()
    result = {}
    for code in sorted(by_stock):
        for filing in by_stock[code]:
            if filing.file_link and filing.file_link in seen:
                continue
            seen.add(filing.file_link)
            result.setdefault(code, []).append(filing)
    return result


def _batch(label: str, codes: list[str], fetch: Callable) -> dict:
    """Fail the report on a missing response, retaining successful API caches."""
    result = {}
    with ThreadPoolExecutor(max_workers=DEFAULT_MAX_WORKERS) as pool:
        tasks = {pool.submit(fetch, code): code for code in codes}
        for i, task in enumerate(as_completed(tasks), 1):
            code = tasks[task]
            try:
                rows = task.result()
            except Exception as exc:
                for pending in tasks:
                    pending.cancel()
                raise RuntimeError(f"{label} {code} 获取失败，{exc}") from exc
            if rows:
                result[code] = rows
            if i % 500 == 0 or i == len(tasks):
                print(f"{label} {i}/{len(tasks)} · {len(result)} 只股票有记录", flush=True)
    return result


def collect(start: date, end: date, tickers: list[str] | None = None, *,
            announcements: bool = True, details: bool = True,
            use_cache: bool = True) -> MarketData:
    if start > end:
        raise ValueError("开始日期晚于结束日期")
    earliest = month_shift(end, -120)
    if start < earliest:
        raise ValueError("理杏仁单次查询区间不能超过十年")
    limiter = RateLimiter(DEFAULT_RPS)
    data = MarketData()
    with httpx.Client(headers=HEADERS, timeout=HTTP_TIMEOUT, limits=HTTP_LIMITS) as client:
        if tickers is None:
            companies = fetch_all_codes(client, limiter, use_cache=use_cache)
            info = {row["stockCode"]: row for row in companies}
            codes = sorted(info)
        else:
            codes = list(dict.fromkeys(normalize_stock_code(c) for c in tickers))
            if not codes:
                raise ValueError("股票名单为空")
            info = fetch_company_info(client, limiter, codes, use_cache=use_cache)

        print(f"理杏仁 {start} → {end} · {len(codes)} 只股票", flush=True)
        candidates = {}
        if announcements:
            candidates = _batch("公告", codes, lambda code: fetch_announcement_candidates(
                client, limiter, code, start, end, use_cache=use_cache))
        trade_codes = codes if details else [
            code for code, rows in candidates.items() if any(a.needs_trade for a in rows)
        ]
        trades = _batch("回购", trade_codes, lambda code: fetch_repurchase(
            client, limiter, code, start, end, use_cache=use_cache))
        for code, rows in candidates.items():
            filings = buyback_filings(rows, trades.get(code, []))
            if filings:
                data.announcements[code] = filings
        if details:
            data.trades = trades
            # Include a prior balance even when trading starts at the window boundary.
            # The site only needs opening balances for this year and the v1 examples.
            first = start if announcements else max(earliest, month_shift(start, -12))
            data.equity = _batch("股本", sorted(data.trades), lambda code: fetch_history(
                client, limiter, "equity-change", code, first, end, use_cache=use_cache))
        for group in (data.announcements, data.trades):
            for code, rows in group.items():
                for row in rows:
                    row.stock_name = info.get(code, {}).get("name") or row.stock_name
    return data


if __name__ == "__main__":
    collect(*periods(datetime.now(HK).date())["5y"])
