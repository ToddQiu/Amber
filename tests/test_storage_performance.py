import sqlite3
import unittest
from contextlib import closing, contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from quant_news_monitor.models import iso_utc
from quant_news_monitor.storage import SCHEMA, NewsStore


class StoragePerformanceTests(unittest.TestCase):
    def setUp(self):
        self.temporary = TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.store = NewsStore(Path(self.temporary.name) / "news.db")
        self.now = datetime(2026, 11, 8, 12, tzinfo=timezone.utc)

    def insert(self, db, fingerprint, *, title="真实新闻", source="publisher", market="US",
               symbol="TEST", analyzed=True, superseded_by=None, age=0):
        published = iso_utc(self.now - timedelta(minutes=age))
        db.execute("""INSERT INTO news_items (
            fingerprint, market, symbol, title, news_summary, source, url,
            published_at, discovered_at, analyzed_at, superseded_by, article_url, analysis_metadata
        ) VALUES (?, ?, ?, ?, '', ?, ?, ?, ?, ?, ?, '',
            '{"judgment_version":"evidence-v1","evidence_status":"supported","direction_eligible":true}')""",
                   (fingerprint, market, symbol, title, source, "https://example.test/" + fingerprint,
                    published, published, published if analyzed else None, superseded_by))
        db.execute("INSERT INTO alerts VALUES (?, ?, 'bullish', 'medium', .4)",
                   (fingerprint, published))

    def test_current_analyzed_filters_apply_before_limit_and_ties_are_stable(self):
        with self.store._session() as db:
            # Insert reverse fingerprint order so insertion order cannot satisfy the contract.
            for fingerprint, options in (
                ("zz-demo", {"source": "demo"}),
                ("zy-demo-title", {"title": "[演示数据] 新闻"}),
                ("zx-pending", {"analyzed": False}),
                ("zw-superseded", {"superseded_by": "b-current"}),
                ("d-other-market", {"market": "HK"}),
                ("c-other-symbol", {"symbol": "OTHER"}),
                ("b-current", {}),
                ("a-current", {}),
                ("e-english", {"title": "Real headline"}),
                ("f-older", {"age": 1}),
            ):
                self.insert(db, fingerprint, **options)
        expected = ["a-current", "b-current", "c-other-symbol", "d-other-market", "e-english", "f-older"]
        self.assertEqual([row["fingerprint"] for row in self.store.recent_news()], expected)
        self.assertEqual([row["fingerprint"] for row in self.store.recent_alerts()], expected)
        self.assertEqual([row["fingerprint"] for row in self.store.recent_news(2)], expected[:2])
        self.assertEqual([row["fingerprint"] for row in self.store.recent_alerts(2)], expected[:2])
        self.assertEqual([row["fingerprint"] for row in self.store.recent_news(3, language="zh", market="US", symbol="TEST")],
                         ["a-current", "b-current", "f-older"])
        self.assertEqual(len(self.store.recent_news(0)), 1)
        self.assertEqual(len(self.store.recent_alerts(0)), 1)

    def test_recent_queries_avoid_temporary_sort_at_scale(self):
        with self.store._session() as db:
            for number in range(12050):
                self.insert(db, f"row-{number:05d}", age=number // 3)
        session = self.store._session
        statements = []

        @contextmanager
        def trace_session():
            with session() as db:
                db.set_trace_callback(statements.append)
                yield db

        with patch.object(self.store, "_session", trace_session):
            self.assertEqual(len(self.store.recent_news(20000)), 10000)
            self.assertEqual(len(self.store.recent_alerts(20000)), 10000)
        queries = [sql for sql in statements if sql.lstrip().upper().startswith("SELECT")]
        self.assertEqual(len(queries), 2)
        with session() as db:
            for query in queries:
                with self.subTest(query="alerts" if "ORDER BY a." in query else "news"):
                    plan = [row[3].upper() for row in db.execute("EXPLAIN QUERY PLAN " + query)]
                    self.assertFalse(any("TEMP B-TREE" in step for step in plan), plan)
                    self.assertTrue(any("USING INDEX" in step or "USING COVERING INDEX" in step for step in plan), plan)

    def test_ordered_indexes_are_added_to_legacy_database_after_column_migration(self):
        path = Path(self.temporary.name) / "legacy.db"
        with closing(sqlite3.connect(path)) as db, db:
            db.executescript(SCHEMA)
            published = iso_utc(self.now)
            db.execute("""INSERT INTO news_items (fingerprint, market, symbol, title, news_summary,
                source, url, published_at, discovered_at, analyzed_at)
                VALUES ('legacy', 'US', 'TEST', 'Real headline', '', 'publisher',
                        'https://example.test/legacy', ?, ?, ?)""", (published, published, published))
            db.execute("INSERT INTO alerts VALUES ('legacy', ?, 'bullish', 'medium', .4)", (published,))
        migrated = NewsStore(path)
        self.assertEqual([row["fingerprint"] for row in migrated.recent_news()], ["legacy"])
        self.assertEqual(migrated.recent_alerts(), [])
        self.assertEqual(migrated.recent_news()[0]["judgment_label"], "待核实")
        with closing(sqlite3.connect(path)) as db:
            indexes = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='index'")}
        self.assertTrue({"idx_news_current_published", "idx_alerts_created"}.issubset(indexes))

    def test_supplied_sentiment_records_do_not_open_database_even_when_empty(self):
        records = [
            {"market": "US", "symbol": "TEST", "title": "Positive earnings", "event_key": "event-1",
             "published_at": iso_utc(self.now), "score": .6, "importance": .8, "confidence": .9,
             "analysis_metadata": {"judgment_version": "evidence-v1", "evidence_status": "supported", "direction_eligible": True}},
            {"market": "US", "symbol": "TEST", "title": "Same earnings", "event_key": "event-1",
             "published_at": iso_utc(self.now), "score": -.5, "importance": .8, "confidence": .9},
            {"market": "US", "symbol": "TEST", "title": "Meeting", "event_key": "event-2",
             "published_at": iso_utc(self.now), "score": 0, "importance": .2, "confidence": .3},
        ]
        with patch.object(self.store, "_session", side_effect=AssertionError("unexpected database read")), \
             patch("quant_news_monitor.storage.utc_now", return_value=self.now):
            self.assertEqual(self.store.sentiment_by_symbol(hours=72, records=[]), [])
            result = self.store.sentiment_by_symbol(hours=72, records=records)
        self.assertEqual(result, [{"market": "US", "symbol": "TEST", "news_count": 2,
                                  "directional_count": 1, "bullish_count": 1, "bearish_count": 0,
                                  "latest_at": iso_utc(self.now), "average_score": .6}])


if __name__ == "__main__":
    unittest.main()
