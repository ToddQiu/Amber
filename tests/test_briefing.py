import copy
import json
import sqlite3
import threading
import time
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from zoneinfo import ZoneInfo

from quant_news_monitor.briefing import (
    BriefingMonitor, closing_quote, focus_signals, relevant_targets,
    review_morning, select_news,
)
from quant_news_monitor.market_sessions import CalendarUnavailable, MARKETS, Session, SessionCalendar


def instant(value):
    return datetime.fromisoformat(value)


class FixtureCalendar:
    """Known ordinary November fixture sessions; production uses exchange calendars."""
    def session(self, market, day):
        if day.weekday() >= 5:
            return None
        zone = ZoneInfo(MARKETS[market]["timezone"])
        opening, closing = {"CN": (9.5, 15), "HK": (9.5, 16), "US": (9.5, 16), "KR": (9, 15.5)}[market]
        def clock(hour):
            return datetime(day.year, day.month, day.day, int(hour), int(hour % 1 * 60), tzinfo=zone).astimezone(timezone.utc)
        return Session(market, day, clock(opening), clock(closing), "test fixture")

    def previous(self, market, day):
        for offset in range(1, 10):
            result = self.session(market, day - timedelta(days=offset))
            if result:
                return result

    def next(self, market, day):
        for offset in range(1, 10):
            result = self.session(market, day + timedelta(days=offset))
            if result:
                return result

    def last_completed(self, market, now):
        day = now.astimezone(ZoneInfo(MARKETS[market]["timezone"])).date()
        session = self.session(market, day)
        return session if session and session.close <= now else self.previous(market, day)


def news(**changes):
    return {"market": "CN", "symbol": "600000.SS", "fingerprint": "sample", "title": "公司发布年度订单公告",
            "event_key": "orders", "source": "交易所公告", "url": "https://example.test/disclosure/1",
            "published_at": "2026-11-08T20:00:00+00:00", "discovered_at": "2026-11-08T20:01:00+00:00",
            "analyzed_at": "2026-11-08T20:02:00+00:00", "evidence_status": "supported", "score": .6,
            "event_type": "order", "analysis_summary": "订单增加，影响取决于履约及利润率", **changes}


def chart(market="CN", symbol="600000.SS", *args, **kwargs):
    return {"symbol": symbol, "currency": "CNY" if market == "CN" else "USD", "source": "fixture",
            "source_url": "https://example.test/history", "source_quote_at": "2026-11-09T21:00:00+00:00",
            "candles": [{"date": "2026-11-04", "close": 100}, {"date": "2026-11-05", "close": 105},
                        {"date": "2026-11-06", "close": 110}, {"date": "2026-11-09", "close": 121}]}


class EvidenceTests(unittest.TestCase):
    def setUp(self):
        self.targets = [{"market": "CN", "symbol": "600000.SS", "name": "样本公司", "role": "holding"}]
        self.start, self.cutoff = instant("2026-11-06T07:00:00+00:00"), instant("2026-11-09T01:00:00+00:00")

    def test_news_cutoff_prevents_future_knowledge_and_keeps_uncertain_as_unknown(self):
        rows = [news(), news(fingerprint="late", event_key="late", discovered_at="2026-11-09T02:00:00+00:00"),
                news(event_key="analysis-late", analyzed_at="2026-11-09T02:00:00+00:00"),
                news(event_key="old", published_at="2026-11-05T20:00:00+00:00"),
                news(event_key="future", published_at="2026-11-09T02:00:00+00:00"),
                news(event_key="missing", discovered_at=None)]
        selected, total = select_news(rows, "CN", self.start, self.cutoff, self.targets)
        self.assertEqual(total, 2)
        self.assertEqual(sorted(row["signal"] for row in selected), ["bullish", "unknown"])
        self.assertEqual(next(row for row in selected if row["signal"] == "unknown")["score"], None)

    def test_release_has_a_specific_reading_without_a_direction_score(self):
        row = news(symbol="KLIC", market="US", title="KLIC Reports Quarterly Results",
                   event_type="earnings", news_summary="Revenue was $120 million.", analyzed_at=None)
        selected, _ = select_news([row], "US", self.start, self.cutoff, [])
        self.assertIn("$120 million", selected[0]["analysis"])
        self.assertIn("KLIC", selected[0]["analysis"])
        self.assertIsNone(selected[0]["score"])
        self.assertEqual(selected[0]["signal"], "unknown")

    def test_foreign_news_never_becomes_local_focus(self):
        selected, total = select_news([news(), news(market="US", symbol="AAPL", event_key="foreign")], "CN", self.start, self.cutoff, self.targets, include_overseas=True)
        self.assertEqual(total, 2)
        foreign = next(row for row in selected if row["background"])
        self.assertEqual(foreign["market"], "US")
        self.assertFalse(foreign["related"])
        self.assertEqual(focus_signals(self.targets, selected)[0]["news_count"], 1)

    def test_event_duplicates_are_not_double_counted(self):
        selected, total = select_news([news(), news(fingerprint="other-source")], "CN", self.start, self.cutoff, self.targets)
        self.assertEqual(total, 1)

    def test_opposing_news_has_no_forced_bullish_or_bearish_direction(self):
        rows, _ = select_news([news(), news(event_key="negative", score=-.8)], "CN", self.start, self.cutoff, self.targets)
        self.assertEqual(focus_signals(self.targets, rows)[0]["signal"], "mixed")

    def test_non_http_source_is_never_a_link(self):
        rows, _ = select_news([news(url="javascript:alert(1)")], "CN", self.start, self.cutoff, self.targets)
        self.assertEqual(rows[0]["url"], "")

    def test_closing_price_uses_exact_session_and_previous_session(self):
        calendar = FixtureCalendar()
        session = calendar.session("CN", date(2026, 11, 9))
        result = closing_quote(self.targets[0], session, calendar.previous("CN", session.date), chart())
        self.assertEqual(result["close"], 121)
        self.assertAlmostEqual(result["change_pct"], 10)
        self.assertEqual(result["status"], "ready")

    def test_missing_session_does_not_substitute_latest_price(self):
        calendar = FixtureCalendar()
        session = calendar.session("CN", date(2026, 11, 10))
        result = closing_quote(self.targets[0], session, calendar.previous("CN", session.date), chart())
        self.assertIsNone(result["close"])
        self.assertEqual(result["status"], "unavailable")

    def test_latest_intraday_bar_is_not_called_a_close(self):
        calendar = FixtureCalendar()
        session = calendar.session("CN", date(2026, 11, 9))
        for clock in (None, "2026-11-09T05:30:00+00:00", "2026-11-09T06:59:59+00:00"):
            payload = chart(); payload["source_quote_at"] = clock
            result = closing_quote(self.targets[0], session, calendar.previous("CN", session.date), payload)
            self.assertIsNone(result["close"])
        payload = chart(); payload["stale"] = True
        self.assertIsNone(closing_quote(self.targets[0], session, calendar.previous("CN", session.date), payload)["close"])

    def test_historical_completed_bar_can_use_later_bar_as_completion_evidence(self):
        calendar = FixtureCalendar()
        session = calendar.session("CN", date(2026, 11, 6))
        payload = chart(); payload.pop("source_quote_at")
        self.assertEqual(closing_quote(self.targets[0], session, calendar.previous("CN", session.date), payload)["status"], "ready")

    def test_morning_review_needs_real_prior_preopen_record_and_exact_close(self):
        morning = {"is_preopen": True, "session_date": "2026-11-09", "focus": [{**self.targets[0], "signal": "bullish"}]}
        quotes = [{**self.targets[0], "status": "ready", "session_date": "2026-11-09", "change_pct": 2}]
        self.assertEqual(review_morning(morning, quotes, "2026-11-09")["matched"], 1)
        self.assertEqual(review_morning({**morning, "is_preopen": False}, quotes, "2026-11-09")["checked"], 0)
        self.assertEqual(review_morning(morning, [{**quotes[0], "session_date": "2026-11-06"}], "2026-11-09")["checked"], 0)


class MonitorTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.path = Path(self.temp.name) / "config.json"
        self.raw = {"analysis": {"mode": "rules"}, "storage": {"database": "data/news.db"}, "portfolio": {"positions": [{"market": "CN", "symbol": "600000.SS", "name": "样本公司"}]},
                    "portfolios": [{"id": "a" * 32, "positions": [{"market": "US", "symbol": "AAPL", "name": "苹果"}]}],
                    "stock_whitelist": [{"market": "HK", "symbol": "0700.HK", "name": "腾讯"}, {"market": "CN", "symbol": "600000.SS", "name": "样本公司"}]}
        self.path.write_text(json.dumps(self.raw), encoding="utf-8")
        self.clock = instant("2026-11-09T01:01:00+00:00")
        self.monitor = BriefingMonitor(self.path, lambda: {"news": [news()], "news_last_scan_at": self.clock.isoformat()}, chart_fetcher=chart,
                                       calendar=FixtureCalendar(), now=lambda: self.clock, market_news_fetcher=lambda market, now: [],
                                       release_fetcher=lambda source: [], session_quote_fetcher=lambda symbol, timeout: {})

    def tearDown(self):
        self.monitor.shutdown()
        deadline = time.monotonic() + 5
        while self.monitor.snapshot()["runtime"]["running"] and time.monotonic() < deadline:
            time.sleep(.01)
        self.temp.cleanup()

    def done(self, job):
        # Cold exchange-calendar initialization can exceed five seconds on CI.
        # Wait for the actual terminal state; no report assertions are relaxed.
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            result = self.monitor.get(job["report_id"])
            if result["status"] not in {"queued", "running"}:
                return result
            time.sleep(.01)
        self.fail("briefing did not finish")

    def test_scope_includes_all_portfolios_and_whitelist_once(self):
        rows = relevant_targets(self.raw)
        self.assertEqual(len(rows), 3)
        self.assertEqual({row["market"] for row in rows}, {"CN", "HK", "US"})
        self.assertTrue(next(row for row in rows if row["market"] == "CN")["in_whitelist"])
        self.assertEqual({row["market"] for row in self.monitor.snapshot()["markets"]}, {"CN", "HK", "US", "KR"})

    def test_index_retries_short_history_for_previous_session_close(self):
        target = {"market": "CN", "symbol": "000001.SS", "role": "index"}
        session = self.monitor.calendar.session("CN", date(2026, 11, 9))
        previous = self.monitor.calendar.previous("CN", session.date)
        periods = []
        def fetch(market, symbol, period, **kwargs):
            periods.append(period)
            payload = chart()
            if period == "3m":
                payload["candles"] = []
            return payload
        self.monitor.chart_fetcher = fetch
        row = self.monitor._quotes([(target, session, previous)])[0]
        self.assertEqual(periods, ["3m", "1m"])
        self.assertEqual(row["session_date"], "2026-11-09")
        self.assertEqual(row["close"], 121)
        self.assertAlmostEqual(row["change_pct"], 10)

    def test_index_reuses_archived_exact_close_and_matching_previous_close(self):
        target = {"market": "CN", "symbol": "000300.SS", "role": "index"}
        session = self.monitor.calendar.session("CN", date(2026, 11, 9))
        previous = self.monitor.calendar.previous("CN", session.date)
        saved = [closing_quote(target, day, self.monitor.calendar.previous("CN", day.date), chart())
                 for day in (session, previous)]
        for row in saved:
            row.update(change_pct=None, previous_close=None, status="partial")
        with self.monitor._db() as db:
            db.execute("INSERT INTO briefing_reports (id,market,kind,session_date,status,created_at,payload) VALUES ('saved','CN','close','2026-11-09','partial',?,?)",
                       (self.clock.isoformat(), json.dumps({"quotes": saved})))
        self.monitor.chart_fetcher = lambda *a, **kw: (_ for _ in ()).throw(RuntimeError("offline"))
        row = self.monitor._quotes([(target, session, previous)])[0]
        self.assertEqual(row["close"], 121)
        self.assertAlmostEqual(row["change_pct"], 10)
        self.assertIn("历史收盘", row["source"])
        self.assertEqual(row["session_date"], "2026-11-09")

    def test_index_older_close_retains_actual_date_and_never_uses_intraday(self):
        target = {"market": "CN", "symbol": "000001.SS", "role": "index"}
        session = self.monitor.calendar.session("CN", date(2026, 11, 9))
        previous = self.monitor.calendar.previous("CN", session.date)
        payload = chart()
        payload["candles"][-1]["partial"] = True
        self.monitor.chart_fetcher = lambda *a, **kw: payload
        row = self.monitor._quotes([(target, session, previous)])[0]
        self.assertEqual(row["close"], 110)
        self.assertEqual(row["session_date"], "2026-11-06")
        self.assertEqual(row["requested_session_date"], "2026-11-09")
        self.assertEqual(row["status"], "partial")
        self.assertAlmostEqual(row["change_pct"], (110 / 105 - 1) * 100)
        payload["stale"] = True
        self.assertIsNone(self.monitor._quotes([(target, session, previous)])[0]["close"])
        target["role"] = "holding"
        payload.pop("stale")
        self.assertIsNone(self.monitor._quotes([(target, session, previous)])[0]["close"])

    def test_reports_freeze_and_survive_restart(self):
        job = self.monitor.trigger("CN", "morning")
        result = self.done(job)
        self.assertEqual(result["status"], "ready")
        self.assertTrue(result["report"]["is_preopen"])
        self.assertEqual({row["market"] for row in result["report"]["quotes"] if row["role"] == "overseas"}, {"US"})
        self.monitor.context_provider = lambda: {"news": []}
        repeated = self.monitor.trigger("CN", "morning")
        self.assertFalse(repeated["accepted"])
        self.assertEqual(self.monitor.get(job["report_id"])["report"], result["report"])
        self.monitor.shutdown()
        self.monitor = BriefingMonitor(self.path, lambda: {}, chart_fetcher=chart, calendar=FixtureCalendar(), now=lambda: self.clock)
        self.assertEqual(self.monitor.get(job["report_id"])["report"], result["report"])

    def test_us_morning_uses_completed_cn_and_hk_sessions(self):
        self.clock = instant("2026-11-09T14:00:00+00:00")
        report = self.done(self.monitor.trigger("US", "morning"))["report"]
        overseas = [row for row in report["quotes"] if row["role"] == "overseas"]
        self.assertEqual({row["market"] for row in overseas}, {"CN", "HK"})
        self.assertTrue(all(row["session_date"] == "2026-11-09" for row in overseas))

    def test_late_morning_is_not_counted_as_prior_forecast(self):
        self.clock = instant("2026-11-09T02:00:00+00:00")
        report = self.done(self.monitor.trigger("CN", "morning"))["report"]
        self.assertTrue(report["late"])
        self.assertFalse(report["is_preopen"])

    def test_next_morning_reviews_previous_frozen_morning_with_exact_close(self):
        self.done(self.monitor.trigger("CN", "morning"))
        self.clock = instant("2026-11-10T01:00:00+00:00")
        review = self.done(self.monitor.trigger("CN", "morning"))["report"]["review"]
        self.assertEqual(review["session_date"], "2026-11-09")
        self.assertEqual(review["checked"], 1)
        self.assertEqual(review["matched"], 1)

    def test_no_close_report_before_close_and_no_backdated_generation(self):
        result = self.done(self.monitor.trigger("CN", "close"))
        self.assertEqual(result["status"], "failed")
        self.assertIn("尚未收盘", result["error"])
        with self.assertRaises(ValueError):
            self.monitor.trigger("CN", "morning", "2026-11-06")

    def test_failed_report_can_be_retried_without_duplicate(self):
        first = self.monitor.trigger("CN", "close")
        self.assertEqual(self.done(first)["status"], "failed")
        self.clock = instant("2026-11-09T07:20:00+00:00")
        retry = self.monitor.trigger("CN", "close")
        self.assertEqual(retry["report_id"], first["report_id"])
        result = self.done(retry)
        self.assertEqual(result["status"], "ready")
        self.assertEqual(len(result["report"]["news"]), 1)  # Overnight catalyst is now in the close-review window.
        self.assertEqual(len(self.monitor.snapshot()["reports"]), 1)

    def test_legacy_failure_does_not_consume_the_global_scheduled_run(self):
        first = self.monitor.trigger("CN", "close")
        self.assertEqual(self.done(first)["status"], "failed")
        self.clock = instant("2026-11-09T10:01:00+00:00")
        with patch.object(self.monitor, "trigger", wraps=self.monitor.trigger) as trigger:
            self.monitor._tick()
            rows = [r for r in self.monitor.snapshot()["reports"] if r["market"] == "GLOBAL"]
            self.assertEqual(len(rows), 1)
            self.done({"report_id": rows[0]["id"]})
            self.monitor._tick()
            self.assertEqual(sum(call.args[:2] == ("GLOBAL", "close") for call in trigger.call_args_list), 1)
        self.assertEqual(self.monitor.get(first["report_id"])["status"], "failed")

    def test_automatic_runs_are_idempotent_and_disabled_setting_persists(self):
        self.clock = instant("2026-11-09T00:31:00+00:00")
        with patch.object(self.monitor, "trigger", wraps=self.monitor.trigger) as trigger:
            self.monitor._tick(); self.monitor._tick()
            cn = [call for call in trigger.call_args_list if call.args[:2] == ("GLOBAL", "morning")]
            self.assertEqual(len(cn), 1)
        for row in self.monitor.snapshot()["reports"]:
            self.done({"report_id": row["id"]})
        self.monitor.update_settings({"enabled": False})
        self.clock = instant("2026-11-09T07:20:00+00:00")
        before = len(self.monitor.snapshot()["reports"])
        self.monitor._tick()
        self.assertEqual(len(self.monitor.snapshot()["reports"]), before)
        with self.assertRaises(ValueError):
            self.monitor.update_settings({"close_minutes_after_close": True})
        self.assertFalse(self.monitor.settings()["enabled"])

    def test_source_failure_produces_partial_report_not_fake_zeros(self):
        def fail(*args, **kwargs):
            raise OSError("source timeout")
        self.monitor.chart_fetcher = fail
        result = self.done(self.monitor.trigger("CN", "morning"))
        self.assertEqual(result["status"], "partial")
        self.assertEqual(result["report"]["coverage"]["quote_available"], 0)
        self.assertTrue(all(row["change_pct"] is None for row in result["report"]["quotes"]))

    def test_missing_calendar_does_not_fall_back_to_weekdays(self):
        with patch.object(self.monitor.calendar, "session", side_effect=CalendarUnavailable("calendar missing")):
            result = self.done(self.monitor.trigger("GLOBAL", "morning"))
        self.assertEqual(result["status"], "partial")
        self.assertEqual(result["report"]["quotes"], [])
        self.assertTrue(all(row["phase"] == "时段待确认" for row in result["report"]["markets"]))

    def test_restart_marks_incomplete_job_failed_and_releases_db_handles(self):
        self.monitor.shutdown()
        with sqlite3.connect(self.monitor.path) as db:
            db.execute("INSERT INTO briefing_reports (id,market,kind,session_date,status,created_at) VALUES ('interrupted','CN','morning','2026-11-09','running','2026-11-09T01:00:00+00:00')")
        db.close()
        self.monitor = BriefingMonitor(self.path, lambda: {}, chart_fetcher=chart, calendar=FixtureCalendar(), now=lambda: self.clock)
        self.assertEqual(self.monitor.get("interrupted")["status"], "failed")
        self.assertTrue(self.monitor.trigger("CN", "morning")["accepted"])
        self.done({"report_id": "interrupted"})


class ExchangeCalendarTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.calendar = SessionCalendar()

    def test_four_exchanges_holidays_dst_and_halfdays(self):
        self.assertIsNone(self.calendar.session("CN", date(2026, 10, 1)))
        self.assertIsNone(self.calendar.session("HK", date(2026, 10, 1)))
        self.assertIsNone(self.calendar.session("US", date(2026, 11, 26)))
        self.assertIsNone(self.calendar.session("KR", date(2026, 12, 31)))
        self.assertEqual(self.calendar.session("US", date(2026, 11, 27)).close.hour, 18)
        self.assertEqual(self.calendar.session("HK", date(2026, 12, 24)).close.hour, 4)
        self.assertEqual(self.calendar.session("US", date(2026, 10, 30)).open.hour, 13)
        self.assertEqual(self.calendar.session("US", date(2026, 11, 2)).open.hour, 14)
        self.assertEqual(self.calendar.session("KR", date(2026, 11, 9)).open.hour, 0)

    def test_shanghai_2027_holidays_and_first_sessions(self):
        for before, after in (("2026-12-31", "2027-01-04"), ("2027-02-04", "2027-02-15"),
                              ("2027-04-02", "2027-04-06"), ("2027-04-30", "2027-05-06"),
                              ("2027-06-08", "2027-06-10"), ("2027-09-14", "2027-09-16"),
                              ("2027-09-30", "2027-10-08")):
            with self.subTest(after=after):
                current = self.calendar.next("CN", date.fromisoformat(before))
                self.assertEqual(current.date.isoformat(), after)
                self.assertEqual(self.calendar.previous("CN", current.date).date.isoformat(), before)
                self.assertEqual((current.open.hour, current.open.minute, current.close.hour), (1, 30, 7))
        self.assertIsNone(self.calendar.session("CN", date(2027, 5, 8)))
        self.assertIsNone(self.calendar.session("CN", date(2027, 10, 9)))

    def test_uncovered_china_year_does_not_run_on_assumed_weekday(self):
        with patch("exchange_calendars.get_calendar", side_effect=ValueError("no schedule")), \
             patch.object(SessionCalendar, "_cache", {}), self.assertRaises(CalendarUnavailable):
            self.calendar.session("CN", date(2028, 1, 5))


if __name__ == "__main__":
    unittest.main()
