from __future__ import annotations

import copy
import unittest
from datetime import datetime, timezone
from http import HTTPStatus
from unittest.mock import MagicMock, patch

from quant_news_monitor.korea_stock_monitor import is_korea_trading_session
from quant_news_monitor.market_sessions import CalendarUnavailable, SessionCalendar, warm_market_calendars
from quant_news_monitor.read_snapshot import ReadSnapshot
from quant_news_monitor.webapp import AppState
from quant_news_monitor.webapp_routes import DashboardRoutesMixin


class BackendBugfixRegressionTests(unittest.TestCase):
    def test_bug02_warm_market_calendars_warms_current_and_next_year(self):
        seen = []

        def fake_calendar(self, market, year):
            seen.append((market, year))
            return object()

        with patch.object(SessionCalendar, "_calendar", fake_calendar):
            warm_market_calendars(datetime(2026, 12, 29, 6, 0, tzinfo=timezone.utc))

        for market in ("US", "CN", "HK", "KR"):
            self.assertIn((market, 2026), seen)
            self.assertIn((market, 2027), seen)

    def test_bug02_try_session_is_nonblocking_when_calendar_cold_and_korea_snapshot_falls_back(self):
        cal = SessionCalendar()
        key = ("KR", 2099)
        orig_cache = SessionCalendar._cache.pop(key, None)
        warmed = []
        try:
            with patch.object(SessionCalendar, "_warm_async", side_effect=lambda m, y: warmed.append((m, y))):
                with self.assertRaises(CalendarUnavailable):
                    cal.try_session("KR", datetime(2099, 6, 10, tzinfo=timezone.utc).date())
                # Non-blocking weekday check falls back immediately without blocking on calendar build
                result = is_korea_trading_session(
                    datetime(2099, 6, 10, 3, 0, tzinfo=timezone.utc), allow_blocking=False
                )
            self.assertTrue(result)
            self.assertIn(("KR", 2099), warmed)
        finally:
            if orig_cache is not None:
                SessionCalendar._cache[key] = orig_cache

    def test_bug03_compact_news_strips_clauses_without_mutating_source_and_preserves_kr(self):
        raw = [
            {
                "market": "US",
                "symbol": f"SYM{i}",
                "title": f"News {i}",
                "analysis_metadata": {
                    "evidence_status": "supported",
                    "impact_reason": "solid earnings",
                    "clauses": [{"text": "huge clause payload" * 50}],
                },
            }
            for i in range(60)
        ]
        raw.append(
            {
                "market": "KR",
                "symbol": "005930.KS",
                "title": "Samsung update",
                "analysis_metadata": {"evidence_status": "supported", "clauses": [{"text": "kr"}]},
            }
        )
        snapshot = copy.deepcopy(raw)
        compact = AppState._compact_news_payload(raw, limit=40, keep_markets=("KR",))
        self.assertEqual(raw, snapshot, "cached snapshot must never be mutated")
        self.assertEqual(len(compact), 41)
        self.assertTrue(any(item["market"] == "KR" for item in compact))
        for item in compact:
            self.assertNotIn("clauses", item["analysis_metadata"])
            self.assertEqual(item["analysis_metadata"]["evidence_status"], "supported")

    def test_bug10_read_snapshot_default_wait_timeout_exceeds_poll_interval(self):
        snap = ReadSnapshot(lambda: {})
        self.assertGreaterEqual(snap.wait_timeout, 10)

    def test_bug04_static_assets_return_etag_and_304_on_if_none_match(self):
        def make_handler(headers=None):
            h = DashboardRoutesMixin.__new__(DashboardRoutesMixin)
            h.headers = headers or {}
            h.sent = []
            h.body = bytearray()
            h.send_response = lambda code: h.sent.append(("status", code))
            h.send_header = lambda k, v: h.sent.append((k, v))
            h.end_headers = lambda: h.sent.append(("end", None))
            h.send_error = lambda code: h.sent.append(("error", code))
            h.date_time_string = lambda ts: "Tue, 29 Dec 2026 07:00:00 GMT"
            h.wfile = MagicMock()
            h.wfile.write.side_effect = lambda b: h.body.extend(b)
            return h

        for route in ("/icons.svg", "/briefing_reader.js", "/briefing_reader.css"):
            first = make_handler()
            first._serve_static(route)
            headers = {k: v for k, v in first.sent if k not in {"status", "end", "error"}}
            statuses = [v for k, v in first.sent if k == "status"]
            self.assertEqual(statuses, [HTTPStatus.OK.value], route)
            self.assertEqual(headers["Cache-Control"], "no-cache")
            self.assertIn("ETag", headers)
            self.assertIn("Last-Modified", headers)
            self.assertGreater(len(first.body), 0)

            second = make_handler({"If-None-Match": headers["ETag"]})
            second._serve_static(route)
            self.assertEqual([v for k, v in second.sent if k == "status"], [HTTPStatus.NOT_MODIFIED.value], route)
            self.assertEqual(len(second.body), 0)

    def test_bug07_client_disconnect_is_swallowed_cleanly_in_get_and_post(self):
        for method, dispatch in (("do_GET", "_dispatch_get"), ("do_POST", "_dispatch_post")):
            h = DashboardRoutesMixin.__new__(DashboardRoutesMixin)
            h.close_connection = False
            h._trusted_request = lambda: True
            setattr(h, dispatch, MagicMock(side_effect=BrokenPipeError("client disconnected")))
            getattr(h, method)()
            self.assertTrue(h.close_connection, f"{method} should close cleanly on BrokenPipeError")


if __name__ == "__main__":
    unittest.main()
