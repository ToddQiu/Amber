from copy import deepcopy
from datetime import datetime, timedelta
import json
import math
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch
from zoneinfo import ZoneInfo

from quant_news_monitor.research_ledger import canonical
from quant_news_monitor.short_term_models import MODELS
from quant_news_monitor.short_term_research import MinuteResearch


def session(date, count=180):
    opening = datetime.fromisoformat(date + "T09:30:00").replace(tzinfo=ZoneInfo("America/New_York"))
    rows = []
    for minute in range(count):
        price = 100 + .02 * minute + .3 * math.sin(minute / 15)
        rows.append({"timestamp": int(opening.timestamp()) + minute * 60, "date": date,
                     "open": price, "high": price + .15, "low": price - .1,
                     "close": price + .03, "volume": 1000 + minute % 20 * 100,
                     "source": "fixture " + date, "received_at": "2026-11-06T17:30:00+00:00"})
    return rows


def chart(rows):
    return {"candles": rows, "interval": "1m", "source": "fixture", "currency": "USD"}


class OriginalArchiveReads(MinuteResearch):
    """Full archive decoding and Python filtering used before the optimization."""

    def bars(self, market, symbol, *, date=None, through=None, latest_day=False):
        rows = super().bars(market, symbol)
        if latest_day and rows:
            date = rows[-1]["date"]
        return [row for row in rows if (date is None or row["date"] == date)
                and (through is None or row["timestamp"] <= through)]

    def reference(self, market, symbol, *, refresh=False, period="1d", date=None):
        return super().reference(market, symbol, refresh=refresh, period=period)


class ShortTermPerformanceTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.previous = session("2026-11-05", 390)
        self.current = session("2026-11-06")
        self.now = datetime.fromtimestamp(self.current[-1]["timestamp"] + 60, ZoneInfo("America/New_York"))
        self.provider = Mock(return_value=chart(self.current))
        path = Path(self.temp.name) / "minute.db"
        self.engine = MinuteResearch(path, self.provider, now=lambda: self.now, context_provider=lambda *args: {})
        self.legacy = OriginalArchiveReads(path, self.provider, now=lambda: self.now, context_provider=lambda *args: {})
        self.addCleanup(self.engine.shutdown)
        self.addCleanup(self.legacy.shutdown)
        with self.engine.db() as db:
            for symbol in ("AAPL", "SPY"):
                db.executemany("INSERT INTO bars VALUES(?,?,?,?,?)",
                               [("US", symbol, row["timestamp"], row["date"], canonical(row))
                                for row in self.previous + self.current])

    def compare_issued(self, source, **kwargs):
        expected = self.legacy.issue("US", "AAPL", source, **kwargs)
        actual = self.engine.issue("US", "AAPL", source, **kwargs)
        expected_id = expected.pop("forecast_id", None)
        actual_id = actual.pop("forecast_id", None)
        self.assertEqual(actual, expected)
        if expected_id:
            self.assertIsNotNone(actual_id)
            frozen_expected = self.legacy.record(expected_id)["forecast"]
            frozen_actual = self.engine.record(actual_id)["forecast"]
            self.assertEqual(frozen_actual, frozen_expected)
        return actual

    def test_forecast_outputs_and_frozen_inputs_match_full_history_for_every_model(self):
        for model in MODELS:
            with self.subTest(model=model):
                actual = self.compare_issued(chart(self.current[-30:]), minutes=30, model_id=model)
                self.assertEqual(len(actual["input_bars"]), len(self.current))
                self.assertEqual(actual["input_bars"][0]["timestamp"], self.current[0]["timestamp"])
                self.assertEqual(actual["benchmark"]["last"], self.current[-1]["timestamp"])

    def test_older_overnight_future_and_closed_session_source_keep_identical_scope(self):
        future = session("2026-11-06", 185)[180:]
        cases = {"older_same_day": self.current[60:90], "overnight": self.previous[-30:],
                 "future_excluded": self.current[-30:] + future, "future_only": future}
        for name, rows in cases.items():
            with self.subTest(case=name):
                actual = self.compare_issued(chart(rows), hours=24)
                self.assertEqual(actual["benchmark"]["last"], self.current[-1]["timestamp"])
                if name == "older_same_day":
                    self.assertEqual(actual["input_bars"][-1]["timestamp"], self.current[89]["timestamp"])
                if name == "future_excluded":
                    self.assertEqual(actual["input_bars"][-1]["timestamp"], self.current[-1]["timestamp"])
        self.now += timedelta(days=1)
        actual = self.compare_issued(chart(self.current[-30:]), hours=24)
        self.assertTrue(actual["result"]["starts_next_session"])

    def test_strategy_inspection_matches_full_benchmark_and_latest_archived_day(self):
        # An older source arrival must not make inspection switch back a day.
        for rows in (self.current[-30:], self.previous[-30:]):
            with self.subTest(source_date=rows[-1]["date"]):
                expected = self.legacy.inspect_strategies("US", "AAPL", chart(rows))
                actual = self.engine.inspect_strategies("US", "AAPL", chart(rows))
                self.assertEqual(actual, expected)
                self.assertEqual(len(actual["result"]["history"]), len(self.current))
                self.assertEqual(actual["result"]["history"][0]["timestamp"], self.current[0]["timestamp"])

    def test_filtered_reference_preserves_global_latest_metadata_and_failure(self):
        _, expected_info = self.legacy.reference("US", "AAPL")
        rows, info = self.engine.reference("US", "AAPL", date="2026-11-05")
        self.assertEqual(info, expected_info)
        self.assertEqual(rows, self.previous)
        rows, info = self.engine.reference("US", "AAPL", date="2026-11-04")
        self.assertEqual(rows, [])
        self.assertEqual(info, expected_info)
        self.provider.side_effect = RuntimeError("offline")
        rows, info = self.engine.reference("US", "AAPL", date="2026-11-05", refresh=True)
        self.assertEqual(rows, self.previous)
        self.assertEqual(info["last"], self.current[-1]["timestamp"])
        self.assertEqual(info["error"], "offline")

    def test_request_decodes_only_target_and_reference_day_without_changing_training_reads(self):
        original_loads = json.loads
        with patch("quant_news_monitor.short_term_research.json.loads", wraps=original_loads) as loads:
            self.engine.issue("US", "AAPL", chart(self.current[-30:]), minutes=30)
        self.assertEqual(loads.call_count, 2 * len(self.current) + 1)
        self.assertEqual(len(self.engine.bars("US", "AAPL")), len(self.previous) + len(self.current))
        reference, _ = self.engine.reference("US", "AAPL")
        self.assertEqual(len(reference), len(self.previous) + len(self.current))

    def test_filters_apply_after_original_hundred_thousand_row_cap(self):
        with self.engine.db() as db:
            db.executemany("INSERT INTO bars VALUES(?,?,?,?,?)", [
                ("US", "CAP", stamp,
                 "2026-11-04" if stamp <= 10 else "2026-11-05" if stamp <= 20 else "2026-11-06",
                 canonical({"timestamp": stamp, "date": "2026-11-04" if stamp <= 10 else "2026-11-05" if stamp <= 20 else "2026-11-06"}))
                for stamp in range(1, 100011)])
        self.assertEqual(self.engine.bars("US", "CAP", date="2026-11-04"), [])
        boundary = self.engine.bars("US", "CAP", date="2026-11-05", through=15)
        self.assertEqual([row["timestamp"] for row in boundary], list(range(11, 16)))
        full = self.engine.bars("US", "CAP")
        self.assertEqual((len(full), full[0]["timestamp"], full[-1]["timestamp"]), (100000, 11, 100010))


if __name__ == "__main__":
    unittest.main()
