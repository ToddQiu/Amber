from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from quant_news_monitor.models import Analysis, Alert, NewsItem, iso_utc, utc_now
from quant_news_monitor.storage import NewsStore


class NewsJudgmentStorageTests(TestCase):
    def setUp(self):
        self.folder = TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.path = Path(self.folder.name) / "news.db"
        self.store = NewsStore(self.path)
        self.now = utc_now()
        self.item = NewsItem("CN", "000543.SZ", "1元购？皖能电力买的啥", "", "新浪财经", "https://example.test/news", self.now)
        self.store.add_items([self.item])
        self.analysis = Analysis("merger", -.7, .8, .8, .9, .3, "1-5d", "未经证实的治理风险", (), "old-model")

    def alert(self):
        return Alert(self.item.fingerprint, self.now, self.item.market, self.item.symbol,
                     self.item.title, self.item.url, -.6, "bearish", "medium", "merger", "1-5d", "old", ())

    def test_legacy_migration_preserves_audit_but_removes_direction_and_alert(self):
        self.store.save_analysis(self.item, self.analysis, self.now)
        with self.store._session() as db:
            db.execute("UPDATE news_items SET direction=?,score=? WHERE fingerprint=?", (self.analysis.direction, self.analysis.score, self.item.fingerprint))
            db.execute("INSERT INTO alerts VALUES (?, ?, 'bearish', 'medium', -.6)", (self.item.fingerprint, iso_utc(self.now)))
        NewsStore._initialized.pop(self.path.resolve(), None)
        migrated = NewsStore(self.path)
        row = migrated.recent_news()[0]
        self.assertEqual(row["judgment_label"], "待核实")
        self.assertEqual(row["score"], 0)
        self.assertEqual(row["direction"], 0)
        self.assertEqual(migrated.recent_alerts(), [])
        self.assertEqual(migrated.sentiment_by_symbol(hours=72)[0]["directional_count"], 0)
        original = row["analysis_metadata"]["legacy_judgment"]
        self.assertEqual(original["analysis_summary"], self.analysis.summary)
        self.assertEqual(original["score"], self.analysis.score)
        self.assertEqual(original["alert"]["polarity"], "bearish")
        self.assertEqual(migrated.pending_items(analyzer="rules-v7-evidence"), [self.item])
        NewsStore._initialized.pop(self.path.resolve(), None)
        self.assertEqual(NewsStore(self.path).recent_news()[0]["analysis_metadata"]["legacy_judgment"], original)
        supported = replace(self.analysis, direction=.7, analyzer="rules-v7-evidence",
                            metadata={"judgment_version": "evidence-v1", "evidence_status": "supported", "direction_eligible": True})
        migrated.save_analysis(self.item, supported, self.now)
        self.assertEqual(migrated.recent_news()[0]["analysis_metadata"]["legacy_judgment"], original)
        self.assertGreater(migrated.sentiment_by_symbol(hours=72)[0]["average_score"], 0)

    def test_ineligible_result_cannot_alert_or_contribute_even_with_nonzero_direction(self):
        for status in ("insufficient", "price_only", "mixed", "neutral"):
            with self.subTest(status=status):
                analysis = replace(self.analysis, metadata={"judgment_version": "evidence-v1",
                    "evidence_status": status, "direction_eligible": False})
                self.store.save_analysis(self.item, analysis, self.now)
                self.assertFalse(self.store.create_alert(self.alert()))
                expected = {"mixed": "多空交织", "neutral": "中性"}.get(status, "待核实")
                self.assertEqual(self.store.recent_news()[0]["judgment_label"], expected)
                sentiment = self.store.sentiment_by_symbol(hours=72)[0]
                self.assertEqual(sentiment["news_count"], 1)
                self.assertEqual(sentiment["directional_count"], 0)
                self.assertEqual(sentiment["average_score"], 0)

    def test_supplied_records_are_gated_without_hiding_articles(self):
        record = {"market": "CN", "symbol": "000543.SZ", "title": self.item.title,
                  "published_at": iso_utc(self.now), "score": -.9, "importance": 1, "confidence": 1,
                  "analysis_metadata": {"direction_eligible": False}}
        result = self.store.sentiment_by_symbol(hours=72, records=[record])[0]
        self.assertEqual(result["news_count"], 1)
        self.assertEqual(result["bearish_count"], 0)
        self.assertEqual(result["average_score"], 0)

    def test_directional_reprints_cannot_mask_or_duplicate_evidence(self):
        from quant_news_monitor.webapp import _deduplicate_records
        supported = {"judgment_version": "evidence-v1", "evidence_status": "supported", "direction_eligible": True}
        record = {"market": "CN", "symbol": self.item.symbol, "title": "公司中标 - 时报",
                  "published_at": iso_utc(self.now), "score": .6, "importance": 1, "confidence": 1,
                  "event_key": "winner", "url": "https://news.google.com/rss/item",
                  "analysis_metadata": supported, "direction_eligible": True}
        pending = {**record, "url": "https://example.test/reprint", "score": 0, "analysis_metadata": {}, "direction_eligible": False}
        copy = {**record, "title": "公司中标 - 新闻", "news_summary": "另一份转载摘要", "event_key": "wire"}
        downside = {**record, "title": "公司下调全年指引", "event_key": "guidance", "score": -.6}
        rows = [pending, record, copy, downside]
        unique = _deduplicate_records(rows, limit=10)
        self.assertEqual(unique[0], record)
        for source in (rows, unique):
            result = self.store.sentiment_by_symbol(hours=72, records=source)[0]
            self.assertEqual((result["news_count"], result["bullish_count"], result["bearish_count"]), (3, 1, 1))
            self.assertEqual(result["average_score"], 0)

    def test_old_writer_cannot_reintroduce_unvalidated_direction(self):
        with self.store._session() as db:
            db.execute("""UPDATE news_items SET analyzed_at=?, direction=-.9, score=-.9,
                analysis_summary='标题推测的治理风险', risk_flags='["治理异常"]' WHERE fingerprint=?""",
                (iso_utc(self.now), self.item.fingerprint))
            db.execute("INSERT INTO alerts VALUES (?, ?, 'bearish', 'high', -.9)", (self.item.fingerprint, iso_utc(self.now)))
        row = self.store.recent_news()[0]
        self.assertEqual(row["judgment_label"], "待核实")
        self.assertEqual(row["risk_flags"], [])
        self.assertEqual(row["score"], 0)
        self.assertEqual(self.store.recent_alerts(), [])
        self.assertFalse(self.store.create_alert(self.alert()))
        self.assertEqual(self.store.sentiment_by_symbol(hours=72)[0]["average_score"], 0)

    def test_current_evidence_judgment_survives_restart(self):
        analysis = replace(self.analysis, direction=.6, metadata={"judgment_version": "evidence-v1",
            "evidence_status": "supported", "direction_eligible": True})
        self.store.save_analysis(self.item, analysis, self.now)
        NewsStore._initialized.pop(self.path.resolve(), None)
        row = NewsStore(self.path).recent_news()[0]
        self.assertEqual(row["score"], round(analysis.score, 4))
        self.assertEqual(row["judgment_label"], "利多")
        self.assertNotIn("legacy_judgment", row["analysis_metadata"])
