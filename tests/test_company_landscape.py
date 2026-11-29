import json
import sqlite3
import threading
import unittest
from collections import Counter
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from urllib.parse import urlsplit
from urllib.request import urlopen

from quant_news_monitor.company_landscape import load_company_landscape
from quant_news_monitor.research_ledger import ResearchLedger
from quant_news_monitor.news_translation import NewsTranslator
from quant_news_monitor.webapp import DashboardServer


class CompanyLandscapeTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.ledger = ResearchLedger(Path(self.temp.name) / "research.db")
        self.catalog = load_company_landscape(self.ledger)

    def tearDown(self):
        self.temp.cleanup()

    def test_exact_entities_order_tickers_and_complete_research(self):
        companies = self.catalog["companies"]
        self.assertEqual([row["order"] for row in companies], list(range(1, 26)))
        self.assertEqual(len({row["id"] for row in companies}), 25)
        self.assertEqual(Counter(row["entity"] for row in companies),
                         {"listed": 9, "private": 10, "investor": 3, "ecosystem": 3})
        self.assertEqual({row["ticker"] for row in companies if row["ticker"]},
                         {"BOX", "CRWD", "DELL", "IBM", "META", "MSFT", "NVDA", "PLTR", "NOW"})
        date.fromisoformat(self.catalog["reviewed_at"])
        for row in companies:
            with self.subTest(company=row["id"]):
                self.assertEqual(bool(row["ticker"]), row["entity"] == "listed")
                self.assertTrue(set(row["layers"]) <= set(self.catalog["layers"]))
                for field in ("business", "monetization", "fundamentals", "moat", "valuation", "macro", "strategic_fit", "metrics", "risks"):
                    self.assertTrue(row[field])
                for stance in ("bullish", "neutral", "bearish"):
                    self.assertEqual(set(row["scenarios"][stance]), {"thesis", "conditions", "invalidation"})
                    self.assertTrue(all(row["scenarios"][stance].values()))
                self.assertTrue(row["sources"])
                for source in row["sources"]:
                    self.assertEqual(urlsplit(source["url"]).scheme, "https")
                    if source["published_at"]:
                        self.assertLessEqual(source["published_at"], self.catalog["reviewed_at"])
                        date.fromisoformat(source["published_at"])
                self.assertNotIn("up_probability", row)
                self.assertNotIn("price", row)

    def test_restart_is_idempotent_and_does_not_create_stock_research(self):
        personal = self.ledger.save_card({"name": "My own research", "target": "US:TEST", "kind": "stock", "stance": "neutral"})
        again = load_company_landscape(ResearchLedger(self.ledger.path))
        self.assertEqual([row["input_version_id"] for row in self.catalog["companies"]],
                         [row["input_version_id"] for row in again["companies"]])
        self.assertEqual(self.ledger.inputs("company_profile")["total"], 25)
        self.assertEqual(self.ledger.cards()["items"][0]["id"], personal["id"])
        self.assertEqual(self.ledger.cards()["total"], 1)

    def test_curated_sources_and_inferences_are_frozen_not_synthetic_publication(self):
        profile = self.catalog["companies"][17]
        record = self.ledger.input_detail(profile["input_version_id"])
        self.assertIsNone(record["published_at"])
        self.assertEqual(record["payload"]["reviewed_at"], "2026-10-03")
        self.assertIn("sources", record["payload"])
        self.assertNotIn("input_version_id", record["payload"])
        changed = {**record["payload"], "risks": "New independently verified evidence"}
        self.ledger.observe("company_profile", profile["id"], changed)
        self.assertEqual(self.ledger.input_detail(record["id"])["payload"], record["payload"])
        self.assertEqual(len(self.ledger.input_detail(record["id"])["versions"]), 2)
        with self.assertRaises(sqlite3.IntegrityError):
            with self.ledger.session() as db:
                db.execute("DELETE FROM input_versions WHERE id=?", (record["id"],))

    def test_http_catalog_history_and_export_reuse_existing_ledger(self):
        server = DashboardServer(("127.0.0.1", 0), SimpleNamespace(
            research_ledger=self.ledger, company_landscape=self.catalog, company_research=lambda: self.catalog,
            translator=NewsTranslator(Path(self.temp.name), enabled=False)))
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        url = f"http://127.0.0.1:{server.server_port}"
        try:
            with urlopen(url + "/api/research/companies") as response:
                data = json.load(response)
            self.assertEqual(len(data["companies"]), 25)
            with urlopen(url + "/api/research/inputs?kind=company_profile") as response:
                self.assertEqual(json.load(response)["total"], 25)
            with urlopen(url + "/api/research/export?type=inputs&kind=company_profile") as response:
                exported = json.load(response)
            self.assertEqual(exported["exported_count"], 25)
            self.assertFalse(exported["truncated"])
            self.assertTrue(all(row["payload"]["sources"] for row in exported["inputs"]))
        finally:
            server.shutdown()
            server.server_close()
            thread.join()

    def test_profile_history_and_counts_use_input_index(self):
        with self.ledger.session() as db:
            for query in ("SELECT COUNT(*) FROM analysis_records WHERE input_id=?",
                          "SELECT * FROM analysis_records WHERE input_id=? ORDER BY completed_at"):
                plan = " ".join(row["detail"] for row in db.execute("EXPLAIN QUERY PLAN " + query, (1,)))
                self.assertIn("SEARCH", plan)
                self.assertIn("analysis_input_time", plan)


if __name__ == "__main__":
    unittest.main()
