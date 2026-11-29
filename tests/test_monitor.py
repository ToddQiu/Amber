from __future__ import annotations

import sys
import tempfile
import unittest
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from quant_news_monitor.analyzers import RuleAnalyzer  # noqa: E402
from quant_news_monitor.config import (  # noqa: E402
    AnalysisConfig,
    AppConfig,
    SourceConfig,
    StorageConfig,
)
from quant_news_monitor.models import Alert, Analysis, NewsItem, WatchItem  # noqa: E402
from quant_news_monitor.monitor import NewsMonitor  # noqa: E402
from quant_news_monitor.storage import NewsStore  # noqa: E402


class StaticSource:
    name = "static"
    is_network = False

    def __init__(self, items: list[NewsItem]):
        self.items = items

    def collect(self, watchlist, max_items):
        del watchlist, max_items
        return self.items


class MonitorTests(unittest.TestCase):
    def test_remote_rechecks_are_bounded_and_receive_watchlist(self):
        from quant_news_monitor.config import load_config
        from test_webapp import make_config

        class RemoteAnalyzer:
            name = "openai"
            analysis_id = "openai:test:evidence-v1"
            watchlist = ()

            def analyze(self, item):
                return replace(RuleAnalyzer(self.watchlist).analyze(item), analyzer=self.analysis_id)

        with tempfile.TemporaryDirectory() as folder:
            config = load_config(make_config(Path(folder)))
            watch = config.watchlist[0]
            items = [NewsItem(watch.market, watch.symbol, f"{watch.name} raises guidance {i}", "", "test",
                              f"https://example.com/batch/{i}", datetime.now(timezone.utc)) for i in range(23)]
            analyzer = RemoteAnalyzer()
            monitor = NewsMonitor(config, [StaticSource(items)], analyzer, NewsStore(config.storage.database))
            self.assertEqual(analyzer.watchlist, config.watchlist)
            self.assertEqual(monitor.run_once().analyzed, 20)
            self.assertEqual(monitor.run_once().analyzed, 3)

    def test_one_failed_source_does_not_stop_other_sources_and_recovery_clears_error(self):
        from quant_news_monitor.config import load_config
        from test_webapp import make_config

        class FailingSource(StaticSource):
            name = "bing-news-rss"
            is_network = True

            def collect(self, watchlist, max_items):
                raise OSError("temporary connection failure")

        with tempfile.TemporaryDirectory() as folder:
            config = load_config(make_config(Path(folder)))
            watch = config.watchlist[0]
            item = NewsItem(watch.market, watch.symbol, f"{watch.name} reports earnings", "", "test", "https://example.com/healthy", datetime.now(timezone.utc))
            failed = FailingSource([])
            monitor = NewsMonitor(config, [failed, StaticSource([item])], RuleAnalyzer(), NewsStore(config.storage.database))
            first = monitor.run_once()
            self.assertEqual(first.fetched, 1)
            self.assertEqual(first.inserted, 1)
            self.assertEqual(first.analyzed, 1)
            self.assertEqual(len(first.errors), 1)
            self.assertIn("bing-news-rss", first.errors[0])
            failed.collect = lambda watchlist, max_items: []
            second = monitor.run_once()
            self.assertEqual(second.errors, ())
            self.assertEqual(second.inserted, 0)

    def test_reanalysis_updates_then_removes_obsolete_alert(self):
        with tempfile.TemporaryDirectory() as folder:
            store = NewsStore(Path(folder)/"monitor.db")
            now = datetime.now(timezone.utc)
            item = NewsItem("US", "TEST", "Test Co earnings beat", "", "test", "https://example.com/reanalysis", now)
            analysis = Analysis("earnings", 1, 1, 1, 1, 1, "1-5d", "confirmed earnings beat", (), "test-evidence",
                                {"judgment_version": "evidence-v1", "evidence_status": "supported", "direction_eligible": True})
            store.add_items([item])
            store.save_analysis(item, analysis, now)
            store.create_alert(Alert(item.fingerprint, now, item.market, item.symbol, item.title, item.url, .8, "bullish", "high", "earnings", "days", "old", ()))
            store.save_analysis(item, replace(analysis, direction=-1, importance=1, surprise=1, relevance=1, confidence=1), now)
            store.reconcile_alert(item.fingerprint, .35)
            self.assertEqual(store.recent_alerts()[0]["alert_polarity"], "bearish")
            store.save_analysis(item, replace(analysis, direction=0), now)
            store.reconcile_alert(item.fingerprint, .35)
            self.assertEqual(store.recent_alerts(), [])

    def test_ineligible_pending_news_cannot_starve_valid_batch(self):
        with tempfile.TemporaryDirectory() as folder:
            store = NewsStore(Path(folder)/"monitor.db")
            now = datetime.now(timezone.utc)
            valid = NewsItem("US", "TEST", "Test Co earnings", "", "test", "https://example.com/good", now-timedelta(hours=1))
            unrelated = [replace(valid, symbol="OLD", url=f"https://example.com/old-{i}", published_at=now) for i in range(510)]
            store.add_items([*unrelated, valid])
            self.assertEqual(store.pending_items(limit=1, eligible=lambda item:item.symbol=="TEST"), [valid])

    def test_duplicate_news_only_alerts_once(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            watch = WatchItem("US", "TEST", "Test Co", "Test Co", ("Test Co",))
            config = AppConfig(
                poll_interval_minutes=15,
                lookback_hours=72,
                max_items_per_asset=10,
                alert_threshold=0.35,
                analysis=AnalysisConfig("rules", "gpt-5-mini"),
                sources=SourceConfig(
                    google_news_rss=False,
                    yahoo_finance_rss=False,
                    inbox=base / "inbox.jsonl",
                    rss_feeds=(),
                ),
                storage=StorageConfig(base / "monitor.db", base / "alerts.jsonl"),
                watchlist=(watch,),
            )
            item = NewsItem(
                market="US",
                symbol="TEST",
                title="Test Co 公司上调业绩指引且营收超预期",
                summary="",
                source="test",
                url="https://example.com/1",
                published_at=datetime.now(timezone.utc),
            )
            monitor = NewsMonitor(
                config,
                [StaticSource([item])],
                RuleAnalyzer(),
                NewsStore(config.storage.database),
            )

            first = monitor.run_once()
            second = monitor.run_once()

            self.assertEqual(first.inserted, 1)
            self.assertEqual(len(first.alerts), 1)
            self.assertEqual(second.inserted, 0)
            self.assertEqual(len(second.alerts), 0)
            self.assertEqual(len(config.storage.alerts.read_text(encoding="utf-8").splitlines()), 1)

    def test_new_rule_version_reanalyzes_existing_items(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            store = NewsStore(Path(folder) / "monitor.db")
            item = NewsItem(
                market="US",
                symbol="TEST",
                title="TEST stock surges after results",
                summary="",
                source="test",
                url="https://example.com/version",
                published_at=datetime.now(timezone.utc),
            )
            store.add_items([item])
            old_analysis = replace(
                RuleAnalyzer().analyze(item),
                analyzer="rules-v1",
            )
            store.save_analysis(item, old_analysis, datetime.now(timezone.utc))

            self.assertEqual(
                len(store.pending_items(analyzer=RuleAnalyzer.analysis_id)),
                1,
            )
            store.save_analysis(
                item,
                RuleAnalyzer().analyze(item),
                datetime.now(timezone.utc),
            )
            self.assertEqual(
                store.pending_items(analyzer=RuleAnalyzer.analysis_id),
                [],
            )

    def test_neutral_headlines_do_not_dilute_directional_sentiment(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            store = NewsStore(Path(folder) / "monitor.db")
            now = datetime.now(timezone.utc)
            positive = NewsItem(
                market="US",
                symbol="TEST",
                title="Test Co raises guidance",
                target_name="Test Co",
                summary="",
                source="test",
                url="https://example.com/positive",
                published_at=now,
            )
            neutrals = [
                NewsItem(
                    market="US",
                    symbol="TEST",
                    title=f"Test company schedules meeting {index}",
                    summary="",
                    source="test",
                    url=f"https://example.com/neutral-{index}",
                    published_at=now,
                )
                for index in range(5)
            ]
            analyzer = RuleAnalyzer()
            store.add_items([positive, *neutrals])
            for item in [positive, *neutrals]:
                store.save_analysis(item, analyzer.analyze(item), now)

            sentiment = store.sentiment_by_symbol(hours=72)[0]
            self.assertEqual(sentiment["news_count"], 6)
            self.assertEqual(sentiment["directional_count"], 1)
            self.assertGreater(sentiment["average_score"], 0.20)


if __name__ == "__main__":
    unittest.main()
