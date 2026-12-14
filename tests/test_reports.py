"""Offline checks of the Lixinger-to-v1 report contract."""

from datetime import date
from pathlib import Path
import re
import tempfile
import unittest
from unittest.mock import patch

from build_site import market_rows
from collect_market import collect, report_bases
from insights import analyze
from report_cli import write_report
from report_render import build_digest_html, render_detail_html


START = date(2026, 1, 1)
END = date(2026, 1, 8)
PDF = "https://www1.hkexnews.hk/listedco/listconews/sehk/2026/0102/2026010201234_c.pdf"


def api_response(client, limiter, path, params):
    if path == "hk/company":
        return [{"stockCode": code, "name": "甲 & 乙"} for code in params["stockCodes"]]
    if path == "hk/company/announcement":
        combined = dict(date="2026-01-02", linkText="變動及購回", types=["ndd_r"], linkUrl=PDF)
        return [
            combined, combined,
            dict(date="2026-01-04", linkText="股本變動", types=["ndd_r"], linkUrl=PDF.replace("1234", "9999")),
            dict(date="2026-01-06", linkText="翌日披露報表", types=["srp"], linkUrl=PDF.replace("1234", "8888")),
            dict(date="2026-01-02", linkText="月報表", types=["mr"], linkUrl=PDF.replace("1234", "5555")),
        ]
    if path == "hk/company/repurchase":
        trade = dict(stockCode=params["stockCode"], date="2026-01-01T16:00:00Z", formDate="2026-01-05",
                     securityType="ORD", num=100, totalPaid=500, methodOfPurchase="exchange",
                     currency="HKD", ratioPurchasedSinceResolution=0.01221)
        return [
            dict(trade, date="2026-01-05", formDate="2026-01-07", currency="USD",
                 methodOfPurchase="nasdaq", totalPaid=200),
            trade, trade,
        ]
    if path == "hk/company/equity-change":
        return [
            dict(date="2026-01-02", capitalizationH=12000),
            dict(date="2025-12-31", capitalizationH=10000, capitalization=20000),
        ]
    raise AssertionError(path)


class ReportTests(unittest.TestCase):
    def setUp(self):
        with patch("fetch_lixinger.lixinger_post", side_effect=api_response):
            self.data = collect(START, END, ["700", "0700.HK"], use_cache=False)

    def test_combined_filing_and_announcement_date(self):
        summary, count = build_digest_html(self.data.announcements, str(START), str(END))
        self.assertEqual(count, 2)
        self.assertIn("甲 &amp; 乙", summary)
        self.assertIn("變動及購回", summary)
        self.assertNotIn("股本變動", summary)
        self.assertIn("06/01/2026", summary)
        self.assertIn(f'href="{PDF}"', summary)
        self.assertIn(">2026010201234</a>", summary)
        self.assertEqual(summary.count("<th>"), 6)

    def test_trade_date_multiple_currencies_and_opening_balance(self):
        body = render_detail_html(self.data.trades, str(START), str(END), report_bases(self.data))
        rows = [re.findall(r"<td[^>]*>(.*?)</td>", tr) for tr in body.split("<tbody>")[1].split("<tr>")[1:]]
        self.assertEqual([len(r) for r in rows], [14, 14])
        self.assertEqual(rows[1][0], "2026-01-02 (周五)")
        self.assertEqual(rows[1][4], "5.000")
        self.assertEqual(rows[1][10:], ["500", "1.221%", "100", "1.000%"])
        self.assertEqual(rows[0][10:], ["200美元", "1.221%", "200", "2.000%"])
        result = analyze(self.data, END)
        self.assertEqual(result["stats"]["y"]["hkd"], 500)
        self.assertEqual(result["companies"][0]["ratio"], 1.0)
        self.data.equity["00700"][0]["capitalizationH"] = 40000
        volatile = analyze(self.data, END)["companies"][0]
        self.assertIsNone(volatile["ratio"])
        self.assertNotIn("large", volatile["signals"])

    def test_ambiguous_pdf_and_shared_counters(self):
        self.data.announcements["80700"] = self.data.announcements["00700"]
        rows = market_rows(self.data)
        self.assertEqual(len(rows["announcements"]), 2)
        self.assertEqual(rows["details"][1][-1], PDF)
        self.assertIsNone(rows["details"][0][-1])
        self.data.trades["00700"][0].form_date = date(2026, 1, 5)
        self.assertIsNone(market_rows(self.data)["details"][1][-1])

    def test_api_failure_does_not_replace_a_previous_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "digest.html"
            out.write_text("previous", encoding="utf-8")
            with patch("fetch_lixinger.lixinger_post", side_effect=RuntimeError("API error")):
                with self.assertRaises(RuntimeError):
                    write_report(["00700"], START, END, out, use_cache=False)
            self.assertEqual(out.read_text(encoding="utf-8"), "previous")
