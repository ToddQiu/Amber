import sqlite3
import unittest
from contextlib import closing
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from quant_news_monitor.analyzers import RuleAnalyzer
from quant_news_monitor.market_scanner import EvidenceArticle, MarketMovementScanner, MovementCandidate
from quant_news_monitor.models import NewsItem, utc_now
from quant_news_monitor.movement_reason import movement_reason, company_search_name
from quant_news_monitor.news_impact import price_target_revision
from quant_news_monitor.storage import NewsStore, SCHEMA


class MovementReasonTests(unittest.TestCase):
    def setUp(self):
        self.now = utc_now()
        self.name = "Avalo Therapeutics, Inc."
        self.title = "Wedbush Adjusts Avalo Therapeutics Price Target to $22 From $34, Maintains Outperform Rating"

    def item(self, title=None, **kwargs):
        return replace(NewsItem("US", "AVTX", title or self.title, "", "test", "https://example.com/news", self.now,
            target_name=self.name, target_aliases=(company_search_name(self.name),)), **kwargs)

    def assess(self, item, change=-39.23):
        return movement_reason(item, RuleAnalyzer().analyze(item), change, self.now)

    def test_numeric_revision_is_not_an_unchanged_rating_or_price_move(self):
        analysis = RuleAnalyzer().analyze(self.item())
        self.assertLess(analysis.direction, 0)
        self.assertNotIn("outperform", analysis.summary)
        result = self.assess(self.item())
        self.assertEqual(result["relation"], "aligned")
        self.assertIn("-35.29%", result["fact_summary"])
        self.assertIn("非股价涨跌", result["fact_summary"])
        self.assertIn("不代表评级上调", result["fact_summary"])
        self.assertEqual(result["category"], "analyst")
        self.assertEqual(self.assess(self.item(), change=10)["relation"], "opposed")
        written = RuleAnalyzer().analyze(self.item("Avalo Therapeutics cuts price target to $22 from $34"))
        numeric = RuleAnalyzer().analyze(self.item("Avalo Therapeutics adjusts price target to $22 from $34"))
        self.assertEqual(written.importance, numeric.importance)

    def test_parser_handles_orders_decimals_and_avoids_unknown_units_or_ranges(self):
        for text, old, new in [("Price Target from $34 to $22", 34, 22),
                               ("Price Target to $45.50 from $34.25", 34.25, 45.5),
                               ("目标价由34下调至22", 34, 22),
                               ("Price Target from $1,200 to $1,350", 1200, 1350)]:
            with self.subTest(text=text):
                result = price_target_revision(text)
                self.assertEqual((result["old"], result["new"]), (old, new))
        for text in ["Price Target $22", "Price Target to USD22 from HKD34", "Price Target from $0 to $1", "Price Target $22, revenue from $34 to $50", "Price Target $20-$30", "no price target available"]:
            self.assertIsNone(price_target_revision(text), text)

    def test_negation_old_news_future_news_and_other_company_do_not_become_causes(self):
        for title in ["Avalo Therapeutics denies raised guidance", "Avalo Therapeutics did not raise guidance",
                      "If Avalo Therapeutics raises guidance shares may rise", "Avalo Therapeutics raised guidance last year",
                      "Apple raises guidance", "Avalo Therapeutics stock plunges 39% after the bell",
                      "Avalo Therapeutics rallies ahead of earnings", "Avalo Therapeutics maintains Outperform Rating"]:
            with self.subTest(title=title):
                self.assertEqual(self.assess(self.item(title))["status"], "unconfirmed")
        for age in [timedelta(hours=-1), timedelta(hours=73)]:
            self.assertEqual(self.assess(self.item(published_at=self.now-age))["status"], "unconfirmed")
        self.assertEqual(self.assess(self.item(url="javascript:alert(1)"))["status"], "unconfirmed")

    def test_positive_and_mixed_evidence_preserve_their_limitations(self):
        result = self.assess(self.item("Avalo Therapeutics raises guidance"), change=8)
        self.assertEqual(result["status"], "linked")
        self.assertEqual(result["relation"], "aligned")
        self.assertIn("尚未验证因果", result["relation_text"])
        mixed = self.assess(self.item("Avalo Therapeutics raises guidance but cuts outlook"))
        self.assertEqual(mixed["relation"], "mixed")
        two = self.assess(self.item(summary="Avalo Therapeutics price target to $30 from $20"))
        self.assertEqual(two["status"], "unconfirmed")

    def candidate(self):
        return MovementCandidate("US", "AVTX", self.name, "NASDAQ", "Health", "USD", 10, -39.23, 1e6, 4, 1e9, "price", 95)

    def test_scanner_persists_structured_evidence_and_never_guesses_when_absent(self):
        scanner = MarketMovementScanner(RuleAnalyzer(), now=lambda:self.now)
        evidence = EvidenceArticle(self.title, "", "test", "https://example.com/news", self.now, "analyst", 1, 12)
        with patch("quant_news_monitor.market_scanner._fetch_bing_articles", return_value=[evidence]):
            movement = scanner._explain_candidate(self.candidate(), "test", self.now)
        self.assertEqual(movement.reason_details["relation"], "aligned")
        self.assertNotIn("最可能", movement.reason_summary)
        empty = scanner._without_evidence(self.candidate(), "test", self.now)
        self.assertEqual((empty.reason_summary, empty.confidence), ("原因未核实", 0))
        with TemporaryDirectory() as folder:
            path = Path(folder)/"test.db"
            # Exercise a real old schema upgrade without touching production.
            with closing(sqlite3.connect(path)) as db, db:
                db.executescript(SCHEMA.replace("    reason_details TEXT,\n", ""))
            store=NewsStore(path)
            store.save_market_movements([movement])
            row=store.latest_market_movements()[0]
            self.assertEqual(row["reason_details"], movement.reason_details)
            with closing(sqlite3.connect(path)) as db, db:
                db.execute("UPDATE market_movements SET reason_details=NULL, reason_summary='最可能由资金面驱动'")
            legacy=store.latest_market_movements()[0]
            self.assertIn("-35.29%", legacy["reason_summary"])
            self.assertNotIn("最可能", legacy["reason_summary"])
            with closing(sqlite3.connect(path)) as db, db:
                self.assertEqual(db.execute("SELECT reason_summary FROM market_movements").fetchone()[0], "最可能由资金面驱动")


if __name__ == "__main__":
    unittest.main()
