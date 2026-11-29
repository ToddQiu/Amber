import io
import json
import unittest
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from quant_news_monitor.adr_monitor import _fetch_yahoo_quote
from quant_news_monitor.asset_monitor import AssetMarketData, _delayed_quote_status
from quant_news_monitor.portfolio_alerts import quote_usable


class QuoteSourceSessionTests(unittest.TestCase):
    def fx(self, now, stamp, *, symbol="HKD=X", currency="HKD", instrument="CURRENCY"):
        payload = {"chart": {"result": [{"meta": {"symbol": symbol, "currency": currency,
            "instrumentType": instrument, "regularMarketPrice": 7.8,
            "regularMarketTime": int(stamp.timestamp())}, "indicators": {"quote": [{}]}}]}}
        with patch("quant_news_monitor.adr_monitor.utc_now", return_value=now), patch(
            "quant_news_monitor.adr_monitor.urllib.request.urlopen",
            return_value=io.BytesIO(json.dumps(payload).encode()),
        ):
            return _fetch_yahoo_quote("HKD=X", 1)

    def test_fx_weekend_reference_is_usable_without_claiming_live(self):
        now = datetime(2026, 11, 29, 16, tzinfo=timezone.utc)
        result = self.fx(now, now - timedelta(hours=1))
        self.assertEqual(result["status"], "closed")
        self.assertTrue(quote_usable(result, now))

    def test_fx_trading_session_rejects_stale_or_future_rates(self):
        now = datetime(2026, 11, 30, 14, tzinfo=timezone.utc)
        for offset, expected in [(-60, "live"), (-1201, "stale"), (61, "stale")]:
            with self.subTest(offset=offset):
                result = self.fx(now, now + timedelta(seconds=offset))
                self.assertEqual(result["status"], expected)
                self.assertEqual(quote_usable(result, now), expected == "live")

    def test_fx_weekend_does_not_rescue_a_previous_week_rate(self):
        now = datetime(2026, 11, 29, 16, tzinfo=timezone.utc)
        self.assertEqual(self.fx(now, now - timedelta(days=8))["status"], "stale")

    def test_fx_identity_requires_currency_instrument_and_quote_currency(self):
        now = datetime(2026, 11, 30, 14, tzinfo=timezone.utc)
        for overrides in [{"currency": "USD"}, {"instrument": "EQUITY"}]:
            with self.subTest(overrides=overrides), self.assertRaises(ValueError):
                self.fx(now, now, **overrides)

    def test_oil_weekend_overrides_yahoo_calendar_day_session(self):
        now = datetime(2026, 11, 29, 16, tzinfo=timezone.utc)
        data = AssetMarketData("OIL", "CL=F", "WTI", "", 83.08, "USD",
            datetime(2026, 11, 27, 19, 44, 59, tzinfo=timezone.utc),
            0, 84, 82, 1, "Yahoo Finance", "", True, (),
            session_start=int(datetime(2026, 11, 29, 5, tzinfo=timezone.utc).timestamp()),
            session_end=int(datetime(2026, 11, 30, 4, 59, tzinfo=timezone.utc).timestamp()))
        with patch("quant_news_monitor.asset_monitor.utc_now", return_value=now):
            self.assertEqual(_delayed_quote_status(data), "closed")
            self.assertEqual(_delayed_quote_status(replace(data, price_time=data.price_time - timedelta(days=7))), "stale")
        # Once Sunday trading restarts, the Friday quote must still be stale.
        with patch("quant_news_monitor.asset_monitor.utc_now", return_value=now + timedelta(hours=8)):
            self.assertEqual(_delayed_quote_status(data), "stale")

    def test_old_treasury_session_cannot_keep_a_quote_closed_indefinitely(self):
        friday = datetime(2026, 11, 27, 21, tzinfo=timezone.utc)
        data = AssetMarketData("US5Y", "^FVX", "US5Y", "", 4.7, "%", friday,
            0, 4.8, 4.6, 1, "Yahoo Finance", "", True, (),
            session_start=int((friday - timedelta(hours=7)).timestamp()), session_end=int(friday.timestamp()))
        with patch("quant_news_monitor.asset_monitor.utc_now", return_value=friday + timedelta(hours=44)):
            self.assertEqual(_delayed_quote_status(data), "closed")
        with patch("quant_news_monitor.asset_monitor.utc_now", return_value=datetime(2026, 11, 30, 16, tzinfo=timezone.utc)):
            self.assertEqual(_delayed_quote_status(data), "stale")
        with patch("quant_news_monitor.asset_monitor.utc_now", return_value=friday + timedelta(days=8)):
            self.assertEqual(_delayed_quote_status(data), "stale")


if __name__ == "__main__":
    unittest.main()
