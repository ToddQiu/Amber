from datetime import datetime, timezone
import unittest
from unittest.mock import patch

from quant_news_monitor.asset_monitor import (
    CrossAssetMonitor, _build_probabilities, _fetch_treasury_market_data,
    _news_direction, _serialize_market_data, build_asset_outlooks,
)

TRADING_TIME = datetime(2026, 11, 30, 16, tzinfo=timezone.utc)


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
        self.clock = patch("quant_news_monitor.asset_monitor.utc_now", return_value=TRADING_TIME)
        self.clock.start()
        self.addCleanup(self.clock.stop)

    def fetch(self, raw=None):
        with patch("quant_news_monitor.asset_monitor._read_json", return_value=raw or yield_payload()):
            return _fetch_treasury_market_data(1)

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
