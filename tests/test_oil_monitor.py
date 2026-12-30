from __future__ import annotations

import threading
import unittest
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from quant_news_monitor.analyzers import RuleAnalyzer
from quant_news_monitor.asset_monitor import (
    CrossAssetMonitor, OIL_PRICE_INTERVAL_SECONDS, _asset_alert_candidate,
    _build_probabilities, _collect_and_analyze_news, _fetch_oil_market_data,
    _news_direction, _serialize_market_data, build_asset_outlooks,
)
from quant_news_monitor.trump_monitor import apply_trump_factor_to_asset_snapshot


def payload():
    now = int(datetime.now(timezone.utc).timestamp()) // 300 * 300
    quote_time = now - 900
    timestamps = [quote_time - (299 - index) * 300 for index in range(300)]
    closes = [70 + index * 0.01 for index in range(300)]
    return {"chart": {"result": [{
        "meta": {"symbol": "CL=F", "instrumentType": "FUTURE", "currency": "USD",
                 "regularMarketPrice": closes[-1], "regularMarketTime": quote_time,
                 "shortName": "Crude Oil Test Contract",
                 "currentTradingPeriod": {"regular": {"start": now - 3600, "end": now + 3600}}},
        "timestamp": timestamps,
        "indicators": {"quote": [{"open": closes, "high": [x + .1 for x in closes],
                                  "low": [x - .1 for x in closes], "close": closes,
                                  "volume": [10] * 300}]},
    }]}}


def market():
    with patch("quant_news_monitor.asset_quotes._read_json", return_value=payload()):
        return _fetch_oil_market_data(1)


class OilQuoteTests(unittest.TestCase):
    def setUp(self):
        # Quote assertions describe a trading session, irrespective of when CI runs.
        current = datetime(2026, 11, 30, 15, tzinfo=timezone.utc)
        clock = self.enterContext(patch(f"{__name__}.datetime", wraps=datetime))
        clock.now.return_value = current
        for module in ("asset_monitor", "asset_quotes", "asset_signals"):
            self.enterContext(patch(f"quant_news_monitor.{module}.utc_now", return_value=current))
        self.enterContext(patch("quant_news_monitor.asset_monitor._cnbc_live_asset", return_value=None))
        self.enterContext(patch("quant_news_monitor.asset_monitor._uso_reference", return_value=None))
        self.cfd = self.enterContext(patch("quant_news_monitor.asset_monitor._wti_streaming_quote", return_value=None))
        self.enterContext(patch("quant_news_monitor.asset_monitor._oil_perpetual_reference", return_value=None))

    def test_wti_stream_requires_own_timestamp_usd_and_explicit_streaming(self):
        from quant_news_monitor.asset_quotes import _wti_streaming_quote
        now = datetime.now(timezone.utc)
        data = dict(exchange="TVC", name="USOIL", type="commodity", currency="USD",
                    update_mode="streaming", close=81, change_abs=1, last_bar_update_time=now.timestamp()-5)
        with patch("quant_news_monitor.asset_quotes._read_json", return_value=data) as read:
            tick = _wti_streaming_quote(1)
            self.assertEqual(tick["symbol"], "TVC:USOIL")
            self.assertAlmostEqual(tick["change_pct"], 1.25)
            self.assertEqual(datetime.fromisoformat(tick["price_time"]), now-timedelta(seconds=5))
            for bad in [dict(name="UKOIL"), dict(currency="CNY"), dict(update_mode="delayed_streaming_600"),
                        dict(last_bar_update_time=now.timestamp()-121), dict(close=float("nan")),
                        dict(last_bar_update_time=now.timestamp()+1)]:
                read.return_value = dict(data, **bad)
                self.assertIsNone(_wti_streaming_quote(1))
        monitor = CrossAssetMonitor("config.json", system_notifications_enabled=False)
        self.addCleanup(monitor.shutdown)
        self.cfd.return_value = tick
        monitor._refresh_slow_background("OIL", None)
        snapshot = monitor.snapshot()
        self.assertEqual(snapshot["current_quotes"]["OIL"]["symbol"], "TVC:USOIL")
        self.assertIsNone(snapshot["oil_reference"])
        self.assertFalse(snapshot["assets"])

    def test_quote_retains_provider_time_contract_and_delayed_status(self):
        raw = payload()
        with patch("quant_news_monitor.asset_quotes._read_json", return_value=raw) as fetch:
            data = _fetch_oil_market_data(1)
        self.assertIn("CL%3DF?interval=5m", fetch.call_args.args[0])
        self.assertEqual(data.symbol, "CL=F")
        self.assertEqual(data.price_time.timestamp(), raw["chart"]["result"][0]["meta"]["regularMarketTime"])
        self.assertTrue(data.delayed)
        serialized = _serialize_market_data(data)
        self.assertEqual(serialized["unit"], "USD / 桶")
        self.assertEqual(serialized["quote_status"], "delayed")
        self.assertEqual(serialized["contract_name"], "Crude Oil Test Contract")
        self.assertFalse(serialized["anomaly"]["triggered"])

    def test_missing_future_or_invalid_quote_is_not_substituted(self):
        changes = ({"regularMarketTime": None}, {"regularMarketPrice": float("nan")},
                   {"currency": "CNY"}, {"symbol": "BTC-USD"},
                   {"regularMarketTime": int(datetime.now(timezone.utc).timestamp()) + 3600})
        for change in changes:
            with self.subTest(change=change):
                raw = payload()
                raw["chart"]["result"][0]["meta"].update(change)
                with patch("quant_news_monitor.asset_quotes._read_json", return_value=raw):
                    with self.assertRaises(ValueError):
                        _fetch_oil_market_data(1)

    def test_invalid_and_duplicate_bars_do_not_enter_technical_series(self):
        raw = payload()
        result = raw["chart"]["result"][0]
        quote = result["indicators"]["quote"][0]
        # Copies prevent fixture aliasing between the OHLC arrays.
        quote["close"] = list(quote["close"])
        quote["close"][4] = None
        quote["close"][5] = float("nan")
        result["timestamp"][6] = result["timestamp"][7]
        with patch("quant_news_monitor.asset_quotes._read_json", return_value=raw):
            data = _fetch_oil_market_data(1)
        self.assertEqual(len(data.bars), 297)
        self.assertEqual(len(set(bar.timestamp for bar in data.bars)), 297)

    def test_delayed_oil_has_no_short_term_prediction_and_no_system_alert(self):
        data = market()
        rows = _build_probabilities({"OIL": data}, [], {})
        self.assertEqual(len(rows), 3)
        self.assertFalse(rows[0]["available"])
        self.assertIsNone(rows[0]["up_probability"])
        self.assertTrue(rows[1]["available"])
        self.assertTrue(rows[2]["available"])
        self.assertAlmostEqual(rows[2]["up_probability"] + rows[2]["down_probability"], 100)
        self.assertIn("延迟", rows[2]["basis_note"])
        self.assertIsNone(_asset_alert_candidate(replace(data, price=data.price * 1.1), data))
        adjusted = apply_trump_factor_to_asset_snapshot({"probabilities": rows}, [])
        self.assertIsNone(adjusted["probabilities"][0]["up_probability"])
        self.assertNotIn("trump_adjustment", adjusted["probabilities"][1])

    def test_stale_closed_or_insufficient_quotes_suspend_forecast_not_news(self):
        data = market()
        variants = [replace(data, price_time=data.price_time - timedelta(hours=2)),
                    replace(data, session_end=int(datetime.now(timezone.utc).timestamp()) - 1),
                    replace(data, bars=data.bars[-3:]), replace(data, session_start=None)]
        news = [{"asset": "OIL", "title": "OPEC cuts oil production", "url": "https://example.com/oil",
                 "published_at": datetime.now(timezone.utc).isoformat(), "direction": "bullish", "impact_score": .5}]
        for variant in variants:
            with self.subTest(variant=variant.price_time):
                rows = _build_probabilities({"OIL": variant}, news, {})
                self.assertTrue(all(row["up_probability"] is None for row in rows))
                outlook = build_asset_outlooks([_serialize_market_data(variant)], news, rows)[0]
                self.assertFalse(outlook["forecast"]["available"])
                self.assertIsNone(outlook["forecast"]["expected_low"])
                self.assertEqual(outlook["news_summary"]["story_count"], 1)
        without_price = build_asset_outlooks([], news, [])[0]
        self.assertEqual(without_price["news_summary"]["story_count"], 1)
        self.assertIsNone(without_price["forecast"]["up_probability"])

    def test_oil_refresh_is_throttled_isolated_and_retains_last_quote_on_failure(self):
        monitor = CrossAssetMonitor("config.json", system_notifications_enabled=False)
        monitor._next_slow_at["US5Y"] = float("inf")
        data = market()
        with patch("quant_news_monitor.asset_monitor._fetch_oil_market_data", return_value=data) as fetch:
            monitor._start_slow_refreshes_if_due()
            monitor._slow_threads["OIL"].join(3)
            monitor._start_slow_refreshes_if_due()
            self.assertEqual(fetch.call_count, 1)
            self.assertEqual(monitor.snapshot()["runtime"]["oil_price_interval_seconds"], 60)
        with patch("quant_news_monitor.asset_monitor._fetch_oil_market_data", side_effect=OSError("offline")) as fetch:
            monitor._refresh_slow_background("OIL", fetch)
        self.assertEqual(monitor._market_data["OIL"].price_time, data.price_time)
        self.assertIn("offline", monitor.snapshot()["runtime"]["slow_errors"]["OIL"][0])
        self.assertEqual(monitor.price_interval_seconds, 1)
        self.assertEqual(OIL_PRICE_INTERVAL_SECONDS, 60)
        monitor.shutdown()

    def test_slow_oil_worker_does_not_block_quote_scheduler_or_overlap(self):
        monitor = CrossAssetMonitor("config.json", system_notifications_enabled=False)
        monitor._next_slow_at["US5Y"] = float("inf")
        entered, release = threading.Event(), threading.Event()
        data = market()
        def slow_fetch(timeout):
            entered.set()
            release.wait(3)
            return data
        with patch("quant_news_monitor.asset_monitor._fetch_oil_market_data", side_effect=slow_fetch) as fetch:
            try:
                monitor._start_slow_refreshes_if_due()
                self.assertTrue(entered.wait(1))
                self.assertIn("OIL", monitor._slow_refreshing)
                self.assertFalse(monitor._price_refreshing)
                monitor._start_slow_refreshes_if_due()
                self.assertEqual(fetch.call_count, 1)
            finally:
                release.set()
                monitor._slow_threads["OIL"].join(3)
                monitor.shutdown()


class OilNewsTests(unittest.TestCase):
    def test_inventory_and_supply_direction_is_specific_to_oil(self):
        for title, expected in (
            ("Crude oil inventories fall after strong demand", 1),
            ("OPEC cuts oil production", 1), ("原油库存下降", 1),
            ("Oil prices drop as OPEC increases output", -1),
            ("原油库存增加，供应过剩", -1),
            ("OPEC denies production cuts", 0),
            ("Oil prices rise but crude inventories rise", 0),
            ("Bitcoin rises; unrelated company falls", 0),
        ):
            with self.subTest(title=title):
                self.assertEqual(_news_direction(title.casefold(), "OIL"), expected)

    def test_news_rule_analysis_does_not_invert_inventory_fall(self):
        def fetched(asset, timeout, **kwargs):
            return [{"title": "Crude oil inventories fall", "summary": "EIA petroleum data",
                     "source": "EIA", "url": "https://www.eia.gov/todayinenergy/detail.php?id=1",
                     "published_at": datetime.now(timezone.utc)}] if asset == "OIL" else []
        with patch("quant_news_monitor.asset_signals._fetch_asset_news", side_effect=fetched):
            news, errors = _collect_and_analyze_news(RuleAnalyzer(), 1)
        self.assertEqual(errors, [])
        self.assertEqual(len(news), 1)
        self.assertEqual(news[0]["asset"], "OIL")
        self.assertGreater(news[0]["impact_score"], 0)
        self.assertIn("利多油价", news[0]["summary"])
        self.assertTrue(news[0]["url"].startswith("https://www.eia.gov/"))


if __name__ == "__main__":
    unittest.main()
