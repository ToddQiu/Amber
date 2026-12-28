from __future__ import annotations

import copy
import json
import tempfile
import threading
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from quant_news_monitor.index_monitor import INDEX_CATALOG, INDEX_DEFINITIONS, IndexMonitor, _fetch_index_quote, _session_state
from quant_news_monitor.startup_cache import SnapshotStore


NOW = datetime(2026, 9, 4, 2, 0, tzinfo=timezone.utc)


def payload(definition, now=NOW):
    if definition["id"] == "kospi":
        return {"datas": [{"itemCode": "KOSPI", "symbolCode": "KOSPI", "closePriceRaw": "110",
                          "compareToPreviousClosePriceRaw": "10", "highPriceRaw": "112", "lowPriceRaw": "99",
                          "localTradedAt": now.isoformat(), "marketStatus": "OPEN",
                          "stockExchangeType": {"delayTime": 0, "zoneId": "Asia/Seoul"}}]}
    return {"chart": {"result": [{"meta": {
        "symbol": definition["symbol"], "instrumentType": "INDEX",
        "currency": definition["provider_currency"], "regularMarketPrice": 110,
        "regularMarketTime": now.timestamp(), "previousClose": 100,
        "chartPreviousClose": 90, "regularMarketDayHigh": 112, "regularMarketDayLow": 99,
        "currentTradingPeriod": {"regular": {"start": now.timestamp() - 3600, "end": now.timestamp() + 14400}},
    }}]}}


def sample(definition, now=NOW):
    tencent = {"symbol": definition["symbol"], "price": 110, "previous_close": 100, "change_pct": 10,
               "quote_time": now.isoformat(), "day_high": 112, "day_low": 99}
    # The quote path tries CNBC first during US hours; keep these fixture
    # tests hermetic (and time-of-day independent) by making CNBC unavailable.
    with patch("quant_news_monitor.index_monitor._request_json", return_value=payload(definition, now)), \
            patch("quant_news_monitor.index_monitor.fetch_tencent_quote", return_value=tencent), \
            patch("quant_news_monitor.public_quotes.cnbc_us_price", side_effect=ValueError("CNBC unavailable in tests")):
        return _fetch_index_quote(definition, 1)


class IndexMonitorTests(unittest.TestCase):
    def setUp(self):
        patch("quant_news_monitor.index_monitor.IndexMonitor._refresh_references").start()
        self.now = NOW
        self.monitor = IndexMonitor(now=lambda: self.now)
        self.rows = {d["symbol"]: sample(d) for d in INDEX_DEFINITIONS}
        self.fetch = patch("quant_news_monitor.index_monitor._fetch_index_quote",
                           side_effect=lambda d, _: copy.deepcopy(self.rows[d["symbol"]])).start()
        self.addCleanup(patch.stopall)

    def test_default_real_indices_with_point_units_and_provenance(self):
        snapshot = self.monitor.refresh()
        self.assertEqual([q["symbol"] for q in snapshot["quotes"]], ["000001.SS", "^KS11", "000688.SS", "^SOX", "^IXIC"])
        self.assertEqual(snapshot["quotes"][2]["name"], "科创50")
        for row in snapshot["quotes"]:
            self.assertEqual(row["instrument_type"], "INDEX")
            self.assertEqual(row["unit"], "points")
            self.assertIsNone(row["currency"])
            self.assertEqual(row["previous_close"], 100)
            self.assertAlmostEqual(row["change_pct"], 10)
            self.assertEqual(row["fetched_at"], NOW.isoformat())
            self.assertIn("https://", row["source_url"])
            self.assertEqual(row["news_kind"], "external_search")
            if row["id"] == "kospi":
                self.assertEqual(row["delay_seconds"], 0)
                self.assertEqual(row["status"], "live")
            else:
                self.assertIsNone(row["delay_seconds"])
                self.assertNotEqual(row["status"], "live")
        json.dumps(snapshot, allow_nan=False)

    def test_partial_failure_and_recovery_keep_other_quotes(self):
        original = self.monitor.refresh()
        self.now += timedelta(minutes=2)
        self.rows["^SOX"]["price"] = float("nan")
        self.rows["^KS11"].update(price=115, quote_time=self.now.isoformat())
        result = self.monitor.refresh(force=True)
        self.assertEqual(result["status"], "partial")
        self.assertEqual(result["quotes"][1]["price"], 115)
        failed = result["quotes"][3]
        self.assertEqual(failed["price"], original["quotes"][3]["price"])
        self.assertEqual(failed["quote_time"], original["quotes"][3]["quote_time"])
        self.assertEqual(failed["fetched_at"], original["quotes"][3]["fetched_at"])
        self.assertEqual(failed["status"], "stale")
        self.rows["^SOX"] = sample(INDEX_DEFINITIONS[3], self.now)
        recovered = self.monitor.refresh(force=True)["quotes"][3]
        self.assertIsNone(recovered["error"])
        self.assertFalse(recovered["cached"])

    def test_cold_start_failure_keeps_all_placeholders_not_zeros(self):
        self.fetch.side_effect = OSError("offline")
        snapshot = self.monitor.refresh()
        self.assertEqual(snapshot["status"], "error")
        self.assertEqual(len(snapshot["quotes"]), 5)
        self.assertTrue(all(row["price"] is None and row["status"] == "unavailable" for row in snapshot["quotes"]))

    def test_older_or_future_source_time_never_replaces_last_valid_value(self):
        self.monitor.refresh()
        for invalid in (NOW - timedelta(days=1), NOW + timedelta(minutes=2)):
            self.rows["^KS11"].update(price=999, quote_time=invalid.isoformat())
            row = self.monitor.refresh(force=True)["quotes"][1]
            self.assertEqual(row["price"], 110)
            self.assertEqual(row["status"], "stale")

    def test_closed_same_value_two_second_source_jitter_preserves_confirmed_quote(self):
        self.monitor.refresh()
        self.rows["^SOX"]["quote_time"] = (NOW - timedelta(seconds=2)).isoformat()
        quote = self.monitor.refresh(force=True)["quotes"][3]
        self.assertEqual(quote["quote_time"], NOW.isoformat())
        self.assertEqual(quote["price"], 110)
        self.assertIsNone(quote["error"])
        self.assertEqual(quote["status"], "closed")
        self.rows["^SOX"]["price"] = 111
        changed = self.monitor.refresh(force=True)["quotes"][3]
        self.assertEqual(changed["price"], 110)
        self.assertEqual(changed["status"], "stale")

    def test_active_unknown_delay_indices_do_not_look_current_for_thirty_minutes(self):
        self.monitor.refresh()
        self.now += timedelta(seconds=121)
        star = self.monitor.snapshot()["quotes"][2]
        self.assertEqual(star["status"], "stale")
        self.assertEqual(star["quote_time"], NOW.isoformat())

    def test_star50_old_yahoo_cache_cannot_acquire_tencent_provenance(self):
        with tempfile.TemporaryDirectory() as directory:
            store = SnapshotStore(Path(directory) / "monitor.db")
            self.monitor.refresh()
            saved = self.monitor.snapshot()
            saved["quotes"][2]["source"] = "Yahoo Finance"
            store.save("indices", saved, force=True)
            restored = IndexMonitor(now=lambda: NOW, snapshot_store=store).snapshot()["quotes"][2]
            self.assertIsNone(restored["price"])
            self.assertEqual(restored["source_url"], "https://gu.qq.com/sh000688")

    def test_polling_ttl_and_snapshot_are_isolated(self):
        first = self.monitor.refresh()
        first["quotes"][1]["price"] = 999
        second = self.monitor.refresh()
        self.assertEqual(self.fetch.call_count, 5)
        self.assertEqual(second["quotes"][1]["price"], 110)
        self.assertFalse(second["refresh_in_progress"])
        self.now += timedelta(hours=1)
        self.assertEqual(self.monitor.snapshot()["quotes"][1]["status"], "stale")

    def test_weekend_retains_values_without_relabelling_timestamp(self):
        self.monitor.refresh()
        self.now += timedelta(days=1)
        snapshot = self.monitor.snapshot()
        self.assertEqual(snapshot["status"], "closed")
        self.assertTrue(all(q["price"] == 110 and q["quote_time"] == NOW.isoformat() for q in snapshot["quotes"]))

    def test_concurrent_refresh_is_single_flight_and_reads_do_not_block(self):
        entered, release = threading.Event(), threading.Event()
        def blocked(definition, _):
            entered.set()
            if not release.wait(3):
                raise TimeoutError("test worker timed out")
            return self.rows[definition["symbol"]]
        self.fetch.side_effect = blocked
        worker = threading.Thread(target=self.monitor.refresh)
        worker.start()
        try:
            self.assertTrue(entered.wait(2))
            self.assertTrue(self.monitor.refresh()["refresh_in_progress"])
            self.assertEqual(len(self.monitor.snapshot()["quotes"]), 5)
        finally:
            release.set()
            worker.join(5)
        self.assertFalse(worker.is_alive())
        self.assertEqual(self.fetch.call_count, 5)
        self.assertFalse(self.monitor.snapshot()["refresh_in_progress"])

    def test_start_is_idempotent_and_shutdown_stops_worker(self):
        self.monitor.start()
        worker = self.monitor._thread
        self.monitor.start()
        self.assertIs(self.monitor._thread, worker)
        self.monitor.shutdown()
        worker.join(2)
        self.assertFalse(worker.is_alive())

    def test_sqlite_restart_restores_individual_valid_rows_under_own_key(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "monitor.db"
            store = SnapshotStore(path)
            store.save("korea", {"unchanged": True})
            first = IndexMonitor(now=lambda: NOW, snapshot_store=store)
            first.refresh()
            saved = store.load("indices")
            saved["quotes"][2]["price"] = -1
            saved["quotes"][3]["instrument_type"] = "ETF"
            saved["quotes"][1]["source_url"] = "javascript:alert(1)"
            store.save("indices", saved, force=True)
            restored = IndexMonitor(now=lambda: NOW, snapshot_store=SnapshotStore(path)).snapshot()
            self.assertEqual(restored["quotes"][1]["price"], 110)
            self.assertEqual(restored["quotes"][1]["status"], "stale")
            self.assertEqual(restored["quotes"][1]["source_url"], "https://m.stock.naver.com/domestic/index/KOSPI/total")
            self.assertIsNone(restored["quotes"][2]["price"])
            self.assertIsNone(restored["quotes"][3]["price"])
            self.assertEqual(restored["quotes"][4]["price"], 110)
            first.shutdown()
            self.assertEqual(store.load("korea"), {"unchanged": True})


class IndexSourceTests(unittest.TestCase):
    def setUp(self):
        # See sample(): CNBC must stay out of these fixture tests.
        patch("quant_news_monitor.public_quotes.cnbc_us_price",
              side_effect=ValueError("CNBC unavailable in tests")).start()
        self.addCleanup(patch.stopall)

    def test_parser_rejects_wrong_symbol_etf_bad_currency_price_and_time(self):
        definition = INDEX_DEFINITIONS[3]
        for field, value in (("symbol", "EWY"), ("instrumentType", "ETF"), ("currency", "KRW"),
                             ("regularMarketPrice", 0), ("regularMarketPrice", True),
                             ("regularMarketPrice", "NaN"), ("regularMarketTime", None), ("regularMarketTime", -1)):
            data = payload(definition)
            data["chart"]["result"][0]["meta"][field] = value
            with self.subTest(field=field, value=value), patch("quant_news_monitor.index_monitor._request_json", return_value=data):
                with self.assertRaises(ValueError):
                    _fetch_index_quote(definition, 1)

    def test_provider_delay_is_not_computed_from_quote_age(self):
        data = payload(INDEX_DEFINITIONS[3])
        for value, status, seconds in ((15, "delayed", 900), (0, "reported_realtime", 0), (None, "delayed", None), (-1, "delayed", None)):
            data["chart"]["result"][0]["meta"]["exchangeDataDelayedBy"] = value
            with patch("quant_news_monitor.index_monitor._request_json", return_value=data):
                row = _fetch_index_quote(INDEX_DEFINITIONS[3], 1)
            self.assertEqual((row["delay_status"], row["delay_seconds"]), (status, seconds))

    def test_empty_chart_and_absent_previous_close_do_not_invent_data(self):
        with patch("quant_news_monitor.index_monitor._request_json", return_value={"chart": {"result": []}}):
            with self.assertRaises(ValueError):
                _fetch_index_quote(INDEX_DEFINITIONS[3], 1)
        data = payload(INDEX_DEFINITIONS[3])
        meta = data["chart"]["result"][0]["meta"]
        meta.pop("previousClose"); meta.pop("chartPreviousClose")
        with patch("quant_news_monitor.index_monitor._request_json", return_value=data):
            row = _fetch_index_quote(INDEX_DEFINITIONS[3], 1)
        self.assertIsNone(row["change_pct"])

    def test_extreme_source_numbers_do_not_create_nonfinite_json(self):
        data = payload(INDEX_DEFINITIONS[3])
        meta = data["chart"]["result"][0]["meta"]
        meta.update(regularMarketPrice=1e308, previousClose=1e-308)
        with patch("quant_news_monitor.index_monitor._request_json", return_value=data):
            row = _fetch_index_quote(INDEX_DEFINITIONS[3], 1)
        self.assertIsNone(row["change_pct"])
        json.dumps(row, allow_nan=False)

    def test_lunch_dst_and_unverified_holiday_state(self):
        self.assertEqual(_session_state(INDEX_DEFINITIONS[2], {}, NOW.replace(hour=4))[0], "break")
        self.assertEqual(_session_state(INDEX_DEFINITIONS[3], {}, NOW.replace(hour=13, minute=35))[0], "unknown")
        winter = datetime(2026, 12, 4, 13, 35, tzinfo=timezone.utc)
        self.assertEqual(_session_state(INDEX_DEFINITIONS[3], {}, winter)[0], "closed")
        self.assertEqual(_session_state(INDEX_DEFINITIONS[3], {}, winter.replace(hour=14))[0], "unknown")
        holiday = datetime(2026, 10, 1, 2, tzinfo=timezone.utc)
        self.assertEqual(_session_state(INDEX_DEFINITIONS[2], {}, holiday)[0], "unknown")


class IndexReferenceIntegrationTests(unittest.TestCase):
    def test_closed_index_does_not_slow_the_ten_second_cfd_reference_cycle(self):
        now = NOW
        monitor = IndexMonitor(now=lambda: now)
        monitor.configure(["nasdaq"])
        original = sample(INDEX_DEFINITIONS[4])
        with patch("quant_news_monitor.index_monitor._fetch_index_quote", return_value=original) as fetch_index, \
                patch("quant_news_monitor.index_references.fetch_index_reference", return_value={"symbol": "NQ.CFD"}) as fetch_reference, \
                patch("quant_news_monitor.index_references.evaluate_reference", side_effect=lambda _, reference, __: reference):
            with patch("quant_news_monitor.index_monitor.time.monotonic", return_value=100):
                monitor.refresh()
            now += timedelta(seconds=11)
            with patch("quant_news_monitor.index_monitor.time.monotonic", return_value=111):
                monitor.refresh()
        self.assertEqual(fetch_index.call_count, 1)
        self.assertEqual(fetch_reference.call_count, 2)

    def test_nasdaq_tiles_share_one_cfd_fetch_and_etf_refreshes_each_cycle(self):
        now = NOW
        monitor = IndexMonitor(now=lambda: now)
        definitions = tuple(d for d in INDEX_CATALOG if d["id"] in {"sox", "nasdaq", "nasdaq100"})
        with patch("quant_news_monitor.index_references.fetch_index_reference", return_value={"active": False}) as fetch:
            monitor._refresh_references(definitions, force=False)
            self.assertEqual(sorted(call.args[0] for call in fetch.call_args_list), ["NQ.CFD", "SOXX"])
            now += timedelta(seconds=11)
            monitor._refresh_references(definitions, force=False)
            self.assertEqual(sorted(call.args[0] for call in fetch.call_args_list[2:]), ["NQ.CFD", "SOXX"])
            now += timedelta(seconds=49)
            monitor._refresh_references(definitions, force=False)
            self.assertEqual(fetch.call_count, 6)

    def test_original_indices_remain_identical_when_reference_is_attached(self):
        monitor = IndexMonitor(now=lambda: NOW)
        rows = {d["id"]: sample(d) for d in INDEX_DEFINITIONS}
        with patch("quant_news_monitor.index_monitor._fetch_index_quote", side_effect=lambda d, _: rows[d["id"]]), \
                patch("quant_news_monitor.index_references.fetch_index_reference", side_effect=lambda symbol, *_: {"symbol": symbol, "price": 987, "active": True}), \
                patch("quant_news_monitor.index_references.evaluate_reference", side_effect=lambda _, reference, __: reference):
            snapshot = monitor.refresh()
        sox, nasdaq = snapshot["quotes"][3:]
        self.assertEqual((sox["symbol"], sox["instrument_type"], sox["price"]), ("^SOX", "INDEX", 110))
        self.assertEqual((nasdaq["symbol"], nasdaq["instrument_type"], nasdaq["price"]), ("^IXIC", "INDEX", 110))
        self.assertEqual(sox["reference"]["symbol"], "SOXX")
        self.assertEqual(nasdaq["reference"]["symbol"], "NQ.CFD")
        self.assertEqual(nasdaq["reference"]["price"], 987)


if __name__ == "__main__":
    unittest.main()
