import json
import sqlite3
import unittest
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

from quant_news_monitor.attention_sampler import AttentionSampler
from quant_news_monitor.research_ledger import ResearchLedger
from quant_news_monitor.backtest_archive import validate
from test_backtest_archive import snapshot
from test_social_sentiment import config
from quant_news_monitor.social_sentiment import SocialSentimentMonitor


class AttentionSamplerTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.ledger = ResearchLedger(Path(self.temp.name)/"research.db")
        self.sampler = AttentionSampler(self.ledger)
        self.now = datetime(2026, 10, 20, 22, tzinfo=timezone.utc)
        self.policy = {"platforms": ["x"], "watches": [["US", "AAPL"]]}

    def put(self, id, text="Apple profits", platform="news", author="", target="US:AAPL"):
        data = {"text": text, "title": text, "platform": platform, "author": author,
                "published_at": (self.now-timedelta(minutes=1)).isoformat(), "url": "https://example.org/"+str(id)}
        if platform == "news":
            data.update(market=target.split(":")[0], symbol=target.split(":")[1])
        row = self.ledger.observe("news" if platform == "news" else "social", str(id), data, now=self.now)
        return row

    def tick(self, seconds=0, **kwargs):
        self.sampler.tick(self.policy, self.now+timedelta(seconds=seconds), health={"新闻": True, "X": True}, **kwargs)
        return self.sampler.snapshot("US:AAPL")

    def test_minute_throttle_dedupe_and_no_fake_platform(self):
        self.put(1)
        self.put(2)
        first = self.tick()
        self.assertEqual(next(r for r in first["rows"] if r["platform"] == "新闻")["total"], 1)
        self.assertEqual(self.tick(59)["last_sample_at"], first["last_sample_at"])
        self.assertEqual(self.sampler.seconds_until_due(self.now+timedelta(seconds=59)), 1)
        self.assertEqual(self.sampler.seconds_until_due(self.now+timedelta(seconds=60)), 0)
        after = self.tick(60)
        self.assertNotEqual(after["last_sample_at"], first["last_sample_at"])
        self.assertTrue(all(r["platform"] != "小红书" for r in after["rows"]))
        self.assertEqual(next(r for r in after["rows"] if r["platform"] == "新闻")["count"], 1)
        self.assertTrue(all(r["count"] is None for r in self.sampler.snapshot("US:NVDA")["rows"]))

    def test_author_cap_and_late_analysis_only_updates_open_day(self):
        for i in range(8):
            row = self.put(i, "different "+str(i), "x", "same author")
        self.tick()
        self.ledger.record_analysis(row["id"], "US:AAPL", {}, started_at=self.now, completed_at=self.now, engine="test", metadata={})
        result = self.tick(60)
        self.assertEqual(next(r for r in result["rows"] if r["platform"] == "X")["total"], 3)

    def test_closed_days_are_immutable_and_partial_days_not_usable(self):
        self.put(1)
        self.tick()
        closed = self.tick(3*3600)
        old = next(r for r in closed["rows"] if r["platform"] == "新闻" and r["date"] == "2026-10-20")
        self.assertTrue(old["closed"])
        self.assertFalse(old["complete"])
        self.put(2, "a different publication")
        later = self.tick(3*3600+60)
        self.assertEqual(old, next(r for r in later["rows"] if r["platform"] == "新闻" and r["date"] == "2026-10-20"))
        self.assertEqual(len(AttentionSampler(self.ledger).snapshot("US:AAPL")["rows"]), len(later["rows"]))

    def test_scope_changes_do_not_mix_samples(self):
        self.put(1)
        self.tick()
        self.policy["watches"].append(["US", "MSFT"])
        result = self.tick(60)
        self.assertEqual(len({r["cohort"] for r in result["rows"]}), 2)

    def test_complete_requires_collection_health_as_well_as_ticks(self):
        self.put(1)
        self.tick()
        with closing(sqlite3.connect(self.sampler.path)) as db, db:
            db.execute("UPDATE samples SET payload=json_set(payload,'$.checks',1400,'$.healthy_checks',0)")
        result = self.tick(3*3600)
        self.assertFalse(any(r["complete"] for r in result["rows"]))

    def test_one_minute_settings_and_lower_bound(self):
        monitor = SocialSentimentMonitor(config(Path(self.temp.name)))
        monitor.configure({"web_interval_seconds": 60})
        self.assertEqual(monitor.settings()["web_interval_seconds"], 60)
        with self.assertRaises(ValueError):
            monitor.configure({"web_interval_seconds": 59})

    def test_recent_input_lookup_uses_bounded_index_without_sorting_payloads(self):
        with self.ledger.session() as db:
            details = ' '.join(r[3] for r in db.execute("EXPLAIN QUERY PLAN SELECT * FROM input_versions WHERE kind='social' ORDER BY id DESC LIMIT 1001"))
        self.assertIn("input_kind_recent", details)
        self.assertNotIn("TEMP B-TREE", details)

    def test_algorithm_metadata_survives_archive_validation(self):
        value = snapshot()
        value["attention_model"] = {"version": "attention-v2", "origin": "historical_rule_reconstruction", "platform": "X",
            "threshold": 1.5, "purge_days": 7, "rows": [{"target": "US:AAPL", "platform": "X", "source": "QA", "coverage": "fixed", "date": "2026-01-01", "observed_at": "2026-01-02T00:00:00Z", "count": 1, "total": 20}]}
        self.assertEqual(validate(value)["attention_model"], value["attention_model"])
        value["attention_model"]["rows"][0]["target"] = "US:MSFT"
        with self.assertRaises(ValueError):
            validate(value)


if __name__ == "__main__":
    unittest.main()
