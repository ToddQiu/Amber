from __future__ import annotations

import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from quant_news_monitor.korea_stock_monitor import (
    KoreaStockMonitor,
    is_korea_trading_session,
)


class KoreaStockMonitorTests(unittest.TestCase):
    def test_old_or_missing_quote_time_is_not_live_during_session(self):
        now = datetime(2026, 9, 4, 1, 0, tzinfo=timezone.utc)
        for timestamp in ("2026-09-04T00:30:00+00:00", None, "invalid", "2026-09-04T01:00:00"):
            monitor = KoreaStockMonitor(now=lambda: now)
            with self.subTest(timestamp=timestamp), patch("quant_news_monitor.korea_stock_monitor.fetch_korean_quote", return_value={"price": 100, "quote_time": timestamp}):
                result = monitor.refresh()
            self.assertEqual(result["status"], "partial")
            self.assertTrue(all(q["status"] == "stale" for q in result["quotes"]))

    def test_snapshot_rechecks_clock_without_waiting_for_next_refresh(self):
        now = datetime(2026, 9, 4, 1, 0, tzinfo=timezone.utc)
        monitor = KoreaStockMonitor(now=lambda: now)
        with patch("quant_news_monitor.korea_stock_monitor.fetch_korean_quote", return_value={"price": 100, "quote_time": now.isoformat()}):
            monitor.refresh()
        now += timedelta(minutes=3)
        self.assertEqual(monitor.snapshot()["status"], "partial")
        now += timedelta(hours=10)
        self.assertEqual(monitor.snapshot()["status"], "closed")
        self.assertFalse(monitor.snapshot()["market_open"])

    def test_trading_session_uses_seoul_market_hours(self) -> None:
        self.assertTrue(is_korea_trading_session(datetime(2026, 9, 4, 10, 59, tzinfo=timezone.utc)))
        self.assertTrue(
            is_korea_trading_session(
                datetime(2026, 9, 4, 1, 0, tzinfo=timezone.utc)
            )
        )
        self.assertFalse(
            is_korea_trading_session(
                datetime(2026, 9, 4, 11, 0, tzinfo=timezone.utc)
            )
        )
        self.assertFalse(
            is_korea_trading_session(
                datetime(2026, 9, 5, 1, 0, tzinfo=timezone.utc)
            )
        )

    def test_refresh_returns_both_korean_stock_quotes(self) -> None:
        def quote(symbol: str, timeout_seconds: int) -> dict:
            del timeout_seconds
            price = 82_000.0 if symbol == "005930.KS" else 174_500.0
            return {
                "symbol": symbol,
                "price": price,
                "currency": "KRW",
                "quote_time": "2026-09-04T01:00:00+00:00",
                "previous_close": price - 1_000,
                "change_pct": 1.2,
                "day_high": price + 500,
                "day_low": price - 500,
                "chart": [[1, price - 100], [2, price]],
            }

        monitor = KoreaStockMonitor(
            now=lambda: datetime(2026, 9, 4, 1, 0, tzinfo=timezone.utc)
        )
        with patch(
            "quant_news_monitor.korea_stock_monitor.fetch_korean_quote",
            side_effect=quote,
        ):
            snapshot = monitor.refresh()

        self.assertEqual(snapshot["status"], "live")
        self.assertTrue(snapshot["market_open"])
        self.assertEqual(
            [item["symbol"] for item in snapshot["quotes"]],
            ["005930.KS", "000660.KS"],
        )
        self.assertEqual(snapshot["quotes"][0]["price"], 82_000.0)

    def test_after_hours_refresh_is_marked_closed(self) -> None:
        monitor = KoreaStockMonitor(
            now=lambda: datetime(2026, 9, 4, 11, 0, tzinfo=timezone.utc)
        )
        with patch(
            "quant_news_monitor.korea_stock_monitor.fetch_korean_quote",
            return_value={
                "symbol": "005930.KS",
                "price": 82_000.0,
                "currency": "KRW",
                "quote_time": "2026-09-04T06:30:00+00:00",
                "change_pct": 0.5,
                "day_high": 82_500.0,
                "day_low": 81_000.0,
                "chart": [[1, 81_500.0], [2, 82_000.0]],
            },
        ):
            snapshot = monitor.refresh()

        self.assertEqual(snapshot["status"], "closed")
        self.assertFalse(snapshot["market_open"])


if __name__ == "__main__":
    unittest.main()
