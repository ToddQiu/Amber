from __future__ import annotations

import unittest
from datetime import datetime, timedelta
from io import BytesIO
from unittest.mock import patch

from quant_news_monitor.index_references import evaluate_reference, fetch_index_reference


def moment(value):
    return datetime.fromisoformat(value)


def period(start, end):
    return {"start": moment(start).timestamp(), "end": moment(end).timestamp()}


def payload(symbol="SOXX", stamp="2026-11-09T08:30:00-05:00", price=102):
    future = symbol == "NQ=F"
    periods = {"pre": period("2026-11-09T04:00:00-05:00", "2026-11-09T09:30:00-05:00"),
               "regular": period("2026-11-09T09:30:00-05:00", "2026-11-09T16:00:00-05:00"),
               "post": period("2026-11-09T16:00:00-05:00", "2026-11-09T20:00:00-05:00")}
    if future:
        periods = {"regular": period("2026-11-08T18:00:00-05:00", "2026-11-09T17:00:00-05:00")}
    meta = {"symbol": symbol, "instrumentType": "FUTURE" if future else "ETF", "currency": "USD",
            "exchangeTimezoneName": "America/New_York", "regularMarketPrice": price if future else 100,
            "regularMarketTime": moment(stamp if future else "2026-11-06T16:00:01-05:00").timestamp(),
            "previousClose": 95, "chartPreviousClose": 90, "currentTradingPeriod": periods}
    return {"chart": {"result": [{"meta": meta, "timestamp": [moment(stamp).timestamp()],
                                   "indicators": {"quote": [{"close": [price]}]}}]}}


def cfd_payload(**overrides):
    fields = ["0"] * 14
    fields[0], fields[6], fields[7] = "27292.50", "10:30:00", "27085.25"
    fields[12], fields[13] = "2026-11-09", "纳斯达克指数期货"
    for key, value in overrides.items():
        fields[int(key)] = str(value)
    return ('var hq_str_hf_NQ="' + ",".join(fields) + '";').encode("gb18030")


class IndexReferenceTests(unittest.TestCase):
    def fetch(self, data, now):
        symbol = data["chart"]["result"][0]["meta"]["symbol"]
        with patch("quant_news_monitor.index_references._request_json", return_value=data) as request:
            result = fetch_index_reference(symbol, 3, now)
        self.assertIn("interval=1m", request.call_args.args[0])
        self.assertIn("includePrePost=true", request.call_args.args[0])
        return result

    def test_etf_pre_market_uses_actual_bar_and_latest_regular_close(self):
        now = moment("2026-11-09T08:30:30-05:00")
        ref = self.fetch(payload(), now)
        result = evaluate_reference({"session_state": "closed"}, ref, now)
        self.assertTrue(result["active"])
        self.assertEqual((result["symbol"], result["instrument_type"], result["unit"]), ("SOXX", "ETF", "USD"))
        self.assertEqual(result["previous_close"], 100)
        self.assertAlmostEqual(result["change_pct"], 2)
        self.assertEqual(result["session"], "pre")
        self.assertEqual(result["status"], "available")
        self.assertEqual(result["quote_time"], "2026-11-09T13:30:00+00:00")
        self.assertFalse(evaluate_reference({"session_state": "open"}, ref, now)["active"])
        self.assertFalse(evaluate_reference({"session_state": "unknown"}, ref, now)["active"])

    def test_etf_post_market_uses_same_day_regular_close_not_prior_day(self):
        now = moment("2026-11-09T17:30:30-05:00")
        data = payload(stamp="2026-11-09T17:30:00-05:00", price=106)
        data["chart"]["result"][0]["meta"].update(
            regularMarketPrice=104, regularMarketTime=moment("2026-11-09T16:00:01-05:00").timestamp())
        ref = self.fetch(data, now)
        self.assertEqual(ref["previous_close"], 104)
        self.assertAlmostEqual(ref["change_pct"], (106 / 104 - 1) * 100)
        self.assertTrue(evaluate_reference({"session_state": "closed"}, ref, now)["active"])

    def test_old_extended_bar_and_current_regular_only_do_not_claim_active_reference(self):
        now = moment("2026-11-09T08:35:00-05:00")
        ref = self.fetch(payload(), now)
        result = evaluate_reference({"session_state": "closed"}, ref, now)
        self.assertEqual(result["status"], "stale")
        self.assertFalse(result["active"])
        regular = payload(stamp="2026-11-09T16:00:00-05:00")
        regular["chart"]["result"][0]["timestamp"] = []
        result = self.fetch(regular, moment("2026-11-09T17:00:00-05:00"))
        self.assertFalse(evaluate_reference({"session_state": "closed"}, result, moment("2026-11-09T17:00:00-05:00"))["active"])

    def test_etf_closed_weekend_does_not_offer_twenty_four_hour_quotes(self):
        now = moment("2026-11-15T08:00:00-05:00")
        result = evaluate_reference({"session_state": "closed"}, self.fetch(payload(), now), now)
        self.assertEqual(result["status"], "closed")
        self.assertFalse(result["active"])

    def test_delayed_future_overnight_is_not_active_but_preserves_quote_and_baseline(self):
        now = moment("2026-11-08T21:30:30-05:00")
        ref = self.fetch(payload("NQ=F", "2026-11-08T21:20:00-05:00"), now)
        result = evaluate_reference({"session_state": "closed"}, ref, now)
        self.assertFalse(result["active"])
        self.assertEqual((result["instrument_type"], result["unit"], result["session"]), ("FUTURE", "points", "overnight"))
        self.assertEqual((result["status"], result["delay_seconds"], result["quote_age_seconds"]), ("delayed", 600, 630))
        self.assertEqual(result["previous_close"], 95)
        self.assertNotIn("结算", result["baseline_label"])
        self.assertFalse(evaluate_reference({"session_state": "closed"}, ref, now + timedelta(minutes=2))["active"])

    def test_future_maintenance_and_weekend_override_broad_provider_periods(self):
        for value in ("2026-11-09T17:30:00-05:00", "2026-11-14T12:00:00-05:00"):
            now = moment(value)
            data = payload("NQ=F", value)
            data["chart"]["result"][0]["meta"]["currentTradingPeriod"]["regular"] = {
                "start": now.timestamp() - 3600, "end": now.timestamp() + 3600}
            ref = self.fetch(data, now)
            result = evaluate_reference({"session_state": "closed"}, ref, now)
            self.assertFalse(result["active"])
            self.assertEqual(result["status"], "closed")

    def test_identity_future_time_and_missing_timestamp_rejected(self):
        now = moment("2026-11-09T08:30:30-05:00")
        for field, bad in (("symbol", "SMH"), ("instrumentType", "EQUITY"), ("currency", "CNY")):
            data = payload()
            data["chart"]["result"][0]["meta"][field] = bad
            with self.subTest(field=field), patch("quant_news_monitor.index_references._request_json", return_value=data):
                with self.assertRaises(ValueError):
                    fetch_index_reference("SOXX", 3, now)
        data = payload("NQ=F", "2026-11-09T08:40:00-05:00")
        with patch("quant_news_monitor.index_references._request_json", return_value=data):
            with self.assertRaises(ValueError):
                fetch_index_reference("NQ=F", 3, now)

    def test_error_does_not_activate_retained_reference(self):
        now = moment("2026-11-09T08:30:30-05:00")
        ref = self.fetch(payload(), now)
        ref["error"] = "offline"
        result = evaluate_reference({"session_state": "closed"}, ref, now)
        self.assertFalse(result["active"])
        self.assertEqual(result["status"], "stale")
        self.assertEqual(result["price"], 102)
        self.assertTrue(result["cached"])


class IndexCfdReferenceTests(unittest.TestCase):
    now = moment("2026-11-09T10:30:10+08:00")

    def fetch(self, raw=None, now=None):
        with patch("quant_news_monitor.index_references.urlopen", return_value=BytesIO(raw or cfd_payload())) as request, \
                patch("quant_news_monitor.index_references._request_json") as yahoo, \
                patch("quant_news_monitor.index_references.time.monotonic", return_value=100):
            result = fetch_index_reference("NQ.CFD", 3, now or self.now)
        yahoo.assert_not_called()
        self.assertEqual(request.call_args.args[0].full_url, "https://hq.sinajs.cn/list=hf_NQ")
        self.assertEqual(request.call_args.args[0].get_header("Referer"), "https://finance.sina.com.cn/")
        self.assertLessEqual(request.call_args.kwargs["timeout"], 5)
        return result

    def test_free_sina_cfd_has_distinct_identity_source_time_and_own_baseline(self):
        ref = self.fetch()
        result = evaluate_reference({"session_state": "closed"}, ref, self.now)
        self.assertEqual((result["symbol"], result["instrument_type"], result["unit"]), ("NQ.CFD", "CFD", "points"))
        self.assertEqual(result["source"], "新浪财经")
        self.assertEqual(result["source_url"], "https://finance.sina.com.cn/futures/quotes/NQ.shtml")
        self.assertEqual(result["timezone"], "Asia/Shanghai")
        self.assertEqual(result["quote_time"], "2026-11-09T02:30:00+00:00")
        self.assertEqual(result["quote_age_seconds"], 10)
        self.assertEqual(result["previous_close"], 27085.25)
        self.assertAlmostEqual(result["change_pct"], (27292.5 / 27085.25 - 1) * 100)
        self.assertEqual(result["baseline_label"], "较来源前收盘")
        self.assertEqual((result["session"], result["market_session"]), ("reference", "reference"))
        self.assertEqual((result["delay_status"], result["delay_seconds"], result["status"]), ("unknown", None, "available"))
        self.assertTrue(result["active"])
        self.assertFalse(result["cached"])

    def test_cfd_at_thirty_seconds_stops_being_active_without_retimestamping(self):
        ref = self.fetch()
        for seconds, active in ((29, True), (30, False)):
            result = evaluate_reference({"session_state": "closed"}, ref, self.now + timedelta(seconds=seconds - 10))
            self.assertEqual(result["active"], active)
            self.assertEqual(result["status"], "available" if active else "stale")
            self.assertEqual(result["quote_time"], ref["quote_time"])
        self.assertFalse(evaluate_reference({"session_state": "open"}, ref, self.now)["active"])

    def test_cfd_rejects_wrong_envelope_bad_numbers_subject_and_future_timestamp(self):
        invalid = [cfd_payload().replace(b"hf_NQ", b"hf_CL"), b'var hq_str_hf_NQ="1,2,3";',
                   cfd_payload(**{"0": "NaN"}), cfd_payload(**{"0": "inf"}),
                   cfd_payload(**{"0": "0"}), cfd_payload(**{"0": "-1"}),
                   cfd_payload(**{"13": "道琼斯指数期货"}), cfd_payload(**{"12": "2026-13-09"}),
                   cfd_payload(**{"6": "10:31:00"})]
        for raw in invalid:
            with self.subTest(raw=raw[:40]), self.assertRaises(ValueError):
                self.fetch(raw)

    def test_cfd_maintenance_and_weekend_close_even_with_fresh_source_time(self):
        for value in ("2026-11-10T06:30:00+08:00", "2026-11-14T12:00:00+08:00"):
            now = moment(value)
            ref = self.fetch(cfd_payload(**{"12": now.strftime("%Y-%m-%d"), "6": now.strftime("%H:%M:%S")}), now)
            result = evaluate_reference({"session_state": "closed"}, ref, now)
            self.assertFalse(result["active"])
            self.assertEqual(result["status"], "closed")

    def test_cfd_failure_keeps_reference_timestamp_but_does_not_activate(self):
        ref = self.fetch()
        ref["error"] = "offline"
        result = evaluate_reference({"session_state": "closed"}, ref, self.now)
        self.assertFalse(result["active"])
        self.assertTrue(result["cached"])
        self.assertEqual(result["quote_time"], "2026-11-09T02:30:00+00:00")

    def test_cfd_missing_previous_close_does_not_invent_change(self):
        ref = self.fetch(cfd_payload(**{"7": "0"}))
        self.assertIsNone(ref["previous_close"])
        self.assertIsNone(ref["change_pct"])
        self.assertIsNone(ref["change"])

    def test_cfd_new_quote_during_request_uses_completion_time_for_future_check(self):
        raw = cfd_payload(**{"6": "10:30:14"})
        with patch("quant_news_monitor.index_references.urlopen", return_value=BytesIO(raw)), \
                patch("quant_news_monitor.index_references.time.monotonic", side_effect=[100, 105]):
            ref = fetch_index_reference("NQ.CFD", 5, self.now)
        self.assertEqual(ref["quote_time"], "2026-11-09T02:30:14+00:00")
        self.assertEqual(ref["fetched_at"], "2026-11-09T02:30:15+00:00")
        self.assertEqual(ref["quote_age_seconds"], 1)


if __name__ == "__main__":
    unittest.main()
