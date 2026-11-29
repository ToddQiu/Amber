import json
import sqlite3
import unittest
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.error import HTTPError
from unittest.mock import patch

from quant_news_monitor.config_store import ConfigStore
from quant_news_monitor.earnings_calendar import (
    COLUMNS, EarningsCalendar, enrich_calendar, event_date, number, parse_directory,
)


TODAY = date(2026, 10, 7)


def directory(*specs):
    rows = []
    for symbol, day, price, volume, average in specs:
        timestamp = datetime.fromisoformat(day + "T12:00:00+00:00").timestamp() if day else None
        rows.append({"s": f"NASDAQ:{symbol}", "d": [symbol, f"{symbol} Company", price, volume, average,
                    "NASDAQ", "Technology", "Software", timestamp, None]})
    return {"totalCount": len(rows), "data": rows}


def nasdaq(day, rows):
    return {"status": {"rCode": 200}, "data": {"asOf": day.strftime("%a, %b %d, %Y"), "rows": rows}}


class EarningsTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.path = self.root / "config.json"
        self.raw = {"watchlist": [{"market": "US", "symbol": "MU", "name": "美光"}],
                    "portfolio": {"positions": [{"market": "US", "symbol": "BRK-B", "quantity": 1}]}}
        self.path.write_text(json.dumps(self.raw), encoding="utf-8")
        self.calendar = EarningsCalendar(self.root / "monitor.db", ConfigStore(self.path))

    def tearDown(self):
        self.calendar.shutdown()
        self.temp.cleanup()

    def seed(self):
        items = parse_directory(directory(("AAA", "2026-10-08", 100, 2_000_000, 1),
                                          ("BBB", "2026-10-15", 1, 1, 150_000_000),
                                          ("MU", None, None, None, None),
                                          ("BRK.B", "2026-12-01", 5, 1, 1),
                                          ("CCC", "2026-10-06", 100, 1_000_000, 1),
                                          ("DDD", "2026-10-30", 1, 1, 1)))
        self.calendar._cache["items"] = items
        return items

    def test_finite_missing_values_and_dates(self):
        for value in (None, "NaN", "Infinity", True, "no"):
            self.assertIsNone(number(value))
        self.assertEqual(number(-0.19), -0.19)
        self.assertIsNone(number(-1, nonnegative=True))
        for value in (0, -1, "NaN", 10**30):
            self.assertIsNone(event_date(value))
        items = parse_directory(directory(("AAA", None, "Infinity", -1, None)))
        self.assertIsNone(items[0]["dollar_volume"])
        self.assertEqual(items[0]["session"], "unknown")

    def test_directory_requires_complete_coverage_and_excludes_noncompanies(self):
        payload = directory(("AAA", None, 1, 1, 1))
        payload["totalCount"] = 2
        with self.assertRaises(ValueError):
            parse_directory(payload)
        payload = directory(("AAA", None, 1, 1, 1), ("BBB", None, 1, 1, 1))
        payload["data"][1]["d"][1] = "Company Preferred Stock"
        self.assertEqual(len(parse_directory(payload)), 1)
        payload["data"][0]["d"] = ["broken"]
        with self.assertRaises(ValueError):
            parse_directory(payload)

    def test_liquidity_both_measures_and_unknown_opt_in(self):
        self.seed()
        result = self.calendar.query(today=TODAY)
        self.assertEqual([item["symbol"] for item in result["items"]], ["AAA", "BBB"])
        self.assertEqual(result["coverage"]["companies"], 6)
        self.assertEqual(result["coverage"]["liquid_popular"], 5)
        self.assertEqual(result["coverage"]["unknown_dates"], 2)
        result = self.calendar.query(today=TODAY, include_unknown=True)
        self.assertIn("MU", [item["symbol"] for item in result["items"]])
        self.assertEqual(self.path.read_text(encoding="utf-8"), json.dumps(self.raw))

    def test_range_boundary_sort_paging_scopes_and_search(self):
        self.seed()
        self.assertEqual(self.calendar.query(today=TODAY, days="7")["total"], 1)
        self.assertEqual(self.calendar.query(today=TODAY, days="90", scope="portfolio")["items"][0]["symbol"], "BRK.B")
        result = self.calendar.query(today=TODAY, scope="all", sort="name", limit=1, offset=100)
        self.assertEqual(result["offset"], result["total"] - 1)
        self.assertEqual(len(result["items"]), 1)
        self.assertEqual(self.calendar.query(today=TODAY, search="美光", include_unknown=True)["total"], 1)
        self.assertEqual(self.calendar.query(today=TODAY, scope="watchlist")["total"], 0)
        with self.assertRaises(ValueError):
            self.calendar.query(days="365")
        with self.assertRaises(ValueError):
            self.calendar.query(offset=-1)

    def test_nasdaq_session_eps_negative_and_conflicts_not_confirmation(self):
        items = self.seed()
        enrich_calendar(items, nasdaq(TODAY, [{"symbol": "AAA", "time": "time-after-hours", "epsForecast": "($0.19)", "fiscalQuarterEnding": "Sep/2026"}]), TODAY)
        self.assertEqual(items[0]["session"], "after_close")
        self.assertEqual(items[0]["eps_forecast"], -0.19)
        self.assertTrue(items[0]["date_conflict"])
        self.assertEqual(items[0]["date_status"], "estimated")
        self.assertEqual({source["date"] for source in items[0]["sources"]}, {"2026-10-07", "2026-10-08"})
        enrich_calendar(items, nasdaq(TODAY + timedelta(days=1), [{"symbol": "AAA"}]), TODAY + timedelta(days=1))
        self.assertEqual(items[0]["earnings_date"], "2026-10-07")
        with self.assertRaises(ValueError):
            enrich_calendar(items, nasdaq(TODAY, []), date(2026, 10, 8))

    def test_annotations_include_unknown_expired_and_companies_outside_pool(self):
        self.seed()
        before = json.dumps(self.calendar._cache)
        with patch.object(self.calendar, "_fetch_directory") as fetch:
            result = self.calendar.annotations(today=TODAY)
        fetch.assert_not_called()
        self.assertEqual(len(result["items"]), 6)
        self.assertEqual(result["timezone"], "America/New_York")
        by_symbol = {item["symbol"]:item for item in result["items"]}
        self.assertEqual(by_symbol["MU"]["date_status"], "unknown")
        self.assertEqual(by_symbol["CCC"]["date_status"], "expired")
        self.assertEqual(by_symbol["BRK.B"]["earnings_date"], "2026-12-01")
        self.assertIn("DDD", by_symbol)
        self.assertNotIn("dollar_volume", by_symbol["DDD"])
        self.assertEqual(before, json.dumps(self.calendar._cache))

    def test_annotation_conflicts_preserve_evidence_and_source_freshness(self):
        items = self.seed()
        enrich_calendar(items, nasdaq(TODAY, [{"symbol":"AAA", "time":"time-pre-market"}]), TODAY)
        self.calendar._cache["collected_at"] = "2026-10-07T12:00:00+00:00"
        with patch("quant_news_monitor.earnings_calendar.utc_now", return_value=datetime(2026,10,7,13,tzinfo=timezone.utc)):
            result = self.calendar.annotations(today=TODAY)
        item = next(item for item in result["items"] if item["symbol"] == "AAA")
        self.assertEqual(item["date_status"], "conflict")
        self.assertEqual(item["session"], "before_open")
        self.assertEqual({source["date"] for source in item["sources"]}, {"2026-10-07","2026-10-08"})
        self.assertFalse(result["runtime"]["stale"])
        self.assertEqual(result["runtime"]["collected_at"], "2026-10-07T12:00:00+00:00")

    def test_refresh_persists_one_snapshot_even_if_secondary_source_fails(self):
        items = self.seed()
        with patch.object(self.calendar, "_fetch_directory", return_value=items), patch("quant_news_monitor.earnings_calendar.news_http.fetch", side_effect=OSError("source blocked")):
            self.assertTrue(self.calendar.refresh())
        restored = EarningsCalendar(self.calendar.database, ConfigStore(self.path))
        self.assertEqual(len(restored.query(today=TODAY)["items"]), 2)
        self.assertIn("source blocked", restored.runtime()["warnings"][0])
        restored.shutdown()
        with closing(sqlite3.connect(self.calendar.database)) as connection:
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM earnings_calendar_cache").fetchone()[0], 1)

    def test_primary_failure_preserves_cache_and_honors_retry_after(self):
        self.seed()
        error = HTTPError("https://example.com", 429, "rate limited", {"Retry-After": "1200"}, None)
        with patch.object(self.calendar, "_fetch_directory", side_effect=error):
            self.assertFalse(self.calendar.refresh())
        self.assertEqual(self.calendar.query(today=TODAY)["coverage"]["companies"], 6)
        self.assertGreaterEqual(self.calendar.runtime()["retry_after_seconds"], 1199)
        self.assertFalse(self.calendar.trigger_refresh())
        self.assertTrue(self.calendar.runtime()["stale"])
        error.close()

    def test_busy_refresh_and_future_cache_timestamp(self):
        self.calendar._busy = True
        self.assertFalse(self.calendar.refresh())
        self.assertFalse(self.calendar.trigger_refresh())
        self.calendar._busy = False
        self.calendar._cache["collected_at"] = "2026-10-07T12:00:00+00:00"
        with patch("quant_news_monitor.earnings_calendar.utc_now", return_value=datetime(2026, 10, 7, 13, tzinfo=timezone.utc)):
            self.assertFalse(self.calendar.runtime()["stale"])


if __name__ == "__main__":
    unittest.main()
