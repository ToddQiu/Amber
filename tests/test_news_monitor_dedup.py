from __future__ import annotations

import sys
import tempfile
import unittest
from unittest.mock import Mock, patch
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from quant_news_monitor.analyzers import ModelRequestError, RuleAnalyzer  # noqa: E402
from quant_news_monitor.asset_monitor import _collect_and_analyze_news
from quant_news_monitor.config import (  # noqa: E402
    AnalysisConfig,
    AppConfig,
    SourceConfig,
    StorageConfig,
)
from quant_news_monitor.models import NewsItem, WatchItem  # noqa: E402
from quant_news_monitor.monitor import NewsMonitor, _dedupe_key  # noqa: E402
from quant_news_monitor.storage import NewsStore  # noqa: E402


class StaticSource:
    name = "static"
    is_network = False

    def __init__(self, items):
        self.items = items

    def collect(self, watchlist, max_items):
        return self.items


class NoisySource(StaticSource):
    name = "google-news-rss"
    is_network = True

    def __init__(self):
        super().__init__([])
        self.errors = [f"SYM{i}: OSError: news.google.com 请求退避中" for i in range(69)]


def make_monitor_config(base: Path) -> AppConfig:
    watch = WatchItem("US", "NVDA", "Nvidia", "Nvidia", ("Nvidia",))
    return AppConfig(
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


class MonitorDedupTests(unittest.TestCase):
    def test_model_outage_keeps_news_and_leaves_a_remote_retry(self):
        with tempfile.TemporaryDirectory() as folder:
            config = make_monitor_config(Path(folder))
            now = datetime.now(timezone.utc)
            items = [NewsItem("US", "NVDA", f"Nvidia unveils chip {i}", "", "example",
                              f"https://example.com/{i}", now) for i in range(2)]
            remote = Mock(analysis_id="test-provider", watchlist=())
            remote.analyze.side_effect = ModelRequestError("provider error")
            store = NewsStore(config.storage.database)
            result = NewsMonitor(config, [StaticSource(items)], remote, store).run_once()
            self.assertEqual((result.analyzed, len(result.errors)), (2, 1))
            self.assertEqual(remote.analyze.call_count, 1)
            self.assertEqual(store.pending_analyses(5, analyzer=RuleAnalyzer.analysis_id), [])
            self.assertEqual(store.pending_analyses(5, analyzer=remote.analysis_id), [])
            self.assertEqual(len(store.pending_analyses(5, analyzer="another-provider")), 2)

    def test_asset_model_backoff_preserves_articles_without_claiming_model_analysis(self):
        now = datetime.now(timezone.utc)
        rows = [{"title":f"Gold news {i}", "summary":"Gold rises", "source":"Example",
                 "url":f"https://example.com/{i}", "published_at":now} for i in range(2)]
        remote = Mock(analysis_id="test-provider", watchlist=())
        remote.analyze.side_effect = ModelRequestError("provider error")
        with patch("quant_news_monitor.asset_monitor._fetch_asset_news",
                   side_effect=lambda key, *a, **kw: rows if key == "GOLD" else []):
            first, errors = _collect_and_analyze_news(remote, 1)
            second, _ = _collect_and_analyze_news(remote, 1, first)
            self.assertEqual(remote.analyze.call_count, 1)
            self.assertEqual((len(second), len(errors)), (2, 1))
            self.assertTrue(all(item["analyzer"] == RuleAnalyzer.analysis_id for item in second))
            for item in second:
                item["model_retry_at"] = "2000-01-01T00:00:00Z"
            remote.analyze.side_effect = lambda item: RuleAnalyzer().analyze(item)
            fresh, errors = _collect_and_analyze_news(remote, 1, second)
            self.assertEqual(errors, [])
            self.assertNotIn("fallback_for", fresh[0])

    def test_same_story_from_two_sources_or_google_redirects_counts_once(self):
        now = datetime.now(timezone.utc)
        first = NewsItem("US", "NVDA", "Nvidia unveils new AI chip", "", "google-news-rss",
                         "https://news.google.com/rss/articles/CBMi1", now)
        # Same headline reached via a different Google redirect URL and matched
        # for a second symbol: one story, not two rows.
        second = NewsItem("US", "SOXL", "Nvidia unveils new AI chip", "", "yahoo-finance-rss",
                          "https://news.google.com/rss/articles/CBMi2?utm_source=x", now)
        self.assertEqual(_dedupe_key(first), _dedupe_key(second))
        different = NewsItem("US", "NVDA", "Nvidia reports quarterly earnings", "", "test",
                             "https://example.com/other", now)
        self.assertNotEqual(_dedupe_key(first), _dedupe_key(different))

    def test_run_once_dedupes_and_aggregates_source_errors(self):
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            config = make_monitor_config(base)
            now = datetime.now(timezone.utc)
            item = NewsItem("US", "NVDA", "Nvidia unveils new AI chip", "", "google-news-rss",
                            "https://news.google.com/rss/articles/abc", now)
            duplicate = NewsItem("US", "SOXL", "Nvidia unveils new AI chip", "", "yahoo-finance-rss",
                                 "https://news.google.com/rss/articles/def", now)
            monitor = NewsMonitor(config, [NoisySource(), StaticSource([item, duplicate])],
                                  RuleAnalyzer(), NewsStore(config.storage.database))
            summary = monitor.run_once()
            self.assertEqual(summary.inserted, 1)
            self.assertEqual(summary.fetched, 1)
            source_errors = [e for e in summary.errors if "google-news-rss" in e]
            self.assertEqual(len(source_errors), 1)
            self.assertIn("69 项", source_errors[0])


if __name__ == "__main__":
    unittest.main()
