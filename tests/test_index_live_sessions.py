import copy
import io
import json
import unittest
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlsplit
from unittest.mock import patch

from quant_news_monitor.index_monitor import INDEX_CATALOG, INDEX_DEFINITIONS, IndexMonitor, _fetch_index_quote
from quant_news_monitor.portfolio_chart import ChartDataUnavailable, fetch_portfolio_chart, _fetch_naver_chart


def naver_quote():
    return {"datas": [{"itemCode": "KOSPI", "symbolCode": "KOSPI", "closePriceRaw": "5931.67",
                      "compareToPreviousClosePriceRaw": "-80.77", "fluctuationsRatioRaw": "-1.34",
                      "highPriceRaw": "6100.11", "lowPriceRaw": "5817.92", "marketStatus": "OPEN",
                      "localTradedAt": "2026-10-29T13:03:12+08:00",
                      "stockExchangeType": {"delayTime": 0, "zoneId": "Asia/Seoul", "nationCode": "KOR"}}]}


def naver_minutes():
    return {"code": "KOSPI", "periodType": "day", "lastClosePrice": 6012.44, "priceInfos": [
        {"localDateTime": "20261029090000", "currentPrice": 6020.35, "openPrice": 6017.22,
         "highPrice": 6023.85, "lowPrice": 6017.22, "accumulatedTradingVolume": 3386},
        {"localDateTime": "20261029140300", "currentPrice": 5930.52, "openPrice": 5930.52,
         "highPrice": 5931, "lowPrice": 5930, "accumulatedTradingVolume": 226203}]}


class IndexLiveSessionTests(unittest.TestCase):
    def setUp(self):
        patcher = patch("quant_news_monitor.index_monitor.IndexMonitor._refresh_references")
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_us_index_selects_last_regular_session_even_when_one_day_has_only_nulls(self):
        history = {"chart": {"result": [{"meta": {"symbol": "^SOX", "instrumentType": "INDEX",
                    "dataGranularity": "1m", "exchangeTimezoneName": "America/New_York"},
                    "timestamp": [1792699200, 1792762200, 1792785600],
                    "indicators": {"quote": [{"open": [99, 109, 110], "high": [101, 111, 112],
                                               "low": [98, 108, 109], "close": [100, 110, 111], "volume": [1, 2, 3]}]}}]}}
        def request(url, **kwargs):
            if "finance/chart/" not in url:
                raise ChartDataUnavailable("fixture: no fallback")
            if parse_qs(urlsplit(url).query)["range"] == ["5d"]:
                return history
            empty = copy.deepcopy(history)
            empty["chart"]["result"][0]["indicators"]["quote"][0]["close"] = [None] * 3
            return empty
        with patch("quant_news_monitor.portfolio_chart._request_json", side_effect=request):
            result = fetch_portfolio_chart("US", "^SOX", mode="intraday")
        self.assertEqual([c["close"] for c in result["candles"]], [110, 111])
        self.assertEqual(result["session_date"], "2026-10-23")
        self.assertEqual(result["stats"]["previous_close"], 100)
        history["chart"]["result"][0]["meta"].update(previousClose=100.5, chartPreviousClose=98,
                                                    regularMarketTime=1792785600)
        with patch("quant_news_monitor.portfolio_chart._request_json", side_effect=request):
            confirmed = fetch_portfolio_chart("US", "^SOX", mode="intraday")
        self.assertEqual(confirmed["stats"]["previous_close"], 100.5)

    def test_kospi_quote_uses_zero_delay_source_and_original_timestamp(self):
        with patch("quant_news_monitor.index_monitor._request_json", return_value=naver_quote()) as request:
            result = _fetch_index_quote(INDEX_DEFINITIONS[1], 3)
        self.assertIn("polling.finance.naver.com", request.call_args.args[0])
        self.assertEqual(result["source"], "Naver Finance")
        self.assertEqual(result["delay_seconds"], 0)
        self.assertEqual(result["price"], 5931.67)
        self.assertAlmostEqual(result["previous_close"], 6012.44)
        self.assertEqual(result["quote_time"], "2026-10-29T05:03:12+00:00")

    def test_kospi_minute_chart_uses_index_endpoint_with_real_ohlc(self):
        with patch("quant_news_monitor.portfolio_chart._request_json", return_value=naver_minutes()) as request:
            result = _fetch_naver_chart("KR", "^KS11", "1d", "intraday", 3)
        self.assertIn("/chart/domestic/index/KOSPI", request.call_args.args[0])
        self.assertEqual(result["candles"][-1]["close"], 5930.52)
        self.assertEqual(result["candles"][-1]["datetime"], "2026-10-29T05:03:00+00:00")
        self.assertIn("/domestic/index/KOSPI", result["source_url"])
        self.assertEqual(result["stats"]["previous_close"], 6012.44)

    def test_kospi_polling_outage_uses_same_index_minute_during_session(self):
        now = datetime(2026, 10, 29, 5, 3, 12, tzinfo=timezone.utc)
        with patch("quant_news_monitor.index_monitor.utc_now", return_value=now), \
                patch("quant_news_monitor.index_monitor._request_json", side_effect=ChartDataUnavailable("offline")), \
                patch("quant_news_monitor.portfolio_chart._request_json", return_value=naver_minutes()), \
                patch("urllib.request.urlopen", side_effect=AssertionError("unexpected daily request")):
            result = _fetch_index_quote(INDEX_DEFINITIONS[1], 3)
        self.assertEqual(result["quote_time"], "2026-10-29T05:03:00+00:00")
        self.assertEqual(result["price"], 5930.52)
        self.assertEqual(result["previous_close"], 6012.44)
        self.assertEqual(result["delay_status"], "delayed")
        self.assertIsNone(result["delay_seconds"])
        self.assertIn("分时", result["source_note"])

    def test_kospi_daily_fallback_skips_unfinished_day_and_rejects_wrong_minute_identity(self):
        now = datetime(2026, 10, 29, 5, 3, 12, tzinfo=timezone.utc)
        rows = [{"localDate": "20261028", "closePrice": 6012.44},
                {"localDate": "20261029", "closePrice": 5930.52}]
        with patch("quant_news_monitor.index_monitor.utc_now", return_value=now), \
                patch("quant_news_monitor.index_monitor._request_json", side_effect=OSError("offline")), \
                patch("quant_news_monitor.portfolio_chart._request_json", return_value=dict(naver_minutes(), code="KOSDAQ")), \
                patch("urllib.request.urlopen", side_effect=lambda *a, **kw: io.BytesIO(json.dumps(rows).encode())):
            result = _fetch_index_quote(INDEX_DEFINITIONS[1], 3)
            self.assertEqual(result["quote_time"], "2026-10-28T06:30:00+00:00")
            self.assertEqual(result["price"], 6012.44)
            self.assertIsNone(result["previous_close"])
            rows.pop(0)
            with self.assertRaises(ValueError):
                _fetch_index_quote(INDEX_DEFINITIONS[1], 3)

    def test_cnbc_date_only_index_uses_early_close_and_never_becomes_live(self):
        quote = {"symbol": ".IXIC", "type": "INDEX", "currencyCode": "USD",
                 "last_time": "2026-12-24", "last": "25,187.151", "previous_day_closing": "25,187.151"}
        with patch("quant_news_monitor.index_monitor._request_json", side_effect=OSError("offline")), \
                patch("quant_news_monitor.public_quotes.cnbc_quote", return_value=quote):
            for now in [datetime(2026, 12, 24, 18, 0, 30, tzinfo=timezone.utc),
                        datetime(2026, 12, 25, 16, 0, tzinfo=timezone.utc),
                        datetime(2026, 12, 28, 5, 0, tzinfo=timezone.utc)]:
                with self.subTest(now=now), patch("quant_news_monitor.index_monitor.utc_now", return_value=now):
                    row = _fetch_index_quote(INDEX_DEFINITIONS[4], 3)
                    self.assertEqual(row["quote_time"], "2026-12-24T18:00:00+00:00")
                    self.assertEqual(row["delay_status"], "delayed")
                    self.assertIsNone(row["delay_seconds"])
                    self.assertIsNone(row["change_pct"])
                    self.assertEqual(row["price"], 25187.151)
                    self.assertIn("XNYS", row["source_note"])

    def test_cnbc_date_only_index_rejects_unconfirmed_or_old_close(self):
        quote = {"symbol": ".IXIC", "type": "INDEX", "currencyCode": "USD", "last": "25,187.151"}
        with patch("quant_news_monitor.index_monitor._request_json", side_effect=OSError("offline")), \
                patch("quant_news_monitor.public_quotes.cnbc_quote", return_value=quote):
            for day, hour in [("2026-12-25", 5), ("2026-12-23", 5), ("2026-12-28", 5),
                              ("2026-12-24T12:34:56", 5), ("2026-12-24", 16)]:
                now = datetime(2026, 12, 28, hour, tzinfo=timezone.utc)
                quote["last_time"] = day
                with self.subTest(day=day), patch("quant_news_monitor.index_monitor.utc_now", return_value=now), \
                        self.assertRaises(ValueError):
                    _fetch_index_quote(INDEX_DEFINITIONS[4], 3)

    def test_kospi_primary_route_never_substitutes_delayed_yahoo(self):
        with patch("quant_news_monitor.portfolio_chart._request_json", side_effect=ChartDataUnavailable("offline")) as request:
            with self.assertRaises(ChartDataUnavailable):
                fetch_portfolio_chart("KR", "^KS11", mode="intraday")
        self.assertEqual(request.call_count, 1)
        self.assertIn("/index/KOSPI", request.call_args.args[0])

    def test_kospi_rejects_wrong_identity_bad_price_and_naive_timestamp(self):
        for key, bad in (("itemCode", "KOSDAQ"), ("symbolCode", "005930"), ("closePriceRaw", "NaN"),
                         ("closePriceRaw", 0), ("localTradedAt", "2026-10-29T13:03:12")):
            data = naver_quote()
            data["datas"][0][key] = bad
            with self.subTest(key=key), patch("quant_news_monitor.index_monitor._request_json", return_value=data):
                with self.assertRaises(ValueError):
                    _fetch_index_quote(INDEX_DEFINITIONS[1], 3)

    def test_kospi_stops_claiming_realtime_when_quote_ages_or_source_declares_delay(self):
        now = datetime(2026, 10, 29, 5, 3, 12, tzinfo=timezone.utc)
        monitor = IndexMonitor(now=lambda: now)
        monitor.configure(["kospi"])
        with patch("quant_news_monitor.index_monitor._request_json", return_value=naver_quote()):
            self.assertEqual(monitor.refresh()["quotes"][0]["status"], "live")
        now += timedelta(seconds=31)
        self.assertEqual(monitor.snapshot()["quotes"][0]["status"], "stale")
        data = naver_quote()
        data["datas"][0]["stockExchangeType"]["delayTime"] = 20
        with patch("quant_news_monitor.index_monitor._request_json", return_value=data):
            self.assertEqual(monitor.refresh(force=True)["quotes"][0]["status"], "delayed")
        data["datas"][0]["marketStatus"] = "CLOSE"
        with patch("quant_news_monitor.index_monitor._request_json", return_value=data):
            self.assertEqual(monitor.refresh(force=True)["quotes"][0]["status"], "closed")

    def test_fast_asian_indices_do_not_increase_closed_us_requests(self):
        from test_index_monitor import sample, NOW
        now = NOW
        monitor = IndexMonitor(now=lambda: now)
        rows = {d["id"]: sample(d) for d in INDEX_DEFINITIONS}
        with patch("quant_news_monitor.index_monitor._fetch_index_quote", side_effect=lambda d, _: rows[d["id"]]) as fetch:
            with patch("quant_news_monitor.index_monitor.time.monotonic", return_value=100):
                monitor.refresh()
            now += timedelta(seconds=11)
            with patch("quant_news_monitor.index_monitor.time.monotonic", return_value=111):
                monitor.refresh()
            self.assertEqual(fetch.call_count, 8)
            self.assertEqual({call.args[0]["id"] for call in fetch.call_args_list[5:]}, {"kospi", "star50", "shanghai"})

    def test_all_five_us_indices_refresh_each_ten_second_cycle_during_regular_hours(self):
        from test_index_monitor import sample
        now = datetime(2026, 11, 9, 15, 0, tzinfo=timezone.utc)
        definitions = tuple(d for d in INDEX_CATALOG if d["market"] == "US")
        monitor = IndexMonitor(now=lambda: now)
        monitor.configure([d["id"] for d in definitions])
        rows = {d["id"]: sample(d, now) for d in definitions}
        with patch("quant_news_monitor.index_monitor._fetch_index_quote", side_effect=lambda d, _: rows[d["id"]]) as fetch:
            with patch("quant_news_monitor.index_monitor.time.monotonic", return_value=100):
                monitor.refresh()
            now += timedelta(seconds=11)
            with patch("quant_news_monitor.index_monitor.time.monotonic", return_value=111):
                result = monitor.refresh()
        self.assertEqual(fetch.call_count, 10)
        self.assertEqual({call.args[0]["id"] for call in fetch.call_args_list[5:]}, {d["id"] for d in definitions})
        self.assertTrue(all(row["status"] == "delayed" and row["delay_seconds"] is None for row in result["quotes"]))

    def test_us_indices_require_explicit_zero_delay_open_session_and_fresh_time_to_be_live(self):
        from test_index_monitor import payload
        for definition in (d for d in INDEX_CATALOG if d["market"] == "US"):
            with self.subTest(symbol=definition["symbol"]):
                now = datetime(2026, 11, 9, 15, 0, tzinfo=timezone.utc)
                monitor = IndexMonitor(now=lambda: now)
                monitor.configure([definition["id"]])
                data = payload(definition, now)
                data["chart"]["result"][0]["meta"]["exchangeDataDelayedBy"] = 0
                # The quote path tries CNBC first during US hours; keep this
                # fixture test hermetic by making CNBC unavailable.
                with patch("quant_news_monitor.index_monitor._request_json", return_value=data), \
                        patch("quant_news_monitor.public_quotes.cnbc_us_price", side_effect=ValueError("CNBC unavailable in tests")):
                    fresh = monitor.refresh()["quotes"][0]
                self.assertEqual(fresh["status"], "live")
                self.assertEqual(fresh["delay_status"], "reported_realtime")
                now += timedelta(seconds=31)
                self.assertEqual(monitor.snapshot()["quotes"][0]["status"], "stale")
                now = now.replace(hour=22)
                self.assertEqual(monitor.snapshot()["quotes"][0]["status"], "closed")

    def test_star50_uses_existing_tencent_quote_with_original_timestamp(self):
        data = {"symbol": "000688.SS", "price": 1265.91, "previous_close": 1253.2,
                "change_pct": 1.0142, "quote_time": "2026-11-09T02:38:30+00:00",
                "day_high": 1277.34, "day_low": 1255.19}
        with patch("quant_news_monitor.index_monitor.fetch_tencent_quote", return_value=data) as fetch, \
                patch("quant_news_monitor.index_monitor._request_json") as yahoo:
            row = _fetch_index_quote(INDEX_DEFINITIONS[2], 10)
        fetch.assert_called_once_with("CN", "000688.SS", 5)
        yahoo.assert_not_called()
        self.assertEqual(row["quote_time"], data["quote_time"])
        self.assertEqual(row["instrument_type"], "INDEX")
        self.assertEqual(row["source_url"], "https://gu.qq.com/sh000688")
        self.assertEqual(row["day_high"], 1277.34)


if __name__ == "__main__":
    unittest.main()
