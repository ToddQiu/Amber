import unittest
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import patch

from quant_news_monitor.market_sessions import CalendarUnavailable, SessionCalendar, warm_market_calendars
from quant_news_monitor.portfolio_monitor import build_portfolio_analysis


class PortfolioCalendarCacheTests(unittest.TestCase):
    def test_schedules_are_shared_across_consumers_and_separate_by_local_year_and_exchange(self):
        def schedule(name, *, start, end):
            if name == "XSHG":
                raise ValueError("uncovered year")
            return SimpleNamespace(name=name)

        with patch.object(SessionCalendar, "_cache", {}), \
                patch("exchange_calendars.get_calendar", side_effect=schedule) as load:
            warm_market_calendars(datetime.fromisoformat("2026-01-01T02:00:00+00:00"))
            self.assertEqual(load.call_count, 8)
            # New York is still in 2025. Each market preloads its local year and the next.
            for market, year, name in (("US", 2025, "XNYS"), ("HK", 2026, "XHKG"), ("KR", 2026, "XKRX")):
                for warmed in (year, year + 1):
                    self.assertEqual(SessionCalendar()._calendar(market, warmed)[0].name, name)
            self.assertEqual(load.call_count, 8)
            with self.assertRaises(CalendarUnavailable):
                SessionCalendar()._calendar("CN", 2026)
            self.assertEqual(load.call_count, 9)
            SessionCalendar()._calendar("US", 2027)
            self.assertEqual(load.call_count, 10)

    def test_unquoted_position_does_not_wait_for_calendar_even_on_weekend(self):
        position = dict(market="US", symbol="TEST", currency="USD", quantity=10, average_cost=90)
        with patch.object(SessionCalendar, "_calendar", side_effect=AssertionError("unexpected calendar load")):
            result = build_portfolio_analysis([position], {"status": "waiting", "quotes": []}, [], [],
                now=datetime.fromisoformat("2026-11-15T12:00:00+08:00"), account={"base_currency": "CNY"})
        self.assertIsNone(result["positions"][0]["daily_pnl_base"])
        self.assertFalse(result["summary"]["daily_pnl_complete"])
        self.assertEqual(result["summary"]["daily_pnl_periods"], [])
        self.assertIn("缺常规时段报价时间", result["positions"][0]["daily_pnl_note"])

    def test_weekend_closed_trade_still_checks_friday_fx_without_active_positions(self):
        now = datetime.fromisoformat("2026-11-08T07:00:00+00:00")
        close = "2026-11-06T21:00:00+00:00"
        sale = dict(id="sell", market="US", symbol="TEST", action="sell", quantity=10,
                    execution_price=110, gross_amount=1100, cost_amount=900, fee=0,
                    currency="USD", trade_date="2026-11-06", origin="adjust", closed=True,
                    fee_complete=True)
        quote = dict(symbol="TEST", status="closed", quote_time=close, previous_close=100, currency="USD")
        for fx_time, expected in ((close, 700), ("2026-11-05T21:00:00+00:00", None)):
            with self.subTest(fx_time=fx_time):
                snapshot = {"status": "partial", "quotes": [quote], "fx_rates": {"USD": 7},
                            "fx_details": {"USD_CNY": dict(price=7, status="delayed", quote_time=fx_time)}}
                result = build_portfolio_analysis([], snapshot, [], [], now=now,
                    account={"base_currency": "CNY", "trades": [sale]})
                self.assertEqual(result["summary"]["daily_pnl_base"], expected)
                self.assertEqual(result["summary"]["daily_pnl_fx_reference_count"], int(expected is not None))

    def test_fund_valuation_uses_nav_date_in_account_without_quote_time(self):
        now = datetime.fromisoformat("2026-12-22T20:00:00+08:00")
        position = dict(market="FUND", symbol="110022", currency="CNY", quantity=100, average_cost=2)
        for date, current in (("2026-12-22", True), ("2026-12-11", False)):
            with self.subTest(nav_date=date):
                quote = dict(symbol="110022", status="nav", nav_date=date, price=2.2, previous_close=2.1)
                result = build_portfolio_analysis([position], {"status": "live", "quotes": [quote]}, [], [],
                    now=now, account={"base_currency": "CNY"})
                self.assertEqual(result["positions"][0]["valuation_current"], current)
                if current:
                    self.assertAlmostEqual(result["summary"]["daily_pnl_base"], 10)
                else:
                    self.assertIsNone(result["summary"]["daily_pnl_base"])
