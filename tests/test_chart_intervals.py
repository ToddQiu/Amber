import copy
import json
import threading
import unittest
import urllib.error
import urllib.request
from datetime import datetime, timedelta
from unittest.mock import Mock, patch

from quant_news_monitor.portfolio_chart import normalize_chart_interval, resample_intraday_chart
from quant_news_monitor.webapp import AppState, DashboardServer


def candle(local_time, value=100, volume=10, session="regular"):
    stamp = int(datetime.fromisoformat(local_time).timestamp())
    return {"timestamp": stamp, "date": local_time[:10], "datetime": datetime.fromtimestamp(stamp).isoformat(),
            "open": value, "high": value + 3, "low": value - 1, "close": value + 2,
            "volume": volume, "session": session}


def chart(rows, zone="America/New_York"):
    return {"mode": "intraday", "kind": "intraday", "interval": "1m", "period": "1d",
            "candles": rows, "exchange_timezone": zone, "source": "fixture",
            "stats": {"latest": rows[-1]["close"], "points": len(rows), "change_pct": 2.5,
                      "latest_timestamp": rows[-1]["timestamp"]}, "note": "原始1分钟数据。"}


class ChartIntervalTests(unittest.TestCase):
    def test_ohlcv_partial_period_cutoff_and_indicators_follow_the_selected_interval(self):
        start = datetime.fromisoformat("2026-11-05T09:30:00-05:00")
        rows = [candle((start + timedelta(minutes=i)).isoformat(), 100 + i) for i in range(37)]
        source = chart(rows)
        before = copy.deepcopy(source)
        for interval, size, count in [("5m", 5, 8), ("10m", 10, 4), ("15m", 15, 3), ("30m", 30, 2), ("60m", 60, 1)]:
            with self.subTest(interval=interval):
                result = resample_intraday_chart(source, "US", interval)
                first = result["candles"][0]
                n = min(size, len(rows))
                self.assertEqual([first[k] for k in ("open", "high", "low", "close", "volume")],
                                 [100, 100 + n - 1 + 3, 99, 100 + n - 1 + 2, n * 10])
                self.assertEqual(result["stats"]["points"], count)
                self.assertEqual(result["stats"]["latest_timestamp"], rows[-1]["timestamp"])
                self.assertEqual(result["stats"]["change_pct"], 2.5)
                self.assertTrue(result["candles"][-1]["partial"])
                self.assertEqual(len(result["technical"]["oscillators"]["rsi14"]), count)
        self.assertEqual(source, before)

    def test_exchange_opening_lunch_dates_and_us_session_boundaries_stay_separate(self):
        rows = [candle(f"2026-11-05T{time}:00+08:00") for time in ("09:30", "10:29", "11:29", "13:00")]
        rows += [candle("2026-11-06T09:30:00+08:00")]
        result = resample_intraday_chart(chart(rows, "Asia/Shanghai"), "CN", "60m")
        self.assertEqual(len(result["candles"]), 4)
        self.assertEqual([r["source_points"] for r in result["candles"]], [2, 1, 1, 1])
        rows = [candle("2026-11-05T09:29:00-05:00", session="pre"),
                candle("2026-11-05T09:30:00-05:00"), candle("2026-11-05T09:59:00-05:00"),
                candle("2026-11-05T16:00:00-05:00", session="post")]
        result = resample_intraday_chart(chart(rows), "US", "60m")
        self.assertEqual([r["source_points"] for r in result["candles"]], [1, 2, 1])
        self.assertEqual(result["candles"][1]["timestamp"], rows[1]["timestamp"])

    def test_missing_volume_and_minutes_are_not_fabricated(self):
        rows = [candle("2026-11-05T09:31:00-05:00", volume=None),
                candle("2026-11-05T09:33:00-05:00"), candle("2026-11-05T09:45:00-05:00", volume=0)]
        result = resample_intraday_chart(chart(rows), "US", "5m")
        self.assertEqual(len(result["candles"]), 2)
        self.assertIsNone(result["candles"][0]["volume"])
        self.assertEqual(result["candles"][1]["volume"], 0)
        self.assertEqual(result["candles"][0]["source_points"], 2)

    def test_default_one_minute_is_compatible_and_invalid_intervals_are_rejected_before_loading(self):
        source = chart([candle("2026-11-05T09:30:00-05:00")])
        self.assertIs(resample_intraday_chart(source, "US", "1m"), source)
        self.assertEqual(normalize_chart_interval("intraday", None), "1m")
        self.assertIsNone(normalize_chart_interval("daily", None))
        state = AppState.__new__(AppState)
        state._portfolio_chart_base = Mock(return_value=source)
        for interval in ("", "1s", "30s", "2m", "1h", "5M"):
            with self.subTest(interval=interval), self.assertRaises(ValueError):
                state.portfolio_chart("US", "AAPL", "1d", "intraday", interval=interval)
        with self.assertRaises(ValueError):
            state.portfolio_chart("US", "AAPL", "3m", "daily", interval="5m")
        state._portfolio_chart_base.assert_not_called()

    def test_shared_source_cache_and_retained_snapshots_remain_one_minute(self):
        state = AppState.__new__(AppState)
        state._lock = threading.RLock()
        state._chart_cache = {}
        state.snapshot_store = Mock()
        source = chart([candle(f"2026-11-05T09:{i}:00-05:00") for i in range(30, 40)])
        with patch("quant_news_monitor.webapp.fetch_portfolio_chart", return_value=source) as fetch:
            self.assertEqual(state.portfolio_chart("US", "AAPL", "1d", "intraday", interval="5m")["stats"]["points"], 2)
            self.assertEqual(state.portfolio_chart("US", "AAPL", "1d", "intraday", interval="10m")["stats"]["points"], 1)
            self.assertEqual(state.portfolio_chart("US", "AAPL", "1d", "intraday")["stats"]["points"], 10)
        self.assertEqual(fetch.call_count, 1)
        key = ("US", "AAPL", "intraday", "1d")
        self.assertEqual(state._chart_cache[key][1]["interval"], "1m")
        state._chart_cache[key] = (-float("inf"), source)
        with patch("quant_news_monitor.webapp.fetch_portfolio_chart", side_effect=RuntimeError("offline")):
            result = state.portfolio_chart("US", "AAPL", "1d", "intraday", interval="30m")
        self.assertTrue(result["retained_from_cache"])
        self.assertEqual(result["interval"], "30m")

    def test_http_interval_roundtrip_and_seconds_rejection(self):
        state = AppState.__new__(AppState)
        state._portfolio_chart_base = Mock(return_value=chart([
            candle(f"2026-11-05T09:{i}:00-05:00") for i in range(30, 45)]))
        server = DashboardServer(("127.0.0.1", 0), state)
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        base = f"http://127.0.0.1:{server.server_port}/api/portfolio/chart?market=US&symbol=AAPL&mode=intraday&period=1d"
        try:
            for interval, count in [("1m", 15), ("5m", 3), ("10m", 2), ("15m", 1), ("30m", 1), ("60m", 1)]:
                with urllib.request.urlopen(base + "&interval=" + interval) as response:
                    result = json.load(response)
                self.assertEqual(result["interval"], interval)
                self.assertEqual(result["stats"]["points"], count)
            calls = state._portfolio_chart_base.call_count
            for interval in ("1s", "30s", "", "bad"):
                with self.assertRaises(urllib.error.HTTPError) as caught:
                    urllib.request.urlopen(base + "&interval=" + interval)
                with caught.exception as response:
                    self.assertEqual(response.code, 400)
                    self.assertIn("error", json.load(response))
            self.assertEqual(state._portfolio_chart_base.call_count, calls)
        finally:
            server.shutdown()
            server.server_close()
            worker.join()


if __name__ == "__main__":
    unittest.main()
