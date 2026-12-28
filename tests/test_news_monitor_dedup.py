from __future__ import annotations

import sys
import tempfile
import unittest
from datetime import datetime, timezone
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
