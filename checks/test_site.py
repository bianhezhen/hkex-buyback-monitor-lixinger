"""Check the actual Pages output before publishing, without contacting Lixinger."""
import json
import re
import unittest

import httpx
from starlette.testclient import TestClient

from app import REPORTS, SITE, app


class SiteChecks(unittest.TestCase):
    def test_public_files_and_navigation(self):
        self.assertEqual({p.name for p in SITE.iterdir()}, REPORTS)
        with TestClient(app) as client:
            self.assertTrue(client.get("/api/health").json()["reports"])
            for prefix in ("/", "/hkex-buyback-monitor-lixinger/"):
                home = client.get(prefix)
                self.assertEqual(home.status_code, 200)
                links = re.findall(r'href="([^"]+\.html)"', home.text)
                self.assertEqual(set(links), REPORTS - {"index.html"})
                for link in links:
                    response = client.head(prefix + link)
                    self.assertEqual(response.status_code, 200)
                    self.assertGreater(int(response.headers["content-length"]), 0)
                for private in ("tickers.txt", ".git/config", "data/cache/companies.json", "app.py"):
                    self.assertEqual(client.get(prefix + private).status_code, 404)

    def test_reports_cover_the_same_period(self):
        def embedded(page, key):
            text = (SITE / page).read_text(encoding="utf-8")
            tag = re.search(f'<script [^>]*id="{key}"[^>]*>', text)
            self.assertIsNotNone(tag)
            return json.loads(text[tag.end():].split("</script>", 1)[0])

        insights = embedded("insights.html", "data")
        self.assertTrue(insights["companies"])
        for page in ("announcements.html", "details.html"):
            first, last = embedded(page, "config")["ranges"]["5y"]
            self.assertEqual(last, insights["date"])
            rows = embedded(page, "records")
            self.assertTrue(rows)
            self.assertTrue(all(first <= row[0] <= last for row in rows))
            self.assertTrue(all(not row[-1] or httpx.URL(row[-1]).scheme == "https" for row in rows))
