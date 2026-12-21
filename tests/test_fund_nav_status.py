import json
import sys
import types
import unittest
from datetime import date, datetime, timedelta, timezone
from unittest.mock import patch

from quant_news_monitor.fund_data import (
    fetch_china_fund_quote,
    fund_nav_is_current,
    fund_nav_status,
)

try:
    from quant_news_monitor.portfolio_alerts import quote_usable
except ImportError:  # partial source mirror without models.py
    _models = types.ModuleType("quant_news_monitor.models")
    _models.iso_utc = lambda value: value.astimezone(timezone.utc).isoformat()
    sys.modules.setdefault("quant_news_monitor.models", _models)
    from quant_news_monitor.portfolio_alerts import quote_usable

CHINA = timezone(timedelta(hours=8))


def china_time(year, month, day, hour=10):
    return datetime(year, month, day, hour, tzinfo=CHINA)


class WeekdayCalendar:
    """CN session stand-in: weekdays are sessions, minus given holidays."""

    def __init__(self, holidays=()):
        self.holidays = set(holidays)

    def _is_session(self, day):
        return day.weekday() < 5 and day not in self.holidays

    def previous(self, market, day):
        cursor = day - timedelta(days=1)
        while not self._is_session(cursor):
            cursor -= timedelta(days=1)
        return types.SimpleNamespace(date=cursor)

    def last_completed(self, market, now):
        today = now.astimezone(CHINA).date()
        if self._is_session(today) and now.astimezone(CHINA).hour >= 15:
            return types.SimpleNamespace(date=today)
        return self.previous(market, today)


class UnavailableCalendar:
    def last_completed(self, market, now):
        raise ValueError("calendar unavailable")

    def previous(self, market, day):
        raise ValueError("calendar unavailable")


class FakeResponse:
    def __init__(self, payload):
        self.raw = json.dumps(payload).encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, traceback):
        return False

    def read(self, limit):
        return self.raw[:limit]


class FundNavStatusTests(unittest.TestCase):
    def test_quote_is_nav_not_live_and_has_no_fabricated_quote_time(self):
        payload = {
            "ErrCode": 0,
            "Data": {
                "LSJZList": [
                    {"FSRQ": "2026-09-04", "DWJZ": "2.9620", "JZZZL": "1.37"},
                    {"FSRQ": "2026-09-03", "DWJZ": "2.9220", "JZZZL": "-0.14"},
                ]
            },
        }
        with patch(
            "quant_news_monitor.fund_data.urllib.request.urlopen",
            return_value=FakeResponse(payload),
        ):
            quote = fetch_china_fund_quote("110022")

        self.assertNotEqual(quote["status"], "live")
        self.assertIn(quote["status"], {"nav", "stale"})
        self.assertIsNone(quote["quote_time"])
        self.assertEqual(quote["nav_date"], "2026-09-04")
        self.assertEqual(quote["nav_stale"], quote["status"] == "stale")

    def test_normal_t_plus_1_and_weekend_nav_is_current(self):
        calendar = WeekdayCalendar()
        # Tuesday morning: Monday's NAV is the expected latest (T+1).
        self.assertTrue(
            fund_nav_is_current("2026-12-21", china_time(2026, 12, 22), calendar=calendar)
        )
        # Tuesday evening before disclosure: Monday's NAV still counts.
        self.assertTrue(
            fund_nav_is_current("2026-12-21", china_time(2026, 12, 22, 20), calendar=calendar)
        )
        # Sunday: Friday's NAV is the expected latest.
        self.assertTrue(
            fund_nav_is_current("2026-12-18", china_time(2026, 12, 20), calendar=calendar)
        )
        self.assertEqual(
            fund_nav_status("2026-12-18", china_time(2026, 12, 20), calendar=calendar),
            "nav",
        )

    def test_long_holiday_nav_is_current_with_calendar(self):
        # Sessions stop after Fri 2026-09-25 and resume Thu 2026-10-08;
        # on the morning of the 8th the 25th NAV is still the latest.
        holidays = {date(2026, 9, 28) + timedelta(days=offset) for offset in range(10)}
        calendar = WeekdayCalendar(holidays)
        self.assertTrue(
            fund_nav_is_current("2026-09-25", china_time(2026, 10, 8), calendar=calendar)
        )

    def test_expired_nav_is_stale(self):
        calendar = WeekdayCalendar()
        # Thursday evening with only last Friday's NAV: three sessions
        # (Mon/Tue/Wed disclosures) are missing beyond the QDII allowance.
        self.assertFalse(
            fund_nav_is_current("2026-12-18", china_time(2026, 12, 24, 20), calendar=calendar)
        )
        self.assertEqual(
            fund_nav_status("2026-12-11", china_time(2026, 12, 22), calendar=calendar),
            "stale",
        )
        self.assertFalse(fund_nav_is_current("", china_time(2026, 12, 22), calendar=calendar))
        self.assertFalse(
            fund_nav_is_current("2026-12-23", china_time(2026, 12, 22), calendar=calendar)
        )

    def test_calendar_fallback_uses_conservative_calendar_days(self):
        calendar = UnavailableCalendar()
        self.assertTrue(
            fund_nav_is_current("2026-12-18", china_time(2026, 12, 20), calendar=calendar)
        )
        self.assertFalse(
            fund_nav_is_current("2026-12-18", china_time(2026, 12, 24, 20), calendar=calendar)
        )

    def test_quote_usable_gates_funds_by_nav_date(self):
        now = china_time(2026, 12, 22)  # Tuesday morning
        fresh = {"price": 2.2, "status": "nav", "nav_date": "2026-12-21", "quote_time": None}
        self.assertTrue(quote_usable(fresh, now, fund=True, market="FUND"))

        expired = {"price": 2.2, "status": "nav", "nav_date": "2026-12-11", "quote_time": None}
        self.assertFalse(quote_usable(expired, now, fund=True, market="FUND"))

        # Legacy snapshots labelled fund NAVs "live" with a fabricated
        # 23:00 quote_time; an expired one must not pass on that label.
        legacy = {
            "price": 2.2,
            "status": "live",
            "nav_date": "2026-12-11",
            "quote_time": "2026-12-11T23:00:00+08:00",
        }
        self.assertFalse(quote_usable(legacy, now, fund=True, market="FUND"))

        stale = {**fresh, "status": "stale"}
        self.assertFalse(quote_usable(stale, now, fund=True, market="FUND"))

        missing_date = {"price": 2.2, "status": "nav", "quote_time": None}
        self.assertFalse(quote_usable(missing_date, now, fund=True, market="FUND"))


class FundDailyPnlGuardTests(unittest.TestCase):
    """build_portfolio_analysis needs modules absent from partial mirrors."""

    def _analysis(self, nav_date, now):
        try:
            from quant_news_monitor.portfolio_monitor import build_portfolio_analysis
        except ImportError as exc:
            self.skipTest(f"portfolio_monitor unavailable in this checkout: {exc}")

        identity = types.ModuleType("quant_news_monitor.security_master")
        identity.cached_identity = lambda market, symbol: None
        identity.preferred_name = lambda market, *names: next(n for n in names if n)
        account = types.ModuleType("quant_news_monitor.portfolio_account")

        def apply_account(result, snapshot, account_info, now=None):
            for row in result["positions"]:
                row["market_value_base"] = row["market_value_cny"]
            result["summary"]["total_market_value_base"] = (
                result["summary"]["total_market_value_cny"] or 0
            )
            result["summary"]["positions_valuation_complete"] = result["summary"][
                "valuation_complete"
            ]
            result["recorded_assets"] = []
            return result

        account.apply_account = apply_account
        position = {
            "market": "FUND",
            "symbol": "110022",
            "name": "测试基金",
            "currency": "CNY",
            "quantity": 100,
            "average_cost": 2.0,
        }
        snapshot = {
            "status": "live",
            "fx_rates": {"CNY": 1.0},
            "errors": [],
            "quotes": [
                {
                    "symbol": "110022",
                    "price": 2.2,
                    "previous_close": 2.1,
                    "change_pct": 4.76,
                    "status": "live",  # legacy label; must be normalized
                    "nav_date": nav_date,
                    "quote_time": f"{nav_date}T23:00:00+08:00",
                    "price_kind": "confirmed_nav",
                    "price_label": "已确认净值",
                    "source": "天天基金",
                }
            ],
        }
        with patch.dict(
            sys.modules,
            {
                "quant_news_monitor.security_master": identity,
                "quant_news_monitor.portfolio_account": account,
            },
        ):
            return build_portfolio_analysis(
                [position], snapshot, [], [], now=now, principal_cny=200
            )

    def test_yesterdays_nav_is_not_daily_pnl_and_not_live(self):
        result = self._analysis("2026-12-21", china_time(2026, 12, 22))
        row = result["positions"][0]
        self.assertEqual(row["quote_status"], "nav")
        self.assertFalse(row["nav_stale"])
        self.assertIsNone(row["quote_time"])
        self.assertIsNone(row["daily_pnl_cny"])
        self.assertIsNone(row["daily_pnl"])
        self.assertEqual(result["summary"]["principal_status"], "available")

    def test_todays_nav_counts_as_daily_pnl(self):
        result = self._analysis("2026-12-22", china_time(2026, 12, 22, 20))
        row = result["positions"][0]
        self.assertEqual(row["quote_status"], "nav")
        self.assertAlmostEqual(row["daily_pnl_cny"], 10.0)

    def test_expired_nav_blocks_principal_return(self):
        result = self._analysis("2026-12-11", china_time(2026, 12, 22))
        row = result["positions"][0]
        self.assertEqual(row["quote_status"], "stale")
        self.assertTrue(row["nav_stale"])
        self.assertIsNone(row["daily_pnl_cny"])
        self.assertEqual(result["summary"]["principal_status"], "unavailable")
        self.assertIsNone(result["summary"]["principal_return_pct"])


if __name__ == "__main__":
    unittest.main()
