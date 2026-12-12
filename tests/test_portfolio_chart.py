import json
import unittest
from unittest.mock import patch

from quant_news_monitor.portfolio_chart import (
    ChartDataUnavailable,
    build_technical_analysis,
    fetch_portfolio_chart,
    fetch_stock_candles,
)


class FakeResponse:
    def __init__(self, payload: dict):
        self.raw = json.dumps(payload).encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, traceback):
        return False

    def read(self, limit: int) -> bytes:
        return self.raw[:limit]


class PortfolioChartTests(unittest.TestCase):
    def setUp(self):
        import quant_news_monitor.portfolio_chart as portfolio_chart
        portfolio_chart._PROVIDER_RETRY_UNTIL.clear()

    def tearDown(self):
        import quant_news_monitor.portfolio_chart as portfolio_chart
        portfolio_chart._PROVIDER_RETRY_UNTIL.clear()
    def test_daily_provider_quote_clock_is_separate_from_candle_opening(self):
        from datetime import datetime, timezone
        payload = self.minute_payload()
        meta = payload["chart"]["result"][0]["meta"]
        meta.update(dataGranularity="1d", regularMarketTime=1788393600 + 23400)
        with patch("quant_news_monitor.portfolio_chart._request_json", return_value=payload):
            result = fetch_stock_candles("MU", mode="daily")
        self.assertEqual(result["source_quote_at"], datetime.fromtimestamp(meta["regularMarketTime"], timezone.utc).isoformat())
        self.assertNotEqual(result["source_quote_at"], result["candles"][0]["datetime"])

    def test_oscillators_align_with_candles_and_do_not_look_ahead(self):
        rows = [{"close": 100 + i * .3 + (i % 7 - 3), "volume": 100, "date": "2026-10-01"} for i in range(65)]
        full = build_technical_analysis(rows, mode="daily", is_fund=False)
        for key, values in full["oscillators"].items():
            self.assertEqual(len(values), len(rows))
            for end in (14, 15, 25, 26, 40):
                prefix = build_technical_analysis(rows[:end], mode="daily", is_fund=False)
                self.assertEqual(prefix["oscillators"][key], values[:end])
        self.assertTrue(all(x is None for x in full["oscillators"]["rsi14"][:14]))
        self.assertTrue(all(x is None for x in full["oscillators"]["dif"][:25]))
        self.assertEqual(full["levels"]["rsi14"], full["oscillators"]["rsi14"][-1])
        for d, s, h in zip(*(full["oscillators"][k][25:] for k in ("dif", "dea", "histogram"))):
            self.assertAlmostEqual(d - s, h, places=3)

    def test_rsi_flat_rising_falling_series(self):
        for values, expected in [([100.] * 30, 50), (list(range(1, 31)), 100), (list(range(30, 0, -1)), 0)]:
            result = build_technical_analysis([{"close": value} for value in values], mode="daily", is_fund=False)
            self.assertEqual(result["oscillators"]["rsi14"][-1], expected)

    @staticmethod
    def minute_payload(symbol="MU"):
        return {"chart": {"result": [{
            "meta": {"symbol": symbol, "currency": "USD", "dataGranularity": "1m"},
            "timestamp": [1788393600, 1788393660],
            "indicators": {"quote": [{"open": [100, 102], "high": [103, 104],
                "low": [99, 100], "close": [102, 101], "volume": [100, 200]}]},
        }]}}

    def test_all_stock_markets_and_five_day_view_request_one_minute(self):
        for market, symbol in [("US", "MU"), ("CN", "600519.SS"),
                               ("HK", "0700.HK"), ("KR", "005930.KS")]:
            with self.subTest(market=market), patch(
                "quant_news_monitor.portfolio_chart._request_json",
                return_value=self.minute_payload(symbol),
            ) as request:
                result = fetch_portfolio_chart(market, symbol, "5d", mode="intraday")
                self.assertEqual(result["interval"], "1m")
                self.assertIn("interval=1m", request.call_args.args[0])
                self.assertIn("range=5d", request.call_args.args[0])
                self.assertEqual(result["candles"][1]["timestamp"] - result["candles"][0]["timestamp"], 60)

    def test_indices_keep_exact_identity_and_support_all_candle_modes(self):
        from quant_news_monitor.index_monitor import INDEX_CATALOG
        for definition in INDEX_CATALOG:
            for mode, interval in (("intraday", "1m"), ("daily", "1d"), ("weekly", "1wk")):
                payload = self.minute_payload(definition["symbol"])
                payload["chart"]["result"][0]["meta"].update(instrumentType="INDEX", dataGranularity=interval)
                kospi_minute = definition["id"] == "kospi" and mode == "intraday"
                eastmoney_code = {"star50": "000688", "shanghai": "000001"}.get(definition["id"]) if mode == "intraday" else None
                if kospi_minute:
                    payload = {"code": "KOSPI", "periodType": "day", "priceInfos": [
                        {"localDateTime": "20261029090000", "openPrice": 100, "highPrice": 103,
                         "lowPrice": 99, "currentPrice": 102, "accumulatedTradingVolume": 100}]}
                if eastmoney_code:
                    payload = {"rc": 0, "data": {"code": eastmoney_code, "market": 1,
                               "klines": ["2026-11-09 10:30,100,102,103,99,100"]}}
                with self.subTest(symbol=definition["symbol"], mode=mode), patch(
                        "quant_news_monitor.portfolio_chart._request_json", return_value=payload) as request:
                    result = fetch_portfolio_chart(definition["market"], definition["symbol"], mode=mode)
                    self.assertEqual(result["symbol"], definition["symbol"])
                    self.assertEqual(result["interval"], interval)
                    self.assertIn("/index/KOSPI?periodType=day" if kospi_minute else f"secid=1.{eastmoney_code}" if eastmoney_code else "includePrePost=false", request.call_args.args[0])
                    self.assertGreater(len(result["candles"]), 0)
        for wrong in ("ETF", "EQUITY", None):
            payload = self.minute_payload("000688.SS")
            payload["chart"]["result"][0]["meta"]["instrumentType"] = wrong
            with patch("quant_news_monitor.portfolio_chart._request_json", return_value=payload):
                with self.assertRaisesRegex(RuntimeError, "指数行情主体不符"):
                    fetch_stock_candles("000688.SS", mode="intraday")

    def test_intraday_rejects_false_ohlc_missing_fields_and_wrong_subject_or_interval(self):
        for field, bad in [("high", 101), ("low", 103), ("open", None), ("close", float("nan"))]:
            payload = self.minute_payload()
            payload["chart"]["result"][0]["indicators"]["quote"][0][field][0] = bad
            with self.subTest(field=field), patch("quant_news_monitor.portfolio_chart._request_json", return_value=payload):
                chart = fetch_stock_candles("MU", mode="intraday")
                self.assertEqual(len(chart["candles"]), 1)
        for field, bad in [("symbol", "MSFT"), ("dataGranularity", "5m")]:
            payload = self.minute_payload()
            payload["chart"]["result"][0]["meta"][field] = bad
            with patch("quant_news_monitor.portfolio_chart._request_json", return_value=payload):
                with self.assertRaisesRegex(RuntimeError, "不符"):
                    fetch_stock_candles("MU", mode="intraday")

    def test_same_minute_update_merges_without_filling_missing_minutes(self):
        payload = self.minute_payload()
        result = payload["chart"]["result"][0]
        result["timestamp"] = [1788393600, 1788393630, 1788393780]
        result["indicators"]["quote"][0] = {"open": [100, 102, 101], "high": [103, 104, 103],
            "low": [99, 100, 100], "close": [102, 101, 102], "volume": [100, 200, 150]}
        with patch("quant_news_monitor.portfolio_chart._request_json", return_value=payload):
            chart = fetch_stock_candles("MU", mode="intraday")
        self.assertEqual(len(chart["candles"]), 2)
        self.assertEqual([chart["candles"][0][key] for key in ["open", "high", "low", "close", "volume"]], [100, 104, 99, 101, 200])
        self.assertEqual(chart["candles"][1]["timestamp"] - chart["candles"][0]["timestamp"], 180)

    def test_missing_minute_volume_is_not_reported_as_zero(self):
        payload=self.minute_payload()
        quote=payload['chart']['result'][0]['indicators']['quote'][0]
        for volumes, expected in (([None,0],[None,0]), ([],[None,None])):
            quote['volume']=volumes
            with patch('quant_news_monitor.portfolio_chart._request_json',return_value=payload):
                result=fetch_stock_candles('MU',mode='intraday')
            self.assertEqual([r['volume'] for r in result['candles']],expected)
        payload['chart']['result'][0]['timestamp'][1]-=30
        quote['volume']=[None,10]
        with patch('quant_news_monitor.portfolio_chart._request_json',return_value=payload):
            self.assertEqual(fetch_stock_candles('MU',mode='intraday')['candles'][0]['volume'],10)

    def test_us_naver_minutes_keep_final_half_hour(self):
        from quant_news_monitor.portfolio_chart import _fetch_naver_chart
        payload={'code':'NVDA.O','periodType':'day','priceInfos':[
            {'localDateTime':'20261030155900','openPrice':100,'highPrice':103,'lowPrice':99,'currentPrice':102,'accumulatedTradingVolume':100}]}
        with patch('quant_news_monitor.portfolio_chart._us_listing',return_value={'JYS':'NASDAQ'}), patch('quant_news_monitor.portfolio_chart._request_json',return_value=payload):
            result=_fetch_naver_chart('US','NVDA','1d','intraday',2)
        self.assertEqual(len(result['candles']),1)
        self.assertIn('19:59:00',result['candles'][0]['datetime'])

    def test_asset_candles_keep_underlying_and_units_explicit_without_rescaling(self):
        for key, ticker, note in [("GOLD", "GC=F", "不是 XAU/USD"), ("OIL", "CL=F", "不是现货"),
                                  ("US5Y", "^FVX", "不是债券价格")]:
            with self.subTest(asset=key), patch("quant_news_monitor.portfolio_chart._request_json", return_value=self.minute_payload(ticker)) as request:
                chart = fetch_portfolio_chart("ASSET", key, mode="intraday")
                self.assertEqual(chart["symbol"], ticker)
                self.assertEqual(chart["candles"][0]["open"], 100)
                self.assertEqual(chart["interval"], "1m")
                self.assertFalse(chart["extended_hours"])
                self.assertIn("includePrePost=false", request.call_args.args[0])
                self.assertIn(note, chart["note"])
                if key == "US5Y":
                    self.assertEqual(chart["currency"], "%")

    def test_btc_uses_real_coinbase_one_minute_buckets_and_explicit_recent_window(self):
        with patch("quant_news_monitor.portfolio_chart._request_json", return_value=[
            [1788393660, 100, 104, 102, 101, 20], [1788393600, 99, 103, 100, 102, 10],
            [1788393720, 100, 101, 102, 101, 10],
        ]) as request:
            chart = fetch_portfolio_chart("ASSET", "BTC", mode="intraday")
        self.assertIn("granularity=60", request.call_args.args[0])
        self.assertEqual(chart["source"], "Coinbase Exchange")
        self.assertEqual(chart["stats"]["points"], 2)
        self.assertEqual(chart["candles"][0]["open"], 100)
        self.assertIn("非完整一天", chart["note"])
        self.assertEqual(chart["refresh_seconds"], 60)
        with self.assertRaisesRegex(ValueError, "300 根"):
            fetch_portfolio_chart("ASSET", "BTC", "5d", mode="intraday")

    def test_btc_caps_valid_sorted_deduplicated_candles_to_latest_300(self):
        rows = [[1788393600 + i * 60, 99, 103, 100, 102, 10] for i in range(350)]
        with patch("quant_news_monitor.portfolio_chart._request_json", return_value=list(reversed(rows)) + [rows[-1]]):
            chart = fetch_portfolio_chart("ASSET", "BTC", mode="intraday")
        self.assertEqual(chart["stats"]["points"], 300)
        self.assertEqual(chart["candles"][0]["timestamp"], rows[50][0])
        self.assertEqual(chart["stats"]["latest_timestamp"], rows[-1][0])

    def test_empty_one_day_minutes_recover_latest_session_from_true_five_day_minutes(self):
        empty = {"chart": {"result": [{"meta": {"symbol": "MU", "dataGranularity": "1m"}, "timestamp": []}]}}
        payload = self.minute_payload()
        payload["chart"]["result"][0]["timestamp"] = [1788307200, 1788393600]
        payload["chart"]["result"][0]["meta"]["chartPreviousClose"] = 80
        with patch("quant_news_monitor.portfolio_chart._request_json", side_effect=[empty, payload]) as request:
            chart = fetch_stock_candles("MU", mode="intraday")
        self.assertEqual(request.call_count, 2)
        self.assertIn("range=1d", request.call_args_list[0].args[0])
        self.assertIn("range=5d", request.call_args_list[1].args[0])
        self.assertIn("interval=1m", request.call_args_list[1].args[0])
        self.assertEqual(chart["period"], "1d")
        self.assertEqual(chart["interval"], "1m")
        self.assertEqual(chart["stats"]["points"], 1)
        self.assertEqual(chart["stats"]["change_pct"], 0)
        self.assertIsNone(chart["stats"]["previous_close"])
        self.assertIn("一日区间为空", chart["note"])

    def test_futures_empty_window_keeps_last_24_hours_not_all_five_days(self):
        empty = {"chart": {"result": [{"meta": {"symbol": "GC=F", "dataGranularity": "1m"}, "timestamp": []}]}}
        payload = self.minute_payload("GC=F")
        data = payload["chart"]["result"][0]
        data["meta"]["instrumentType"] = "FUTURE"
        data["timestamp"] = [1788393600, 1788480000, 1788483600]
        data["indicators"]["quote"][0] = {key: [value, value, value] for key, value in
            (("open", 100), ("high", 103), ("low", 99), ("close", 102), ("volume", 10))}
        with patch("quant_news_monitor.portfolio_chart._request_json", side_effect=[empty, payload]):
            chart = fetch_portfolio_chart("ASSET", "GOLD", mode="intraday")
        self.assertEqual(chart["stats"]["points"], 2)
        self.assertEqual(chart["candles"][-1]["timestamp"], 1788483600)
        self.assertIn("不是 XAU/USD", chart["note"])

    def test_empty_window_retry_is_bounded_and_still_rejects_wrong_identity_or_interval(self):
        empty = {"chart": {"result": [{"meta": {"symbol": "MU", "dataGranularity": "1m"}, "timestamp": []}]}}
        with patch("quant_news_monitor.portfolio_chart._request_json", return_value=empty) as request:
            with self.assertRaisesRegex(RuntimeError, "暂无可绘制"):
                fetch_stock_candles("MU", mode="intraday")
        self.assertEqual(request.call_count, 2)
        for field, invalid in (("symbol", "MSFT"), ("dataGranularity", "5m")):
            payload = self.minute_payload()
            payload["chart"]["result"][0]["meta"][field] = invalid
            with self.subTest(field=field), patch("quant_news_monitor.portfolio_chart._request_json", side_effect=[empty, payload]):
                with self.assertRaisesRegex(RuntimeError, "不符"):
                    fetch_stock_candles("MU", mode="intraday")

    def test_source_restrictions_do_not_expand_the_requested_range(self):
        with patch("quant_news_monitor.portfolio_chart._request_json", side_effect=ChartDataUnavailable("请求受限")) as request:
            with self.assertRaises(ChartDataUnavailable):
                fetch_stock_candles("GC=F", mode="intraday")
        self.assertEqual(request.call_count, 1)
        self.assertIn("range=1d", request.call_args.args[0])

    def test_stock_chart_normalizes_ohlc_and_stats(self) -> None:
        payload = {
            "chart": {
                "result": [
                    {
                        "meta": {
                            "currency": "USD",
                            "exchangeTimezoneName": "America/New_York",
                            "instrumentType": "EQUITY",
                            "chartPreviousClose": 98,
                        },
                        "timestamp": [1788393600, 1788480000, 1788566400],
                        "indicators": {
                            "quote": [
                                {
                                    "open": [100, 103, 102],
                                    "high": [105, 106, 108],
                                    "low": [99, 101, 101],
                                    "close": [104, 102, 107],
                                    "volume": [1000, 1500, 2200],
                                }
                            ]
                        },
                    }
                ],
                "error": None,
            }
        }
        with patch(
            "quant_news_monitor.portfolio_chart.urllib.request.urlopen",
            return_value=FakeResponse(payload),
        ) as request:
            chart = fetch_stock_candles("MU", "1m")

        self.assertEqual(chart["kind"], "candlestick")
        self.assertEqual(len(chart["candles"]), 3)
        self.assertEqual(chart["candles"][-1]["close"], 107.0)
        self.assertEqual(chart["stats"]["high"], 108.0)
        self.assertEqual(chart["stats"]["low"], 99.0)
        self.assertAlmostEqual(chart["stats"]["change_pct"], 2.8846, places=4)
        self.assertEqual(chart["mode"], "daily")
        self.assertIn("technical", chart)
        self.assertIn("interval=1d", request.call_args.args[0].full_url)
        self.assertIn("range=1mo", request.call_args.args[0].full_url)

    def test_intraday_chart_uses_minute_bars_and_previous_close(self) -> None:
        payload = {
            "chart": {
                "result": [
                    {
                        "meta": {
                            "currency": "USD",
                            "exchangeTimezoneName": "America/New_York",
                            "chartPreviousClose": 100,
                            "instrumentType": "EQUITY",
                        },
                        "timestamp": [1788393600, 1788393660],
                        "indicators": {
                            "quote": [
                                {
                                    "open": [100, 101],
                                    "high": [102, 103],
                                    "low": [99, 100],
                                    "close": [101, 102],
                                    "volume": [1000, 1500],
                                }
                            ]
                        },
                    }
                ],
                "error": None,
            }
        }
        with patch(
            "quant_news_monitor.portfolio_chart.urllib.request.urlopen",
            return_value=FakeResponse(payload),
        ) as request:
            chart = fetch_stock_candles("MU", "1d", mode="intraday")

        self.assertEqual(chart["kind"], "intraday")
        self.assertEqual(chart["interval"], "1m")
        self.assertAlmostEqual(chart["stats"]["change_pct"], 2.0)
        self.assertIn("datetime", chart["candles"][0])
        self.assertIn("interval=1m", request.call_args.args[0].full_url)
        self.assertIn("range=1d", request.call_args.args[0].full_url)
        self.assertIn("includePrePost=true", request.call_args.args[0].full_url)
        self.assertTrue(chart["extended_hours"])

    def test_weekly_chart_requests_weekly_bars(self) -> None:
        payload = {
            "chart": {
                "result": [
                    {
                        "meta": {"currency": "USD"},
                        "timestamp": [1788393600],
                        "indicators": {
                            "quote": [
                                {
                                    "open": [100],
                                    "high": [110],
                                    "low": [95],
                                    "close": [108],
                                    "volume": [9000],
                                }
                            ]
                        },
                    }
                ],
                "error": None,
            }
        }
        with patch(
            "quant_news_monitor.portfolio_chart.urllib.request.urlopen",
            return_value=FakeResponse(payload),
        ) as request:
            chart = fetch_stock_candles("MU", "1y", mode="weekly")

        self.assertEqual(chart["mode"], "weekly")
        self.assertEqual(chart["interval"], "1wk")
        self.assertIn("interval=1wk", request.call_args.args[0].full_url)
        self.assertIn("includePrePost=false", request.call_args.args[0].full_url)

    def test_fund_weekly_view_resamples_last_nav_of_each_week(self) -> None:
        raw = {
            "kind": "nav",
            "period": "6m",
            "interval": "trading_day",
            "currency": "CNY",
            "stats": {},
            "points": [
                {"timestamp": 1788134400, "date": "2026-08-31", "nav": 1.0},
                {"timestamp": 1788480000, "date": "2026-09-04", "nav": 1.1},
                {"timestamp": 1788739200, "date": "2026-09-07", "nav": 1.2},
                {"timestamp": 1789084800, "date": "2026-09-11", "nav": 1.3},
            ],
        }
        with patch(
            "quant_news_monitor.portfolio_chart.fetch_china_fund_history",
            return_value=raw,
        ) as history:
            result = fetch_portfolio_chart(
                "FUND", "110022", "6m", mode="weekly"
            )

        self.assertEqual(result["mode"], "weekly")
        self.assertEqual(result["interval"], "1wk")
        self.assertEqual([item["date"] for item in result["points"]], ["2026-09-04", "2026-09-11"])
        self.assertAlmostEqual(result["stats"]["change_pct"], 18.1818, places=4)
        self.assertIn("technical", result)
        history.assert_called_once_with("110022", "6m", timeout_seconds=12)

    def test_rising_series_generates_bullish_technical_signals(self) -> None:
        candles = [
            {
                "timestamp": index,
                "open": 99 + index,
                "high": 101 + index,
                "low": 98 + index,
                "close": 100 + index,
                "volume": 1000 + index * 10,
            }
            for index in range(70)
        ]
        technical = build_technical_analysis(
            candles,
            mode="daily",
            is_fund=False,
        )

        self.assertEqual(technical["stance"], "偏多")
        self.assertGreater(technical["score"], 20)
        self.assertAlmostEqual(technical["levels"]["rsi14"], 100.0)
        self.assertTrue(any(item["label"] == "MACD 柱" for item in technical["indicators"]))
        self.assertEqual(len(technical["overlays"][0]["values"]), 70)

    def test_fund_intraday_is_rejected(self) -> None:
        with self.assertRaisesRegex(ValueError, "没有盘中分时"):
            fetch_portfolio_chart("FUND", "110022", "1d", mode="intraday")

    def test_unsupported_period_is_rejected(self) -> None:
        with self.assertRaisesRegex(ValueError, "周期"):
            fetch_portfolio_chart("US", "MU", "5y")


if __name__ == "__main__":
    unittest.main()
