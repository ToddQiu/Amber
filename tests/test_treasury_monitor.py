from datetime import datetime, timedelta, timezone
from http.client import IncompleteRead
import unittest
from unittest.mock import Mock, patch

from quant_news_monitor.asset_monitor import (
    CrossAssetMonitor, _build_probabilities, _fetch_treasury_market_data,
    _news_direction, _serialize_market_data, build_asset_outlooks,
)

TRADING_TIME = datetime(2026, 11, 30, 16, tzinfo=timezone.utc)


def eastmoney_yield():
    return {"code": "US5Y", "market": 171, "name": "美国5年期国债收益率", "decimal": 4,
            "status": 1, "preClose": 4.866, "time": int(TRADING_TIME.timestamp()) - 35,
            "trends": ["2026-11-30 23:59,4.8400,4.8430,4.8440,4.8400,0,0,0",
                       "2026-12-01 00:00,4.8430,4.8460,4.8490,4.8420,0,0,0"]}


def yield_payload():
    now = int(TRADING_TIME.timestamp()) // 300 * 300
    stamps = [now - 900 - (299 - index) * 300 for index in range(300)]
    return {"chart": {"result": [{
        "meta": {"symbol": "^FVX", "instrumentType": "INDEX", "currency": "USD",
                 "shortName": "Treasury Yield 5 Years", "regularMarketPrice": 4.614,
                 "previousClose": 4.573, "chartPreviousClose": 4.1,
                 "regularMarketTime": stamps[-1],
                 "currentTradingPeriod": {"regular": {"start": now - 3600, "end": now + 3600}}},
        "timestamp": stamps,
        "indicators": {"quote": [{"open": [4.614] * 300, "high": [4.62] * 300,
                                  "low": [4.60] * 300, "close": [4.614] * 300}]},
    }]}}


class TreasuryMonitorTests(unittest.TestCase):
    def setUp(self):
        for module in ("asset_monitor", "asset_quotes", "asset_signals"):
            self.enterContext(patch(f"quant_news_monitor.{module}.utc_now", return_value=TRADING_TIME))

    def fetch(self, raw=None):
        with patch("quant_news_monitor.asset_quotes._read_json", return_value=raw or yield_payload()):
            return _fetch_treasury_market_data(1)

    def test_independent_yield_reference_survives_chart_failure_without_becoming_live(self):
        monitor = CrossAssetMonitor("config.json", system_notifications_enabled=False)
        stamp = int(TRADING_TIME.timestamp()) - 35
        raw = {"rc": 0, "data": eastmoney_yield()}
        with patch("quant_news_monitor.asset_monitor._cnbc_live_asset", side_effect=TimeoutError), \
                patch("quant_news_monitor.asset_quotes._read_json", return_value=raw) as read:
            monitor._refresh_slow_background("US5Y", Mock(side_effect=TimeoutError("chart")))
        self.assertIn("push2his.eastmoney.com/api/qt/stock/trends2/get?secid=171.US5Y", read.call_args.args[0])
        result = monitor.snapshot()
        self.assertNotIn("US5Y", result["current_quotes"])
        self.assertFalse(result["assets"])
        ref = result["treasury_reference"]
        self.assertEqual(ref["quote_status"], "reference")
        self.assertEqual(ref["price"], 4.846)
        self.assertAlmostEqual(ref["change_bps"], -2)
        self.assertEqual(datetime.fromisoformat(ref["price_time"]).timestamp(), stamp)
        self.assertIn("chart", result["runtime"]["slow_errors"]["US5Y"][0])
        with patch("quant_news_monitor.asset_monitor.utc_now", return_value=TRADING_TIME+timedelta(minutes=31)) as fixed, \
                patch("quant_news_monitor.asset_quotes.utc_now", fixed), patch("quant_news_monitor.asset_signals.utc_now", fixed):
            self.assertIsNone(monitor.snapshot()["treasury_reference"])

    def test_invalid_secondary_quotes_cannot_replace_the_yield(self):
        data = eastmoney_yield()
        now = int(TRADING_TIME.timestamp())
        for override in ({"code": "US10Y"}, {"market": 1}, {"decimal": 0}, {"status": 0},
                         {"name": "美国10年期国债收益率"}, {"preClose": 0}, {"trends": []},
                         {"trends": ["2026-12-01 00:00,4.846,nan"]}, {"trends": ["bad"]},
                         {"trends": ["2026-11-30 23:15,4.846,4.846"]}, {"time": now + 1},
                         {"time": now - 1801, "trends": ["2026-11-30 23:30,4.846,4.846"]}):
            monitor = CrossAssetMonitor("config.json", system_notifications_enabled=False)
            with self.subTest(override), patch("quant_news_monitor.asset_monitor._cnbc_live_asset", return_value=None), \
                    patch("quant_news_monitor.asset_quotes._read_json", return_value={"rc":0,"data":dict(data,**override)}):
                monitor._refresh_slow_background("US5Y", Mock(side_effect=TimeoutError))
                self.assertIsNone(monitor.snapshot()["treasury_reference"])

    def test_streaming_reference_uses_bar_update_time_and_its_own_basis(self):
        now = int(TRADING_TIME.timestamp())
        data = {"exchange":"TVC", "name":"US05Y", "type":"bond", "country_code":"US",
                "close":4.848, "change_abs":-0.014, "update_mode":"streaming",
                "last_bar_update_time":now-15}
        for override in ({}, {"exchange":"OTHER"}, {"name":"US10Y"}, {"last_bar_update_time":now+5},
                         {"close":float("inf")}, {"update_mode":"delayed"}, {"last_bar_update_time":now-1801}):
            monitor = CrossAssetMonitor("config.json", system_notifications_enabled=False)
            with self.subTest(override), patch("quant_news_monitor.asset_monitor._cnbc_live_asset", return_value=None), \
                    patch("quant_news_monitor.asset_quotes._read_json", side_effect=[IncompleteRead(b""), dict(data, **override)]):
                monitor._refresh_slow_background("US5Y", Mock(side_effect=TimeoutError))
                result=monitor.snapshot()
                ref=result["treasury_reference"]
                self.assertNotIn("US5Y",result["current_quotes"])
                if override:
                    self.assertIsNone(ref)
                else:
                    self.assertEqual(ref["price"],4.848)
                    self.assertEqual(ref["change_bps"],-1.4)
                    self.assertEqual(ref["quote_status"],"streaming_reference")
                    self.assertEqual(datetime.fromisoformat(ref["price_time"]).timestamp(),now-15)

    def test_quiet_session_keeps_tradeweb_time_without_claiming_live_or_resurrecting_yesterday(self):
        monitor = CrossAssetMonitor("config.json", system_notifications_enabled=False)
        row = {"symbol":"US5Y", "type":"BOND", "exchange":"Tradeweb", "realTime":"true",
               "curmktstatus":"REG_MKT", "last_time":(TRADING_TIME-timedelta(minutes=35)).isoformat(),
               "last":"4.850%", "previous_day_closing":"4.866%"}
        with patch("quant_news_monitor.public_quotes.cnbc_quote", return_value=row), \
                patch("quant_news_monitor.asset_quotes._read_json", side_effect=TimeoutError):
            monitor._refresh_slow_background("US5Y", Mock(side_effect=TimeoutError))
        snap = monitor.snapshot()
        self.assertNotIn("US5Y", snap["current_quotes"])
        self.assertEqual(snap["treasury_reference"]["quote_status"],"last")
        self.assertEqual(snap["treasury_reference"]["price_time"],row["last_time"])
        with patch("quant_news_monitor.asset_monitor.utc_now", return_value=TRADING_TIME+timedelta(days=1)) as fixed, \
                patch("quant_news_monitor.asset_quotes.utc_now", fixed), patch("quant_news_monitor.asset_signals.utc_now", fixed):
            self.assertIsNone(monitor.snapshot()["treasury_reference"])

    def test_tick_rechecked_before_expiry_and_recovers_without_refetching_history(self):
        monitor = CrossAssetMonitor("config.json", system_notifications_enabled=False)
        monitor._next_slow_at["OIL"] = float("inf")
        data = self.fetch()
        row = {"symbol":"US5Y", "type":"BOND", "exchange":"Tradeweb", "realTime":"true",
               "curmktstatus":"REG_MKT", "last_time":(TRADING_TIME-timedelta(seconds=95)).isoformat(),
               "last":"4.846%", "previous_day_closing":"4.866%"}
        with patch("quant_news_monitor.public_quotes.cnbc_quote", return_value=row), \
                patch("quant_news_monitor.asset_quotes._read_json", side_effect=TimeoutError), \
                patch("quant_news_monitor.asset_monitor._fetch_treasury_market_data", return_value=data) as chart, \
                patch("quant_news_monitor.asset_monitor.time.monotonic", return_value=1000) as clock:
            monitor._start_slow_refreshes_if_due()
            monitor._slow_threads["US5Y"].join(2)
            self.assertLess(monitor._next_slow_at["US5Y"],1025)
            self.assertIn("US5Y",monitor.snapshot()["current_quotes"])
            with patch("quant_news_monitor.asset_monitor.utc_now", return_value=TRADING_TIME+timedelta(seconds=30)) as fixed, \
                patch("quant_news_monitor.asset_quotes.utc_now", fixed), patch("quant_news_monitor.asset_signals.utc_now", fixed):
                clock.return_value = 1030
                monitor._start_slow_refreshes_if_due()
                monitor._slow_threads["US5Y"].join(2)
                stale = monitor.snapshot()
                self.assertNotIn("US5Y",stale["current_quotes"])
                self.assertEqual(stale["treasury_reference"]["quote_status"],"last")
                self.assertEqual(stale["treasury_reference"]["price_time"],row["last_time"])
                row["last_time"] = TRADING_TIME.isoformat()
                clock.return_value = 1055
                monitor._start_slow_refreshes_if_due()
                monitor._slow_threads["US5Y"].join(2)
                self.assertEqual(monitor.snapshot()["current_quotes"]["US5Y"]["price_time"],row["last_time"])
                self.assertEqual(chart.call_count,1)

    def test_primary_is_visible_before_backup_returns_and_older_ticks_never_replace_it(self):
        monitor = CrossAssetMonitor("config.json", system_notifications_enabled=False)
        quote = {"key":"US5Y","price":4.84,"quote_status":"live",
                 "price_time":(TRADING_TIME-timedelta(seconds=80)).isoformat()}
        older = dict(quote,price=4.81,price_time=(TRADING_TIME-timedelta(seconds=98)).isoformat())
        observed = []
        def on_backup(_timeout):
            observed.append(monitor.snapshot()["current_quotes"]["US5Y"]["price"])
        with patch("quant_news_monitor.asset_monitor._cnbc_live_asset",side_effect=[quote,older]), \
                patch("quant_news_monitor.asset_monitor._treasury_reference",side_effect=on_backup):
            monitor._refresh_slow_background("US5Y",None)
            monitor._refresh_slow_background("US5Y",None)
            self.assertEqual(observed,[4.84,4.84])

    def test_yield_is_percentage_and_change_is_basis_points(self):
        data = self.fetch()
        quote = _serialize_market_data(data)
        self.assertEqual(data.key, "US5Y")
        self.assertEqual(data.price, 4.614)
        self.assertEqual(data.currency, "%")
        self.assertEqual(quote["change_bps"], 4.1)
        self.assertIn("年化收益率", quote["unit"])
        self.assertTrue(quote["delayed"])
        self.assertEqual(len(quote["chart"]), 96)

    def test_no_previous_close_does_not_use_five_day_old_chart_baseline(self):
        raw = yield_payload()
        del raw["chart"]["result"][0]["meta"]["previousClose"]
        self.assertIsNone(_serialize_market_data(self.fetch(raw))["change_bps"])

    def test_rising_yields_are_bearish_for_bond_prices(self):
        for title, score in [("5-year Treasury yields rise", -1),
                             ("五年期美债收益率下降", 1),
                             ("Treasury yields fall", 1),
                             ("Treasury yields rise but may fall", 0)]:
            with self.subTest(title=title):
                self.assertEqual(_news_direction(title.casefold(), "US5Y"), score)

    def test_bond_bearish_news_points_to_yield_up_not_bond_up(self):
        data = self.fetch()
        news = [{"asset": "US5Y", "impact_score": -.8, "direction": "bearish",
                 "published_at": TRADING_TIME.isoformat(), "title": "5-year yields rise"}]
        rows = _build_probabilities({"US5Y": data}, news, {})
        self.assertIsNone(rows[0]["up_probability"])
        self.assertGreater(rows[1]["up_probability"], 50)
        self.assertGreater(rows[1]["news_score"], 0)
        outlook = build_asset_outlooks([_serialize_market_data(data)], news, rows)[0]
        self.assertIn("收益率", outlook["forecast"]["text"])
        self.assertEqual(outlook["forecast"]["currency"], "%")
        self.assertIn("expected_move_bps", outlook["forecast"])
        self.assertIn("债券价格", outlook["news_summary"]["text"])

    def test_closed_yield_index_does_not_claim_live_forecast(self):
        raw = yield_payload()
        raw["chart"]["result"][0]["meta"]["currentTradingPeriod"]["regular"]["end"] = 1
        # A missing/invalid session is also ineligible for forecasting.
        data = self.fetch(raw)
        self.assertTrue(all(row["available"] is False for row in _build_probabilities({"US5Y": data}, [], {})))

    def test_four_assets_keep_display_order_without_new_notifications(self):
        monitor = CrossAssetMonitor("config.json", system_notifications_enabled=False)
        monitor._market_data["US5Y"] = self.fetch()
        snapshot = monitor.snapshot()
        self.assertEqual(snapshot["runtime"]["treasury_price_interval_seconds"], 60)
        self.assertFalse(snapshot["assets"][0]["anomaly"]["triggered"])
        monitor.shutdown()
