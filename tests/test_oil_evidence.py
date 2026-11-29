import unittest
from datetime import datetime, timezone
from unittest.mock import patch

from quant_news_monitor.analyzers import RuleAnalyzer
from quant_news_monitor.asset_monitor import ASSET_ANALYSIS_VERSION, _collect_and_analyze_news


class OilEvidenceTests(unittest.TestCase):
    def analyze(self, title, summary, *, cached=None, relevance="直接提及"):
        article = {"title": title, "summary": summary, "source": "EIA",
            "url": "https://www.eia.gov/todayinenergy/detail.php?id=1",
            "published_at": datetime(2026, 11, 30, tzinfo=timezone.utc), "relevance_reason": relevance}
        with patch("quant_news_monitor.asset_monitor._fetch_asset_news",
                   side_effect=lambda asset, timeout, **kwargs: [article] if asset == "OIL" else []):
            rows, errors = _collect_and_analyze_news(RuleAnalyzer(), 1, cached)
        self.assertEqual(errors, [])
        return rows[0]

    def test_asserted_physical_facts_keep_asset_specific_direction(self):
        for title, summary, sign in [
            ("Crude oil inventories fall", "EIA petroleum data", 1),
            ("EIA reports crude oil inventories fell by 3 million barrels", "US crude oil stocks decreased in the latest weekly EIA report.", 1),
            ("US crude oil stocks fell by 3 million barrels", "EIA released its weekly petroleum report.", 1),
            ("US crude oil stocks rose by 3 million barrels", "EIA released its weekly petroleum report.", -1),
            ("Oil prices rise but crude inventories rise", "EIA reports a weekly crude oil stock build.", -1),
            # A price rally does not turn an asserted physical stock build bullish.
            ("Oil prices rise but crude inventories rise", "EIA reports a weekly crude oil stock build.", -1),
            ("Crude oil inventories rise by 3 million barrels", "EIA reports a weekly crude oil stock build.", -1),
            ("OPEC announces oil output cuts of 1 million barrels per day", "OPEC members agreed to cut oil production this month.", 1),
            ("OPEC increases oil production by 1 million barrels per day", "OPEC announced an increase in output starting this month.", -1),
        ]:
            with self.subTest(title=title):
                row = self.analyze(title, summary)
                self.assertEqual(row["impact_score"], sign * .55)
                self.assertTrue(row["probability_eligible"])
                self.assertTrue(row["model_metadata"]["direction_eligible"])
                self.assertEqual(row["model_metadata"]["evidence_status"], "supported")
                self.assertTrue(row["model_metadata"]["facts"])

    def test_denied_conditional_historical_price_only_and_company_facts_stay_out(self):
        for title, summary in [
            ("OPEC denies oil production cuts", "OPEC said it has not agreed to reduce oil production."),
            ("OPEC may cut oil production", "Officials are considering an oil output cut."),
            ("OPEC cut oil production last year", "Previously OPEC announced cuts."),
            ("Oil prices rise", "WTI futures gained 2% today."),
            ("Oil stocks fell", "Energy shares declined today."),
            ("Oil stocks rose 3%", "Shares of oil producers advanced."),
            ("Oil stocks fell 3%", "Shares of oil producers declined."),
            ("3 Hydrogen Stocks With Earnings Growth Up To 62%", "Oil prices are back in focus as supply risks in the Middle East keep energy costs elevated."),
            ("OPEC announces oil output cuts", "Crude oil inventories rise by 3 million barrels."),
            ("Apple profits rise by 20%", "Oil prices are back in focus."),
        ]:
            with self.subTest(title=title):
                row = self.analyze(title, summary)
                self.assertEqual(row["impact_score"], 0)
                self.assertFalse(row["probability_eligible"])
                self.assertFalse(row["model_metadata"]["direction_eligible"])

    def test_indirect_macro_article_does_not_gain_permission_from_keywords(self):
        row = self.analyze("OPEC cuts oil production", "", relevance="宏观间接关联")
        self.assertEqual(row["impact_score"], 0)
        self.assertFalse(row["probability_eligible"])

    def test_old_asset_cache_is_reanalyzed(self):
        title = "3 Hydrogen Stocks With Earnings Growth Up To 62%"
        summary = "Oil prices are back in focus."
        cached = {"asset": "OIL", "url": "https://www.eia.gov/todayinenergy/detail.php?id=1",
            "title": title, "raw_summary": summary, "published_at": "2026-11-30T00:00:00+00:00",
            "analyzer": RuleAnalyzer.analysis_id, "analysis_version": 6,
            "impact_score": .2, "probability_eligible": True}
        row = self.analyze(title, summary, cached=[cached])
        self.assertEqual(row["analysis_version"], ASSET_ANALYSIS_VERSION)
        self.assertGreater(row["analysis_version"], 6)
        self.assertEqual(row["impact_score"], 0)
        self.assertFalse(row["probability_eligible"])
