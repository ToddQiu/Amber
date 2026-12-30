import sqlite3
import unittest
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from quant_news_monitor.analyzers import RuleAnalyzer
from quant_news_monitor.asset_monitor import _aggregate_news, _collect_and_analyze_news
from quant_news_monitor.market_scanner import EvidenceArticle, MARKET_RULES, MarketMovementScanner, _candidate_from_row
from quant_news_monitor.models import Alert, NewsItem, WatchItem, iso_utc, news_event_key
from quant_news_monitor.research_ledger import ResearchLedger, RecordingAnalyzer
from quant_news_monitor.storage import NewsStore, SCHEMA
from quant_news_monitor.webapp import _deduplicate_records


class EvidenceTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime.now(timezone.utc)
        self.alpha = WatchItem("US", "ALFA", "Alpha Corp", "", ("阿尔法",))
        self.beta = WatchItem("US", "BETA", "Beta Ltd", "", ("贝塔",))
        self.analyzer = RuleAnalyzer((self.alpha, self.beta))

    def item(self, title, watch=None, **changes):
        watch = watch or self.alpha
        return replace(NewsItem(watch.market, watch.symbol, title, "", "test", "https://example.com/a",
                                self.now, target_name=watch.name, target_aliases=watch.aliases), **changes)

    def test_positive_negative_mixed_and_missing_company(self):
        for title, sign in (("Alpha Corp raises guidance", 1), ("Alpha Corp cuts guidance", -1)):
            with self.subTest(title=title):
                score = self.analyzer.analyze(self.item(title)).score * sign
                self.assertGreater(score, 0)
                self.assertLess(score, .35)
        mixed = self.analyzer.analyze(self.item("Alpha Corp reports strong demand but weak demand"))
        self.assertEqual(mixed.metadata["evidence_status"], "mixed")
        self.assertEqual(mixed.score, 0)
        missing = self.analyzer.analyze(self.item("Beta Ltd raises guidance"))
        self.assertEqual((missing.score, missing.confidence, missing.relevance), (0, 0, 0))
        self.assertFalse(missing.metadata["direction_eligible"])

    def test_denial_negation_condition_and_history_do_not_become_facts(self):
        for title in ("阿尔法公司否认上调业绩指引并否认超预期", "Alpha Corp denies raised guidance",
                      "Alpha Corp did not raise guidance", "Alpha Corp has not announced a buyback",
                      "If Alpha Corp raises guidance, shares could rise", "阿尔法可能上调业绩指引",
                      "Alpha Corp raised guidance last year", "阿尔法去年曾上调业绩指引",
                      "阿尔法2024年曾上调业绩指引"):
            with self.subTest(title=title):
                result = self.analyzer.analyze(self.item(title))
                self.assertEqual(result.score, 0)
                self.assertFalse(result.metadata["direction_eligible"])
        self.assertGreater(self.analyzer.analyze(self.item("Alpha Corp not only raises guidance but reports strong demand")).score, .35)
        cut = self.analyzer.analyze(self.item("Alpha Corp did not raise guidance but cuts outlook")).score
        self.assertLess(cut, 0)
        self.assertGreater(cut, -.35)
        corrected = self.analyzer.analyze(self.item("Alpha Corp raises guidance", summary="Alpha Corp denies raised guidance"))
        self.assertEqual(corrected.score, 0)
        self.assertEqual(corrected.metadata["clauses"][0]["status"], "contradicted_by_summary")

    def test_multi_company_scores_follow_their_own_assertions(self):
        for title in ("Alpha Corp raises guidance; Beta Ltd cuts guidance",
                      "Alpha Corp raises guidance and Beta Ltd cuts guidance",
                      "阿尔法上调业绩指引，贝塔下调业绩指引"):
            with self.subTest(title=title):
                alpha = self.analyzer.analyze(self.item(title))
                beta = self.analyzer.analyze(self.item(title, self.beta))
                self.assertGreater(alpha.score, 0)
                self.assertLess(alpha.score, .35)
                self.assertLess(beta.score, 0)
                self.assertGreater(beta.score, -.35)
                self.assertNotIn("cuts guidance", alpha.metadata["evidence_text"])
                self.assertNotIn("raises guidance", beta.metadata["evidence_text"])
        apple = NewsItem("US", "AAPL", "Apple raises guidance; Microsoft cuts guidance", "", "test", "", self.now)
        self.assertGreater(RuleAnalyzer().analyze(apple).score, 0)
        self.assertLess(RuleAnalyzer().analyze(apple).score, .35)
        self.assertLess(RuleAnalyzer().analyze(replace(apple, symbol="MSFT")).score, 0)
        self.assertGreater(RuleAnalyzer().analyze(replace(apple, symbol="MSFT")).score, -.35)

    def test_quotes_are_distinguished_from_confirmed_and_analyst_statements(self):
        self.assertEqual(self.analyzer.analyze(self.item('"Alpha Corp raises guidance"')).score, 0)
        company = self.analyzer.analyze(self.item('Alpha Corp said "raises guidance"'))
        opinion = self.analyzer.analyze(self.item('Analyst says "Alpha Corp raises guidance"'))
        self.assertGreater(company.score, 0)
        self.assertLess(company.score, .35)
        self.assertLess(opinion.score, company.score)
        self.assertEqual(opinion.metadata["clauses"][0]["status"], "opinion")

    def test_horizon_and_baseline_are_explicit(self):
        result = self.analyzer.analyze(self.item("Alpha Corp raises guidance for next year"))
        self.assertEqual(result.horizon, "3m+")
        self.assertEqual(result.surprise, 0)
        self.assertFalse(result.metadata["expected_baseline_available"])
        result = self.analyzer.analyze(self.item("Alpha Corp revenue beats estimates: 12 vs 10 billion"))
        self.assertTrue(result.metadata["expected_baseline_available"])

    def test_url_identity_preserves_article_ids(self):
        one = self.item("Alpha Corp raises guidance", url="https://example.com/news?id=1")
        self.assertNotEqual(one.fingerprint, replace(one, url="https://example.com/news?id=2").fingerprint)
        self.assertEqual(one.fingerprint, replace(one, url=one.url + "&utm_source=rss#top").fingerprint)

    def test_reprints_count_once_but_numeric_updates_and_dates_are_preserved(self):
        one = self.item("Alpha Corp revenue growth reaches 12% - Publisher One")
        two = replace(one, title="Alpha Corp revenue growth reaches 12% - Publisher Two", url="https://other.example/b")
        key = lambda item: news_event_key(item.market, item.symbol, item.title, item.summary, iso_utc(item.published_at))
        self.assertEqual(key(one), key(two))
        self.assertNotEqual(key(one), key(replace(two, title=two.title.replace("12%", "20%"))))
        self.assertNotEqual(key(one), key(replace(two, published_at=two.published_at + timedelta(days=1))))
        with TemporaryDirectory() as folder:
            store = NewsStore(Path(folder) / "monitor.db")
            store.add_items([one, two])
            for item in (one, two):
                analysis = self.analyzer.analyze(item)
                store.save_analysis(item, analysis, self.now)
                store.create_alert(Alert(item.fingerprint, self.now, item.market, item.symbol, item.title, item.url,
                                         analysis.score, "bullish", "medium", analysis.event_type, analysis.horizon, analysis.summary, ()))
            records = store.recent_news()
            self.assertEqual(len(records), 2)
            self.assertEqual(len(_deduplicate_records(records, limit=10)), 1)
            self.assertEqual(store.sentiment_by_symbol(hours=72)[0]["news_count"], 1)
            self.assertEqual(len(store.recent_alerts()), 1)

    def test_asset_fallback_cannot_restore_a_denied_or_historical_signal(self):
        for title in ("Gold rally denied; gold did not rise", "Gold rises last year"):
            with self.subTest(title=title), patch("quant_news_monitor.asset_signals._fetch_asset_news",
                return_value=[{"title": title, "summary": "", "url": "https://example.com/gold", "source": "test", "published_at": self.now}]):
                news, errors = _collect_and_analyze_news(RuleAnalyzer(), 1)
                gold = next(item for item in news if item["asset"] == "GOLD")
                self.assertEqual(errors, [])
                self.assertEqual(gold["impact_score"], 0)
                self.assertFalse(gold["probability_eligible"])
                self.assertEqual(_aggregate_news("GOLD", news), (0, 0))

    def test_asset_reprints_do_not_increase_coverage_or_weight(self):
        one = {"asset": "GOLD", "title": "Gold rises 2% - Publisher One", "published_at": iso_utc(self.now), "impact_score": .8}
        two = {**one, "title": "Gold rises 2% - Publisher Two", "source_count": 100}
        self.assertEqual(_aggregate_news("GOLD", [one, two]), (.8, 1))

    def test_scanner_cannot_restore_denied_headline_direction(self):
        rule = next(rule for rule in MARKET_RULES if rule.market == "US")
        candidate = _candidate_from_row(rule, "NASDAQ:ALFA", ["ALFA", "Alpha Corp", 100, 10, 1000, 4, 1e9, "Technology", "NASDAQ", "USD"])
        evidence = EvidenceArticle("Alpha Corp denies raised guidance", "", "test", "https://example.com/news", self.now, "guidance", 1, 10)
        with patch("quant_news_monitor.market_scanner._fetch_bing_articles", return_value=[evidence]):
            movement = MarketMovementScanner(self.analyzer)._explain_candidate(candidate, "test", self.now)
        self.assertNotIn("最可能由", movement.reason_summary)
        self.assertLessEqual(movement.confidence, .35)

    def test_additive_migration_and_ledger_keep_evidence(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "monitor.db"
            db = sqlite3.connect(path)
            try:
                db.executescript(SCHEMA)
            finally:
                db.close()
            store = NewsStore(path)
            item = self.item("Alpha Corp denies raised guidance")
            store.add_items([item])
            ledger = ResearchLedger(Path(folder) / "research.db")
            analysis = RecordingAnalyzer(self.analyzer, ledger).analyze(item)
            store.save_analysis(item, analysis, self.now)
            self.assertEqual(store.recent_news()[0]["evidence_status"], "insufficient")
            inputs = ledger.inputs("news")
            detail = ledger.input_detail(inputs["items"][0]["id"])
            self.assertEqual(detail["analyses"][0]["output"]["metadata"]["clauses"][0]["status"], "denied_or_unconfirmed")
            self.assertEqual(NewsStore(path).recent_news()[0]["analysis_metadata"]["score_kind"], "uncalibrated_research_signal")


if __name__ == "__main__":
    unittest.main()
