import copy
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from unittest.mock import Mock, patch

from quant_news_monitor.chart_cache import ChartWork
from quant_news_monitor.portfolio_chart import build_technical_analysis, resample_intraday_chart
from quant_news_monitor.webapp import AppState


def source_chart(value=100):
    start = datetime.fromisoformat("2026-11-05T09:30:00-05:00")
    rows = [{"timestamp": int((start + timedelta(minutes=i)).timestamp()),
             "date": "2026-11-05", "open": value + i, "high": value + i + 2,
             "low": value + i - 1, "close": value + i + 1, "volume": 10}
            for i in range(20)]
    return {"symbol": "AAPL", "mode": "intraday", "period": "1d", "interval": "1m",
            "candles": rows, "exchange_timezone": "America/New_York", "note": "原始行情。",
            "source_url": "https://finance.yahoo.com/quote/AAPL/chart/",
            "stats": {"latest": rows[-1]["close"], "latest_timestamp": rows[-1]["timestamp"], "points": len(rows)}}


class ChartPerformanceTests(unittest.TestCase):
    def setUp(self):
        self.state = AppState.__new__(AppState)
        self.state._lock = threading.RLock()
        self.state._chart_cache = {}
        self.state.snapshot_store = Mock()
        self.state.snapshot_store.save.return_value = True
        self.key = ("US", "AAPL", "intraday", "1d")

    def chart(self, symbol="AAPL", mode="intraday", period="1d", interval=None):
        return self.state.portfolio_chart("US", symbol, period, mode, interval=interval)

    def concurrent_requests(self, fetch, *, interval=None):
        entered, release, joined = threading.Event(), threading.Event(), threading.Event()

        def blocked_fetch(*args, **kwargs):
            entered.set()
            if not release.wait(5):
                raise AssertionError("fetch was not released")
            return fetch(*args, **kwargs)

        with patch("quant_news_monitor.webapp.fetch_portfolio_chart", side_effect=blocked_fetch) as mocked:
            with ThreadPoolExecutor(max_workers=2) as pool:
                first = pool.submit(self.chart, interval=interval)
                try:
                    self.assertTrue(entered.wait(5))
                    with self.state._lock:
                        flight = self.state._chart_runtime.inflight[self.key]
                    original_result = flight.result

                    def waiting_result():
                        joined.set()
                        return original_result()

                    with patch.object(flight, "result", side_effect=waiting_result):
                        second = pool.submit(self.chart, interval=interval)
                        self.assertTrue(joined.wait(5), "second request must join the actual pending fetch")
                        release.set()
                        results = []
                        for request in (first, second):
                            try:
                                results.append(request.result(5))
                            except RuntimeError as exc:
                                results.append(exc)
                finally:
                    release.set()
        return results, mocked.call_count

    def test_concurrent_same_chart_fetches_and_resamples_once(self):
        source = source_chart()
        with patch("quant_news_monitor.webapp.resample_intraday_chart", wraps=resample_intraday_chart) as resample:
            results, calls = self.concurrent_requests(lambda *args, **kwargs: source, interval="5m")
        self.assertEqual(calls, 1)
        self.assertEqual(resample.call_count, 1)
        self.assertEqual(results[0], results[1])
        results[0]["candles"][0]["close"] = 0
        self.assertNotEqual(results[1]["candles"][0]["close"], 0)
        self.assertEqual(self.state.snapshot_store.save.call_count, 1)
        self.assertEqual(self.state._chart_cache[self.key][1]["interval"], "1m")

    def test_failed_shared_refresh_retains_only_matching_source_without_resetting_age(self):
        source = source_chart()
        with patch("quant_news_monitor.webapp.fetch_portfolio_chart", return_value=source):
            self.chart(interval="5m")
        self.state._chart_cache[self.key] = (-float("inf"), self.state._chart_cache[self.key][1])

        def unavailable(*args, **kwargs):
            raise RuntimeError("offline")

        with patch("quant_news_monitor.webapp.resample_intraday_chart", wraps=resample_intraday_chart) as resample:
            results, calls = self.concurrent_requests(unavailable, interval="5m")
        self.assertEqual(calls, 1)
        self.assertEqual(resample.call_count, 0)
        for result in results:
            self.assertTrue(result["retained_from_cache"])
            self.assertIn("不是最新报价", result["note"])
            self.assertEqual(result["stats"]["latest_timestamp"], source["stats"]["latest_timestamp"])
        self.assertEqual(self.state._chart_cache[self.key][0], -float("inf"))
        self.assertEqual(self.state.snapshot_store.save.call_count, 1)
        with patch("quant_news_monitor.webapp.fetch_portfolio_chart", side_effect=unavailable):
            with self.assertRaises(RuntimeError):
                self.chart("MSFT")
            with self.assertRaises(RuntimeError):
                self.chart(mode="daily", period="3m")
        with patch("quant_news_monitor.webapp.fetch_portfolio_chart", return_value=source_chart(200)):
            recovered = self.chart(interval="5m")
        self.assertNotIn("retained_from_cache", recovered)
        self.assertNotIn("不是最新报价", recovered["note"])
        self.assertEqual(recovered["stats"]["latest"], 220)

    def test_shared_cold_failure_releases_waiters_and_allows_retry(self):
        def unavailable(*args, **kwargs):
            raise RuntimeError("offline")

        results, calls = self.concurrent_requests(unavailable)
        self.assertEqual(calls, 1)
        self.assertTrue(all(isinstance(result, RuntimeError) for result in results))
        self.assertEqual(self.state._chart_cache, {})
        self.assertEqual(self.state._chart_runtime.inflight, {})
        self.state.snapshot_store.save.assert_not_called()
        with patch("quant_news_monitor.webapp.fetch_portfolio_chart", return_value=source_chart()) as fetch:
            self.assertEqual(self.chart()["stats"]["latest"], 120)
        fetch.assert_called_once()

    def test_reused_technical_work_still_rechecks_session_and_replaces_on_source_refresh(self):
        with patch("quant_news_monitor.webapp.fetch_portfolio_chart", return_value=source_chart()) as fetch, \
             patch("quant_news_monitor.webapp.build_technical_analysis", wraps=build_technical_analysis) as technical, \
             patch("quant_news_monitor.webapp.resample_intraday_chart", wraps=resample_intraday_chart) as resample, \
             patch("quant_news_monitor.webapp.chart_session_status", side_effect=["closed", "unknown", "closed"]):
            first = self.chart(interval="5m")
            first["technical"]["oscillators"]["rsi14"][0] = -999
            second = self.chart(interval="5m")
            third = self.chart(interval="5m")
        self.assertEqual(fetch.call_count, 1)
        self.assertEqual(technical.call_count, 1)
        self.assertEqual(resample.call_count, 1)
        self.assertNotIn("session_status", second)
        self.assertNotIn("休市", second["note"])
        self.assertEqual(third["note"].count("当前图表时段"), 1)
        self.assertNotEqual(second["technical"]["oscillators"]["rsi14"][0], -999)
        before = second["candles"]
        self.state._chart_cache[self.key] = (-float("inf"), self.state._chart_cache[self.key][1])
        with patch("quant_news_monitor.webapp.fetch_portfolio_chart", return_value=source_chart(200)), \
             patch("quant_news_monitor.webapp.resample_intraday_chart", wraps=resample_intraday_chart) as resample:
            newer = self.chart(interval="5m")
        self.assertEqual(resample.call_count, 1)
        self.assertNotEqual(newer["candles"], before)
        self.assertEqual(newer["stats"]["latest_timestamp"], second["stats"]["latest_timestamp"])

    def test_reordered_persistence_saves_latest_state_without_holding_global_lock(self):
        paused, release = threading.Event(), threading.Event()

        class DelayFirstLock:
            def __init__(self):
                self.lock = threading.Lock()
                self.count_lock = threading.Lock()
                self.count = 0

            def __enter__(self):
                with self.count_lock:
                    self.count += 1
                    first = self.count == 1
                if first:
                    paused.set()
                    if not release.wait(5):
                        raise AssertionError("snapshot writer was not released")
                self.lock.acquire()

            def __exit__(self, *args):
                self.lock.release()

        self.state._chart_runtime = ChartWork()
        self.state._chart_runtime.snapshot_lock = DelayFirstLock()
        snapshots = []
        self.state.snapshot_store.save.side_effect = lambda key, payload, **kwargs: snapshots.append(copy.deepcopy(payload))
        with patch("quant_news_monitor.webapp.fetch_portfolio_chart", return_value=source_chart()) as fetch:
            with ThreadPoolExecutor(max_workers=3) as pool:
                first = pool.submit(self.chart)
                try:
                    self.assertTrue(paused.wait(5))
                    # A same-key chart/short-term read and another source refresh
                    # both finish while the first source's persistence is delayed.
                    self.assertEqual(pool.submit(self.chart).result(5)["stats"]["latest"], 120)
                    pool.submit(self.chart, "MSFT").result(5)
                    self.assertEqual(fetch.call_count, 2)
                    release.set()
                    first.result(5)
                finally:
                    release.set()
        self.assertEqual(len(snapshots), 2)
        self.assertTrue(all({tuple(row["key"]) for row in payload["entries"]}
                            == {self.key, ("US", "MSFT", "intraday", "1d")} for payload in snapshots))

    def test_slow_disk_save_does_not_block_cache_readers_or_unrelated_state(self):
        saving, release = threading.Event(), threading.Event()

        def slow_save(*args, **kwargs):
            saving.set()
            if not release.wait(5):
                raise AssertionError("disk save was not released")
            return True

        def read_runtime():
            with self.state._lock:
                return len(self.state._chart_cache)

        self.state.snapshot_store.save.side_effect = slow_save
        with patch("quant_news_monitor.webapp.fetch_portfolio_chart", return_value=source_chart()):
            with ThreadPoolExecutor(max_workers=2) as pool:
                first = pool.submit(self.chart)
                try:
                    self.assertTrue(saving.wait(5))
                    self.assertEqual(pool.submit(read_runtime).result(2), 1)
                    self.assertEqual(pool.submit(self.chart).result(2)["stats"]["latest"], 120)
                    release.set()
                    first.result(5)
                finally:
                    release.set()


if __name__ == "__main__":
    unittest.main()
