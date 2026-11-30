from __future__ import annotations

import copy
import tempfile
import threading
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from quant_news_monitor.index_monitor import INDEX_DEFINITIONS, IndexMonitor
from quant_news_monitor.index_outlook import build_index_research, collect_index_inputs, _news
from quant_news_monitor.startup_cache import SnapshotStore


NOW = datetime(2026, 11, 27, 21, 0, tzinfo=timezone.utc)
DEFINITION = INDEX_DEFINITIONS[3]


def inputs():
    def chart(count, step):
        return {"symbol": DEFINITION["symbol"], "instrument_type": "INDEX", "source": "Test index source",
                "candles": [{"timestamp": (NOW-timedelta(seconds=step*(count-1-i))).timestamp(), "close": 100+i*.01}
                            for i in range(count)]}
    return {"intraday": chart(121, 60), "daily": chart(60, 86400), "news": [], "checked_at": NOW.isoformat()}


def quote(**overrides):
    return {"symbol": DEFINITION["symbol"], "instrument_type": "INDEX", "quote_time": NOW.isoformat(),
            "status": "closed", "session_state": "closed", "delay_status": "delayed", **overrides}


class IndexResearchTests(unittest.TestCase):
    def research(self, data=None, row=None, now=NOW, errors=None):
        return build_index_research(DEFINITION, row or quote(), data if data is not None else inputs(), now=now, errors=errors)

    def test_weekend_retains_dated_close_research_without_fabricating_live_probability(self):
        result = self.research(now=NOW+timedelta(days=2))
        self.assertEqual([r["horizon"] for r in result["probabilities"]], ["15m", "1h", "24h"])
        for row in result["probabilities"]:
            self.assertTrue(row["available"])
            self.assertEqual(row["basis_note"], "休市收盘研究")
            self.assertEqual(row["score_kind"], "uncalibrated_research_signal")
            self.assertAlmostEqual(row["up_probability"]+row["down_probability"], 100)
        self.assertEqual(result["quote_time"], NOW.isoformat())
        self.assertEqual(result["generated_at"], NOW.isoformat())
        self.assertIn("开盘后自动更新", result["forecast"]["text"])
        self.assertEqual(result["news_summary"]["tone"], "暂无样本")

    def test_old_or_future_quotes_and_other_instruments_never_create_scores(self):
        for row, now in [(quote(), NOW+timedelta(days=5)), (quote(), NOW-timedelta(minutes=5)),
                         (quote(symbol="SOXX", instrument_type="ETF"), NOW), (quote(status="stale"), NOW)]:
            with self.subTest(row=row, now=now):
                result = self.research(row=row, now=now)
                self.assertTrue(all(r["up_probability"] is None for r in result["probabilities"]))

    def test_wrong_chart_subject_or_missing_history_is_explicit(self):
        data = inputs()
        data["intraday"]["symbol"] = "SOXX"
        data["daily"]["instrument_type"] = "ETF"
        self.assertFalse(any(r["available"] for r in self.research(data)["probabilities"]))
        self.assertFalse(any(r["available"] for r in self.research({})["probabilities"]))

    def test_delayed_intraday_feed_does_not_claim_a_current_fifteen_minute_forecast(self):
        result = self.research(row=quote(session_state="open", status="delayed"))
        self.assertFalse(result["probabilities"][0]["available"])
        self.assertTrue(result["probabilities"][1]["available"])
        self.assertEqual(result["probabilities"][1]["basis_note"], "延迟行情研究")

    def test_postclose_publication_clock_keeps_confirmed_close_candles(self):
        data = inputs()
        row = quote(quote_time=(NOW+timedelta(hours=2)).isoformat(), price=data["intraday"]["candles"][-1]["close"])
        result = self.research(data, row, now=NOW+timedelta(days=1))
        self.assertTrue(all(r["available"] for r in result["probabilities"]))
        self.assertEqual(result["market_data_time"], NOW.isoformat())
        row["price"] *= 1.1
        self.assertFalse(self.research(data, row, now=NOW+timedelta(days=1))["probabilities"][0]["available"])

    def test_star50_incomplete_daily_history_uses_exact_index_backup(self):
        definition = INDEX_DEFINITIONS[2]
        short = {"symbol": definition["symbol"], "instrument_type": "INDEX", "candles": inputs()["daily"]["candles"][-1:]}
        full = {**short, "symbol": "000688", "candles": inputs()["daily"]["candles"]}
        with patch("quant_news_monitor.index_outlook.fetch_portfolio_chart", return_value=short), \
             patch("quant_news_monitor.index_outlook._fetch_backup_chart", return_value=full) as backup, \
             patch("quant_news_monitor.index_outlook._news", return_value=[]):
            result, errors = collect_index_inputs(definition, now=NOW)
        backup.assert_called_once_with("CN", "000688.SS", "3m", "daily", 6)
        self.assertEqual(len(result["daily"]["candles"]), 60)
        self.assertNotIn("daily", errors)

    def test_minute_gap_and_wrong_trading_day_are_not_bridged(self):
        data = inputs()
        data["intraday"]["candles"] = data["intraday"]["candles"][:-55] + data["intraday"]["candles"][-5:]
        self.assertFalse(any(r["available"] for r in self.research(data)["probabilities"][:2]))
        data = inputs()
        for chart in (data["intraday"], data["daily"]):
            for row in chart["candles"]:
                row["timestamp"] -= 86400
        self.assertFalse(any(r["available"] for r in self.research(data)["probabilities"]))

    def test_sources_fail_independently_and_keep_dated_inputs(self):
        original = inputs()
        with patch("quant_news_monitor.index_outlook.fetch_portfolio_chart", side_effect=TimeoutError("slow")), \
             patch("quant_news_monitor.index_outlook._news", return_value=[]):
            result, errors = collect_index_inputs(DEFINITION, original, now=NOW+timedelta(hours=1))
        self.assertEqual(result["intraday"], original["intraday"])
        self.assertEqual(set(errors), {"intraday", "daily"})
        self.assertNotEqual(result["checked_at"], original["checked_at"])
        self.assertEqual(self.research(result, now=NOW+timedelta(hours=1), errors=errors)["probabilities"][0]["basis_note"], "上次行情参考")

    def test_news_matches_actual_index_deduplicates_and_enforces_24h_window(self):
        event = {"title": "PHLX Semiconductor Index rallies - Publisher", "url": "https://example.com/news", "published_at": NOW.isoformat()}
        raw = [event, dict(event), {**event, "title": "Other unrelated shares rally"},
               {**event, "title": "PHLX Semiconductor Index old", "published_at": (NOW-timedelta(days=2)).isoformat()},
               {**event, "title": "PHLX Semiconductor Index future", "published_at": (NOW+timedelta(hours=1)).isoformat()},
               {**event, "title": "PHLX Semiconductor unsafe", "url": "javascript:alert(1)"}]
        with patch("quant_news_monitor.index_outlook._fetch_rss", return_value=raw):
            rows = _news(DEFINITION, NOW, 2)
        self.assertEqual(len(rows), 1)
        data = inputs(); data["news"] = rows
        self.assertEqual(self.research(data)["news_summary"]["story_count"], 1)
        self.assertEqual(self.research(data, now=NOW+timedelta(days=2))["news_summary"]["story_count"], 0)

    def test_news_source_failure_uses_bing_with_the_same_index_query(self):
        event = {"title": "PHLX Semiconductor Index rises", "url": "https://example.com/news", "published_at": NOW.isoformat()}
        with patch("quant_news_monitor.index_outlook._fetch_rss", side_effect=[OSError("unavailable"), [event]]) as fetch:
            rows = _news(DEFINITION, NOW, 2)
        self.assertEqual(len(rows), 1)
        self.assertIn("www.bing.com/news/search?", fetch.call_args.args[0])
        self.assertIn("PHLX+Semiconductor", fetch.call_args.args[0])


class IndexResearchMonitorTests(unittest.TestCase):
    def test_background_refresh_does_not_block_snapshot_and_selection_cannot_roll_back(self):
        monitor = IndexMonitor(now=lambda: NOW)
        monitor.configure(["sox"])
        entered, finish = threading.Event(), threading.Event()
        def fetch(*args, **kwargs):
            entered.set(); finish.wait(2)
            return inputs(), {}
        with patch("quant_news_monitor.index_outlook.collect_index_inputs", side_effect=fetch):
            monitor._schedule_research()
            self.assertTrue(entered.wait(1))
            before = time.monotonic()
            self.assertTrue(monitor.snapshot()["research_refresh_in_progress"])
            self.assertLess(time.monotonic()-before, .2)
            monitor.configure(["kospi"])
            finish.set(); monitor._research_thread.join(2)
        self.assertEqual(monitor.snapshot()["selected_ids"], ["kospi"])
        self.assertNotIn("sox", monitor._snapshot["research_inputs"])

    def test_input_cache_survives_restart_but_raw_candles_are_not_in_api_payload(self):
        with tempfile.TemporaryDirectory() as directory:
            store = SnapshotStore(Path(directory)/"monitor.db")
            monitor = IndexMonitor(now=lambda: NOW, snapshot_store=store)
            monitor.configure(["sox"])
            with patch("quant_news_monitor.index_outlook.collect_index_inputs", return_value=(inputs(), {})):
                monitor._refresh_research()
            monitor.shutdown()
            restored = IndexMonitor(now=lambda: NOW, snapshot_store=store)
            self.assertEqual(restored._snapshot["research_inputs"]["sox"]["checked_at"], NOW.isoformat())
            result = restored.snapshot()
            self.assertNotIn("research_inputs", result)
            self.assertNotIn("candles", str(result))
            self.assertEqual(result["quotes"][3]["research"]["symbol"], "^SOX")


if __name__ == "__main__":
    unittest.main()
