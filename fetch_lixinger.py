"""
Lixinger API client for HK share repurchase (回购) data.

Replaces the HKEX titleSearchServlet + FF305 PDF pipeline of
hkex-buyback-monitor_v1 with the Lixinger open platform:

  POST /hk/company/repurchase           逐日回购明细(单股票, 日期范围)
  POST /hk/company                      公司列表 / 指定代码的公司信息
  POST /hk/company/announcement         公告标题、公告日期和原文
  POST /hk/company/equity-change        历史股本

Lixinger rate limits: ≤36 req/s and ≤1000 req/min → default 12 rps via a
thread-safe token bucket, retry with exponential backoff on 429/5xx.

Responses are cached under data/cache/. Recent disclosures can arrive late.
"""

from __future__ import annotations

import html
import json
import logging
import os
import re
import threading
import time
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Iterable
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

import httpx
from report_dates import periods

logger = logging.getLogger(__name__)

# ---------------------------- Config ----------------------------
BASE_URL = "https://open.lixinger.com/api"
HEADERS = {
    "Content-Type": "application/json",
    "Accept-Encoding": "gzip, deflate",
}
HTTP_TIMEOUT = httpx.Timeout(60.0, read=30.0)
HTTP_LIMITS = httpx.Limits(max_connections=32, max_keepalive_connections=16)

# ≤36 req/s, ≤1000 req/min. 12 rps = 720/min, safely inside both limits.
DEFAULT_RPS = 12.0
DEFAULT_MAX_WORKERS = 12

CACHE_DIR = Path(__file__).with_name("data") / "cache"
HK = ZoneInfo("Asia/Hong_Kong")
CACHE_TTL = timedelta(hours=6)


def normalize_stock_code(code: str | int) -> str:
    value = str(code).strip().upper().removesuffix(".HK")
    if not re.fullmatch(r"[0-9]{1,5}", value):
        raise ValueError(f"无效的港股代码 {code!r}")
    return value.zfill(5)


def get_token() -> str:
    token = os.environ.get("LIXINGER_TOKEN", "").strip()
    if not token:
        raise RuntimeError(
            "环境变量 LIXINGER_TOKEN 未设置。请先 export LIXINGER_TOKEN=\"your-token\""
            "(Token 获取: https://www.lixinger.com/open/api/token)"
        )
    return token


# ---------------------------- Rate limiter ----------------------------
class RateLimiter:
    """Thread-safe token bucket shared across worker threads.

    Same design as the HKEX client in hkex-buyback-monitor_v1, tuned for
    Lixinger's 36 req/s + 1000 req/min limits.
    """

    def __init__(self, rps: float):
        self.interval = 1.0 / max(float(rps), 0.01)
        self._lock = threading.Lock()
        self._next_t = 0.0

    def acquire(self) -> None:
        with self._lock:
            now = time.monotonic()
            wait = self._next_t - now
            if wait > 0:
                self._next_t += self.interval
            else:
                self._next_t = now + self.interval
                wait = 0.0
        if wait > 0:
            time.sleep(wait)


# ---------------------------- HTTP primitive ----------------------------
def lixinger_post(
    client: httpx.Client,
    limiter: RateLimiter,
    path: str,
    payload: dict[str, Any],
    max_attempts: int = 4,
) -> list[dict]:
    """POST to the Lixinger API with token injection, rate limiting, retries.

    Raises RuntimeError with the API message on business errors (code != 1)
    or when retries are exhausted.
    """
    payload = {**payload, "token": get_token()}
    url = f"{BASE_URL}/{path}"
    last_exc: Exception | None = None
    for attempt in range(max_attempts):
        limiter.acquire()
        try:
            resp = client.post(url, json=payload)
            if resp.status_code == 429 or 500 <= resp.status_code < 600:
                last_exc = httpx.HTTPStatusError(
                    f"{resp.status_code} from {url}", request=resp.request, response=resp
                )
            else:
                if not resp.is_success:
                    raise RuntimeError(f"{path} HTTP {resp.status_code}")
                result = resp.json()
                if result.get("code") != 1:
                    message = str(result.get("message", "unknown")).replace(payload["token"], "***")
                    raise RuntimeError(f"{path} API error: {message}")
                if not isinstance(result.get("data"), list):
                    raise RuntimeError(f"{path} returned invalid data")
                return result["data"]
        except (httpx.HTTPError, ValueError) as e:
            last_exc = e
        if attempt < max_attempts - 1:
            time.sleep(2 ** attempt)
    raise RuntimeError(f"{path} failed after {max_attempts} attempts: {last_exc}")


# ---------------------------- Data model ----------------------------
def api_date(value: str | None) -> date | None:
    if not value:
        return None
    stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return stamp.astimezone(HK).date() if stamp.tzinfo else stamp.date()


@dataclass
class Announcement:
    stock_code: str
    published: date
    title: str
    file_link: str
    stock_name: str = ""
    needs_trade: bool = False  # ndd_r also includes pure changes of capital

    @property
    def serial(self) -> str:
        # Lixinger exposes the PDF filename, not HKEX's internal NEWS_ID.
        name = Path(urlsplit(self.file_link).path).name
        match = re.fullmatch(r"(\d+)(?:_[ce])?\.pdf", name, re.I)
        return match[1] if match else "PDF"


@dataclass
class BuybackRecord:
    stock_code: str
    trade_date: date | None
    method: str | None            # methodOfPurchase, e.g. "exchange"
    high_price: float | None
    low_price: float | None
    avg_price: float | None
    shares: int | None            # num: 当日回购股数
    cancel_shares: int | None     # totalSharesForCancellation: 拟注销
    treasury_shares: int | None   # totalSharesForTreasury: 拟持作库存股
    total_amount: float | None    # totalPaid
    ytd_shares: int | None        # numPurchasedInYearSinceResolution
    ytd_pct: float | None         # ratioPurchasedSinceResolution (小数)
    currency: str | None
    board_type: str | None
    form_date: date | None        # 理杏仁报表日期，可能晚于公告日
    stock_name: str | None = None  # filled from /hk/company by the generators
    security_type: str | None = None

    @classmethod
    def from_api(cls, raw: dict) -> "BuybackRecord":
        shares, amount = _int(raw.get("num")), raw.get("totalPaid")
        avg = raw.get("avgPrice")
        if avg is None and shares and amount is not None:
            avg = amount / shares
        return cls(
            stock_code=normalize_stock_code(raw["stockCode"]),
            trade_date=api_date(raw.get("date")),
            method=raw.get("methodOfPurchase") or raw.get("methodOfRepurchase"),
            high_price=raw.get("highestPrice"),
            low_price=raw.get("lowestPrice"),
            avg_price=avg,
            shares=shares,
            cancel_shares=_int(raw.get("totalSharesForCancellation")),
            treasury_shares=_int(raw.get("totalSharesForTreasury")),
            total_amount=amount,
            ytd_shares=_int(raw.get("numPurchasedInYearSinceResolution")),
            ytd_pct=raw.get("ratioPurchasedSinceResolution"),
            currency=raw.get("currency"),
            board_type=raw.get("boardType"),
            form_date=api_date(raw.get("formDate")),
            stock_name=raw.get("company"),
            security_type=raw.get("securityType"),
        )


def _int(v: Any) -> int | None:
    return int(v) if isinstance(v, (int, float)) and v is not None else None


# ---------------------------- Cache ----------------------------
def _cache_path(key: str) -> Path:
    return CACHE_DIR / f"{key}.json"


def _cache_get(key: str, end: date, today: date) -> list[dict] | None:
    p = _cache_path(key)
    if not p.is_file():
        return None
    try:
        blob = json.loads(p.read_text(encoding="utf-8"))
        fetched_at = datetime.fromisoformat(blob["fetched_at"])
        if fetched_at.tzinfo is None:
            fetched_at = fetched_at.replace(tzinfo=HK)
        records = blob["records"]
        if not isinstance(records, list):
            raise ValueError("invalid cache")
        # A result fetched before a late filing must not become permanent
        # just because the query's end date has passed.
        if (end < today and fetched_at.date() >= end + timedelta(days=7)
                or datetime.now(HK) - fetched_at < CACHE_TTL):
            return records
    except (KeyError, TypeError, ValueError):
        logger.warning("cache entry corrupt, ignoring: %s", p)
    return None


def _cache_put(key: str, records: list[dict]) -> None:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    p = _cache_path(key)
    p.write_text(
        json.dumps(
            {"fetched_at": datetime.now(HK).isoformat(), "records": records},
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )


def fetch_history(
    client: httpx.Client, limiter: RateLimiter, endpoint: str, code: str,
    start: date, end: date, *, use_cache: bool = True,
) -> list[dict]:
    """Read a dated series, also reusing a covering five-year site download."""
    code = normalize_stock_code(code)
    today = datetime.now(HK).date()
    key = f"{endpoint}_{code}_{start}_{end}"
    if use_cache:
        first, last = periods(today)["5y"]
        keys = [key]
        if first <= start <= end <= last:
            keys.append(f"{endpoint}_{code}_{first}_{last}")
        for candidate in dict.fromkeys(keys):
            cached = _cache_get(candidate, end if candidate == key else last, today)
            if cached is not None:
                if candidate == key:
                    return cached
                return [r for r in cached if start <= api_date(r["date"]) <= end]

    rows = lixinger_post(client, limiter, f"hk/company/{endpoint}", {
        "stockCode": code, "startDate": start.isoformat(), "endDate": end.isoformat(),
    })
    if endpoint == "announcement":
        # Combined next-day filings may be classified as changes of capital.
        rows = [r for r in rows if {"srp", "ndd_r"}.intersection(r.get("types") or [])]
    if use_cache:
        _cache_put(key, rows)
    return rows


def fetch_repurchase(
    client: httpx.Client, limiter: RateLimiter, code: str, start: date, end: date,
    *, use_cache: bool = True,
) -> list[BuybackRecord]:
    code = normalize_stock_code(code)
    rows = fetch_history(client, limiter, "repurchase", code, start, end, use_cache=use_cache)
    result = []
    seen = set()
    for row in rows:
        record = BuybackRecord.from_api(row)
        if record.stock_code != code:
            raise ValueError(f"{code} 回购明细返回了其他股票的数据")
        if not record.trade_date or not start <= record.trade_date <= end:
            continue
        key = (record.trade_date, record.method, record.currency, record.security_type,
               record.shares, record.total_amount)
        if key not in seen:
            seen.add(key)
            result.append(record)
    return result


def fetch_announcement_candidates(
    client: httpx.Client, limiter: RateLimiter, code: str, start: date, end: date,
    *, use_cache: bool = True,
) -> list[Announcement]:
    code = normalize_stock_code(code)
    rows = fetch_history(client, limiter, "announcement", code, start, end, use_cache=use_cache)
    result = []
    seen = set()
    for row in rows:
        title = html.unescape(row.get("linkText") or "").strip()
        types = row.get("types") or []
        if "srp" not in types and "ndd_r" not in types:
            continue
        published = api_date(row.get("date"))
        if not published or not start <= published <= end:
            continue
        url = (row.get("linkUrl") or "").strip()
        parsed = urlsplit(url)
        if parsed.scheme != "https" or parsed.netloc not in {"www1.hkexnews.hk", "www.hkexnews.hk"}:
            url = ""
        key = url or (published, title)
        if key not in seen:
            seen.add(key)
            result.append(Announcement(code, published, title, url, needs_trade="srp" not in types))
    return result


def fetch_company_info(
    client: httpx.Client, limiter: RateLimiter, codes: Iterable[str], *, use_cache: bool = True,
) -> dict[str, dict]:
    """The stockCodes filter accepts at most 100 codes per request."""
    codes = list(dict.fromkeys(normalize_stock_code(c) for c in codes))
    today = datetime.now(HK).date()
    market = _cache_get("companies", today, today) if use_cache else None
    lookup = {c["stockCode"]: c for c in market or []}
    missing = [code for code in codes if code not in lookup]
    for i in range(0, len(missing), 100):
        rows = lixinger_post(client, limiter, "hk/company",
                             {"pageIndex": 0, "stockCodes": missing[i:i+100]})
        lookup.update({r["stockCode"]: r for r in rows})
    return {code: lookup[code] for code in codes if code in lookup}


def fetch_all_codes(
    client: httpx.Client, limiter: RateLimiter, *, use_cache: bool = True,
) -> list[dict]:
    today = datetime.now(HK).date()
    if use_cache:
        cached = _cache_get("companies", today, today)
        if cached:
            return cached
    out = {}
    page = 0
    while True:
        rows = lixinger_post(client, limiter, "hk/company", {"pageIndex": page})
        before = len(out)
        out.update({r["stockCode"]: r for r in rows})
        if len(rows) < 500:
            break
        if len(out) == before:
            raise RuntimeError("理杏仁公司列表重复返回同一页")
        page += 1
    if not out:
        raise RuntimeError("理杏仁返回的公司列表为空")
    companies = list(out.values())
    if use_cache:
        _cache_put("companies", companies)
    return companies


# ---------------------------- Tickers file ----------------------------
def load_tickers(path: Path | None = None) -> list[str]:
    """Load the watchlist, one code per line (labels/comments allowed)."""
    p = path or Path(os.environ.get("TICKERS_FILE", Path(__file__).with_name("tickers.txt")))
    if not p.exists():
        raise FileNotFoundError(
            f"tickers file not found: {p}. Create it with one HK code per line (e.g. 00700)."
        )
    out: list[str] = []
    for line in p.read_text(encoding="utf-8").splitlines():
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        s = s.split("#", 1)[0].strip()
        if not s:
            continue
        out.append(normalize_stock_code(s.split()[0]))
    # Preserve order, drop duplicates (v1's file contains a few).
    return list(dict.fromkeys(out))
