"""Shared inclusive date ranges for CLI reports (identical to v1)."""

import calendar
from datetime import date, timedelta


def month_shift(day: date, months: int) -> date:
    year, month = divmod(day.year * 12 + day.month - 1 + months, 12)
    return date(year, month + 1, min(day.day, calendar.monthrange(year, month + 1)[1]))


def periods(end: date) -> dict[str, tuple[date, date]]:
    yesterday = end - timedelta(days=1)
    return {
        "ytd": (end.replace(month=1, day=1), end),
        "yesterday": (yesterday, yesterday),
        "1w": (end - timedelta(days=6), end),
        "30d": (end - timedelta(days=29), end),
        "6m": (month_shift(end, -6), end),
        "3y": (month_shift(end, -36), end),
        "5y": (month_shift(end, -60), end),
    }


def month_windows(start: date, end: date):
    while start <= end:
        following = month_shift(start.replace(day=1), 1)
        yield start, min(end, following - timedelta(days=1))
        start = following


def resolve_window(end: date, *, period=None, start=None, days=None):
    if days is not None:
        if days < 1:
            raise ValueError("--days must be positive")
        return end - timedelta(days=days - 1), end
    if start is not None:
        if start > end:
            raise ValueError("--start must not be after --end")
        return start, end
    return periods(end)[period or "ytd"]
