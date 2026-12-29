from __future__ import annotations

import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from quant_news_monitor.portfolio_monitor import build_portfolio_analysis  # noqa: E402


ET = ZoneInfo("America/New_York")


def _at(text: str) -> datetime:
    return datetime.fromisoformat(text)


def _fx_snapshot(now: datetime, quotes: list[dict], *, status: str = "partial") -> dict:
    stamp = now.astimezone(timezone.utc).isoformat()
    return {
        "status": status,
        "updated_at": stamp,
        "quotes": quotes,
        "fx_rates": {"CNY": 1.0, "USD": 7.0},
        "fx_details": {
            "USD_CNY": {"price": 7.0, "quote_time": stamp, "source": "Yahoo Finance", "status": "live"},
        },
        "errors": [],
    }


def _us_quote(
    symbol: str,
    *,
    price: float,
    regular_price: float,
    regular_previous_close: float,
    quote_time: datetime,
    regular_quote_time: datetime,
    quote_session: str,
    market_session: str,
    status: str = "stale",
    error: str | None = None,
) -> dict:
    return {
        "symbol": symbol,
        "currency": "USD",
        "price": price,
        "previous_close": regular_price if quote_session in {"pre", "overnight"} else regular_previous_close,
        "regular_price": regular_price,
        "regular_previous_close": regular_previous_close,
        "quote_time": quote_time.astimezone(timezone.utc).isoformat(),
        "regular_quote_time": regular_quote_time.astimezone(timezone.utc).isoformat(),
        "quote_session": quote_session,
        "market_session": market_session,
        "status": status,
        "error": error,
        "source": "Yahoo Finance",
    }


class PortfolioExtendedPnlTests(unittest.TestCase):
    def test_overnight_combines_live_stale_and_post_carryover_relative_to_regular_close(self):
        # Tuesday 00:57 EST (= 13:57 UTC+8): US overnight after Monday 16:00 EST close.
        now = _at("2026-12-29T00:57:00-05:00")
        reg_close = _at("2026-12-28T16:00:00-05:00")
        positions = [
            {"market": "US", "symbol": "NVDA", "name": "Nvidia", "quantity": 10, "average_cost": 100, "currency": "USD"},
            {"market": "US", "symbol": "MS", "name": "Morgan Stanley", "quantity": 20, "average_cost": 100, "currency": "USD"},
            {"market": "US", "symbol": "AIPO", "name": "AIPO ETF", "quantity": 10, "average_cost": 50, "currency": "USD"},
            # Non-US holding must not be mixed into US extended P&L.
            {"market": "CN", "symbol": "600519.SS", "name": "贵州茅台", "quantity": 1, "average_cost": 1500, "currency": "CNY"},
        ]
        quotes = [
            # Live overnight print (<120s): +$2 * 10 = +$20 (+¥140)
            _us_quote("NVDA", price=102.0, regular_price=100.0, regular_previous_close=98.0,
                      quote_time=_at("2026-12-29T00:56:30-05:00"), regular_quote_time=reg_close,
                      quote_session="overnight", market_session="overnight", status="live"),
            # Stale overnight print (11 min old, illiquid): -$1 * 20 = -$20 (-¥140)
            _us_quote("MS", price=99.0, regular_price=100.0, regular_previous_close=101.0,
                      quote_time=_at("2026-12-29T00:46:00-05:00"), regular_quote_time=reg_close,
                      quote_session="overnight", market_session="overnight", status="stale"),
            # Post-market carryover (last extended trade was 19:59 EST, no overnight trade yet): +$1.5 * 10 = +$15 (+¥105)
            _us_quote("AIPO", price=51.5, regular_price=50.0, regular_previous_close=49.0,
                      quote_time=_at("2026-12-28T19:59:54-05:00"), regular_quote_time=reg_close,
                      quote_session="post", market_session="overnight", status="stale"),
            {"symbol": "600519.SS", "currency": "CNY", "price": 1550.0, "previous_close": 1500.0,
             "quote_time": now.astimezone(timezone.utc).isoformat(), "status": "live"},
        ]
        analysis = build_portfolio_analysis(positions, _fx_snapshot(now, quotes), [], [], now=now,
                                            account={"base_currency": "CNY", "cash_mode": "manual", "cash_balances": {"CNY": 0}})
        summary = analysis["summary"]
        self.assertTrue(summary["extended_pnl_active"])
        self.assertEqual(summary["extended_pnl_session"], "overnight")
        self.assertEqual(summary["extended_pnl_us_count"], 3)
        self.assertEqual(summary["extended_pnl_count"], 3)
        self.assertEqual(summary["extended_pnl_traded_count"], 3)
        self.assertTrue(summary["extended_pnl_complete"])
        # Total USD extended delta = +20 - 20 + 15 = +15 USD -> +105 CNY
        # Regular close basis = (10*100 + 20*100 + 10*50) = 3500 USD -> 24500 CNY -> 15/3500 = +0.428571%
        self.assertAlmostEqual(summary["extended_pnl_base"], 105.0, places=6)
        self.assertAlmostEqual(summary["extended_pnl_pct"], 15.0 / 3500.0 * 100.0, places=6)
        self.assertEqual(summary["extended_pnl_sessions"], ["overnight", "post"])
        # Regular daily_pnl remains strictly on Monday regular close cycle, untouched by overnight!
        nvda = next(r for r in analysis["positions"] if r["symbol"] == "NVDA")
        self.assertAlmostEqual(nvda["daily_pnl"], 20.0, places=6)
        self.assertAlmostEqual(nvda["extended_pnl"], 20.0, places=6)
        self.assertAlmostEqual(nvda["extended_pnl_base"], 140.0, places=6)
        self.assertTrue(nvda["extended_pnl_traded"])

    def test_regular_open_hours_disables_premarket_estimate(self):
        # Tuesday 11:00 EST: US regular open session -> NOT premarket.
        now = _at("2026-12-29T11:00:00-05:00")
        positions = [{"market": "US", "symbol": "NVDA", "name": "Nvidia", "quantity": 10, "average_cost": 100, "currency": "USD"}]
        quotes = [
            _us_quote("NVDA", price=105.0, regular_price=105.0, regular_previous_close=100.0,
                      quote_time=_at("2026-12-29T10:59:30-05:00"), regular_quote_time=_at("2026-12-29T10:59:30-05:00"),
                      quote_session="regular", market_session="regular", status="live"),
        ]
        analysis = build_portfolio_analysis(positions, _fx_snapshot(now, quotes, status="live"), [], [], now=now)
        summary = analysis["summary"]
        self.assertFalse(summary["extended_pnl_active"])
        self.assertEqual(summary["extended_pnl_session"], "regular")
        self.assertIsNone(summary["extended_pnl_base"])
        self.assertIsNone(summary["extended_pnl_pct"])

    def test_post_pre_and_weekend_closed_all_count_as_extended_when_trades_exist(self):
        cases = [
            ("post", _at("2026-12-28T17:30:00-05:00"), _at("2026-12-28T16:00:00-05:00"), _at("2026-12-28T17:20:00-05:00"), "post"),
            ("pre", _at("2026-12-29T07:30:00-05:00"), _at("2026-12-28T16:00:00-05:00"), _at("2026-12-29T07:29:00-05:00"), "pre"),
            ("closed", _at("2026-12-26T14:00:00-05:00"), _at("2026-12-24T13:00:00-05:00"), _at("2026-12-24T16:45:00-05:00"), "post"),
        ]
        positions = [{"market": "US", "symbol": "MU", "name": "Micron", "quantity": 5, "average_cost": 100, "currency": "USD"}]
        for expected_session, now, reg_close, quote_time, quote_session in cases:
            with self.subTest(session=expected_session):
                quotes = [
                    _us_quote("MU", price=104.0, regular_price=100.0, regular_previous_close=99.0,
                              quote_time=quote_time, regular_quote_time=reg_close,
                              quote_session=quote_session, market_session=expected_session,
                              status="closed" if expected_session == "closed" else "live"),
                ]
                analysis = build_portfolio_analysis(positions, _fx_snapshot(now, quotes), [], [], now=now)
                summary = analysis["summary"]
                self.assertTrue(summary["extended_pnl_active"])
                self.assertEqual(summary["extended_pnl_session"], expected_session)
                self.assertAlmostEqual(summary["extended_pnl_base"], 5 * 4 * 7.0, places=6)
                self.assertAlmostEqual(summary["extended_pnl_pct"], 4.0, places=6)

    def test_untraded_us_stock_enters_denominator_and_zero_traded_stays_unavailable(self):
        now = _at("2026-12-29T07:00:00-05:00")
        reg_close = _at("2026-12-28T16:00:00-05:00")
        positions = [
            {"market": "US", "symbol": "NVDA", "name": "Nvidia", "quantity": 10, "average_cost": 100, "currency": "USD"},
            {"market": "US", "symbol": "BUG", "name": "BUG ETF", "quantity": 10, "average_cost": 100, "currency": "USD"},
        ]
        # Only NVDA traded pre-market (+2%); BUG has no extended trade yet (still at regular close).
        quotes = [
            _us_quote("NVDA", price=102.0, regular_price=100.0, regular_previous_close=99.0,
                      quote_time=_at("2026-12-29T06:59:00-05:00"), regular_quote_time=reg_close,
                      quote_session="pre", market_session="pre", status="live"),
            _us_quote("BUG", price=100.0, regular_price=100.0, regular_previous_close=99.0,
                      quote_time=reg_close, regular_quote_time=reg_close,
                      quote_session="regular", market_session="pre", status="stale"),
        ]
        analysis = build_portfolio_analysis(positions, _fx_snapshot(now, quotes), [], [], now=now)
        summary = analysis["summary"]
        self.assertEqual(summary["extended_pnl_count"], 2)
        self.assertEqual(summary["extended_pnl_traded_count"], 1)
        self.assertTrue(summary["extended_pnl_complete"])
        self.assertAlmostEqual(summary["extended_pnl_base"], 140.0, places=6)
        # Overall US % = +20 / (1000 + 1000) = +1.00%, NOT +2.00%.
        self.assertAlmostEqual(summary["extended_pnl_pct"], 1.0, places=6)

        # When neither US stock has any extended trade yet, summary shows None (not fabricated 0).
        both_untraded = [
            _us_quote("NVDA", price=100.0, regular_price=100.0, regular_previous_close=99.0,
                      quote_time=reg_close, regular_quote_time=reg_close,
                      quote_session="regular", market_session="pre", status="stale"),
            quotes[1],
        ]
        analysis2 = build_portfolio_analysis(positions, _fx_snapshot(now, both_untraded), [], [], now=now)
        self.assertEqual(analysis2["summary"]["extended_pnl_count"], 2)
        self.assertEqual(analysis2["summary"]["extended_pnl_traded_count"], 0)
        self.assertIsNone(analysis2["summary"]["extended_pnl_base"])

    def test_fetch_error_marks_partial_and_non_us_portfolio_stays_inactive(self):
        now = _at("2026-12-29T07:00:00-05:00")
        reg_close = _at("2026-12-28T16:00:00-05:00")
        positions = [
            {"market": "US", "symbol": "NVDA", "name": "Nvidia", "quantity": 10, "average_cost": 100, "currency": "USD"},
            {"market": "US", "symbol": "MP", "name": "MP Materials", "quantity": 10, "average_cost": 50, "currency": "USD"},
        ]
        quotes = [
            _us_quote("NVDA", price=103.0, regular_price=100.0, regular_previous_close=99.0,
                      quote_time=_at("2026-12-29T06:59:00-05:00"), regular_quote_time=reg_close,
                      quote_session="pre", market_session="pre", status="live"),
            _us_quote("MP", price=50.0, regular_price=50.0, regular_previous_close=49.0,
                      quote_time=_at("2026-12-29T06:59:00-05:00"), regular_quote_time=reg_close,
                      quote_session="pre", market_session="pre", status="error", error="timeout"),
        ]
        analysis = build_portfolio_analysis(positions, _fx_snapshot(now, quotes), [], [], now=now)
        summary = analysis["summary"]
        self.assertFalse(summary["extended_pnl_complete"])
        self.assertEqual(summary["extended_pnl_count"], 1)
        self.assertAlmostEqual(summary["extended_pnl_base"], 210.0, places=6)

        cn_only = [{"market": "CN", "symbol": "600519.SS", "name": "贵州茅台", "quantity": 1, "average_cost": 1500, "currency": "CNY"}]
        cn_snap = _fx_snapshot(now, [{"symbol": "600519.SS", "currency": "CNY", "price": 1550.0, "previous_close": 1500.0,
                                      "quote_time": now.astimezone(timezone.utc).isoformat(), "status": "live"}])
        cn_res = build_portfolio_analysis(cn_only, cn_snap, [], [], now=now)
        self.assertFalse(cn_res["summary"]["extended_pnl_active"])
        self.assertEqual(cn_res["summary"]["extended_pnl_us_count"], 0)
        self.assertIsNone(cn_res["summary"]["extended_pnl_base"])


if __name__ == "__main__":
    unittest.main()
