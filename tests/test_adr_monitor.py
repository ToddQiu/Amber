import unittest
import sys
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from quant_news_monitor.adr_monitor import (
    ADR_SYMBOL,
    FX_SYMBOL,
    LOCAL_SYMBOL,
    HynixAdrMonitor,
    calculate_adr_premium,
)


class HynixAdrMonitorTests(unittest.TestCase):
    def test_premium_rejects_non_finite_prices_and_rates(self):
        for value in (float("nan"), float("inf"), 0, -1):
            with self.subTest(value=value), self.assertRaises(ValueError):
                calculate_adr_premium(1_000_000, 100, value)

    def test_premium_uses_one_tenth_share_per_adr(self) -> None:
        equivalent, premium = calculate_adr_premium(1_000_000, 100, 1_250)
        self.assertEqual(equivalent, 80.0)
        self.assertEqual(premium, 25.0)

    def test_refresh_combines_local_adr_and_fx_quotes(self) -> None:
        prices = {LOCAL_SYMBOL: 1_000_000, ADR_SYMBOL: 100, FX_SYMBOL: 1_250}

        def quote(symbol: str, timeout_seconds: int) -> dict:
            del timeout_seconds
            return {
                "symbol": symbol,
                "price": prices[symbol],
                "quote_time": "2026-08-27T12:00:00+00:00",
            }

        monitor = HynixAdrMonitor(
            now=lambda: datetime(2026, 8, 27, 12, 0, tzinfo=timezone.utc)
        )
        with patch("quant_news_monitor.adr_monitor._fetch_yahoo_quote", side_effect=quote), patch(
            "quant_news_monitor.adr_monitor.fetch_korean_quote", side_effect=quote
        ):
            snapshot = monitor.refresh()

        self.assertTrue(snapshot["available"])
        self.assertEqual(snapshot["adr_symbol"], "SKHY")
        self.assertEqual(snapshot["local_equivalent_usd"], 80.0)
        self.assertEqual(snapshot["premium_pct"], 25.0)
        self.assertEqual(snapshot["direction"], "premium")


if __name__ == "__main__":
    unittest.main()
