import unittest
from datetime import datetime
from urllib.parse import parse_qs, urlsplit
from unittest.mock import patch

from quant_news_monitor.portfolio_chart import (
    ChartDataUnavailable, _fetch_backup_chart, _fetch_naver_chart, _fetch_sina_cn_minutes, _fetch_sina_us_minutes, _request_json, chart_session_status, fetch_portfolio_chart,
)


def listing(code="AAPL", market="105", exchange="NASDAQ"):
    return {"QuotationCodeTable": {"Data": [{"Code": code, "QuoteID": f"{market}.{code}", "JYS": exchange}]}}


def eastmoney(code, market, rows=None):
    return {"rc": 0, "data": {"code": code, "market": market,
        "klines": rows or ["2026-10-09 21:31,100,102,103,99,10", "2026-10-10 03:59,102,101,104,100,20"]}}


class BackupChartTests(unittest.TestCase):
    def test_star50_backup_uses_shanghai_index_not_shenzhen_stock(self):
        with patch("quant_news_monitor.portfolio_chart._request_json", return_value=eastmoney("000688", 1)) as request:
            _fetch_backup_chart("CN", "000688.SS", "1d", "intraday", 3)
        self.assertEqual(parse_qs(urlsplit(request.call_args.args[0]).query)["secid"], ["1.000688"])
        payload = [{"day":"2026-10-09 10:00:00", "open":100, "high":103, "low":99, "close":102, "volume":10}]
        with patch("quant_news_monitor.portfolio_chart._request_json", return_value=payload) as request:
            _fetch_sina_cn_minutes("000688.SS", "1d", 3)
        self.assertEqual(parse_qs(urlsplit(request.call_args.args[0]).query)["symbol"], ["sh000688"])

    def test_empty_primary_session_data_uses_backup_but_wrong_identity_does_not(self):
        payload = {"chart": {"result": [{"meta": {"symbol": "AAPL"}, "timestamp": []}]}}
        with patch("quant_news_monitor.portfolio_chart._request_json", side_effect=[payload, listing(), eastmoney("AAPL", 105)]):
            result = fetch_portfolio_chart("US", "AAPL", mode="intraday")
        self.assertEqual(result["stats"]["points"], 2)
        with patch("quant_news_monitor.portfolio_chart._request_json", return_value={"chart": {"result": [{"meta": {"symbol": "MSFT"}}]}}) as request:
            with self.assertRaisesRegex(RuntimeError, "主体"):
                fetch_portfolio_chart("US", "AAPL", mode="intraday")
        self.assertEqual(request.call_count, 1)

    def test_closed_chart_sessions_keep_crypto_continuous_and_do_not_claim_weekday_live(self):
        data = {"stats": {"latest_timestamp": 1791532800}}
        for market, symbol in (("US", "AAPL"), ("CN", "600519.SS"), ("HK", "0700.HK"), ("KR", "005930.KS"), ("ASSET", "GOLD"), ("ASSET", "OIL"), ("ASSET", "US5Y")):
            with self.subTest(market=market, symbol=symbol):
                self.assertEqual(chart_session_status(market, symbol, data, now=datetime.fromisoformat("2026-10-11T08:00:00+00:00")), "closed")
        self.assertEqual(chart_session_status("ASSET", "BTC", data, now=datetime.fromisoformat("2026-10-11T08:00:00+00:00")), "continuous")
        self.assertEqual(chart_session_status("CN", "600519.SS", data, now=datetime.fromisoformat("2026-10-12T02:00:00+00:00")), "unknown")
        self.assertEqual(chart_session_status("CN", "600519.SS", data, now=datetime.fromisoformat("2026-10-12T04:00:00+00:00")), "closed")
        for stamp in ("2026-10-12T12:00:00+00:00", "2026-11-02T13:00:00+00:00"):
            with self.subTest(stamp=stamp):
                self.assertEqual(chart_session_status("US", "AAPL", data, now=datetime.fromisoformat(stamp)), "closed")
                self.assertEqual(chart_session_status("US", "AAPL", {**data, "extended_hours": True}, now=datetime.fromisoformat(stamp)), "unknown")
        self.assertEqual(chart_session_status("ASSET", "GOLD", data, now=datetime.fromisoformat("2026-10-11T23:00:00+00:00")), "unknown")

    def test_restricted_primary_uses_verified_backup_ohlc_without_rotating_yahoo(self):
        with patch("quant_news_monitor.portfolio_chart._fetch_primary_chart", side_effect=ChartDataUnavailable("limited")), \
             patch("quant_news_monitor.portfolio_chart._request_json", side_effect=[listing(), eastmoney("AAPL", 105)]) as request:
            result = fetch_portfolio_chart("US", "AAPL", mode="intraday")
        self.assertEqual(result["source"], "东方财富 · 公开参考")
        self.assertEqual(result["stats"]["points"], 2)
        self.assertEqual(result["candles"][0]["datetime"], "2026-10-09T13:31:00+00:00")
        self.assertEqual(result["candles"][-1]["date"], "2026-10-09")
        self.assertFalse(result["extended_hours"])
        self.assertIn("不含盘前盘后", result["note"])
        self.assertIn("不是今日涨跌幅", result["note"])
        self.assertEqual(parse_qs(urlsplit(request.call_args.args[0]).query)["klt"], ["1"])

    def test_us_exchange_is_resolved_exactly_including_inverse_etfs(self):
        with patch("quant_news_monitor.portfolio_chart._request_json", side_effect=[listing("SCO", "107", "AMEX"), eastmoney("SCO", 107)]) as request:
            _fetch_backup_chart("US", "SCO", "1d", "intraday", 3)
        self.assertEqual(parse_qs(urlsplit(request.call_args.args[0]).query)["secid"], ["107.SCO"])
        with patch("quant_news_monitor.portfolio_chart._request_json", return_value=listing("SCOR")):
            with self.assertRaisesRegex(RuntimeError, "唯一匹配"):
                _fetch_backup_chart("US", "SCO", "1d", "intraday", 3)

    def test_markets_and_asset_identity_never_cross_or_rescale(self):
        cases = [("CN", "600519.SS", "600519", 1, "CNY"), ("HK", "0700.HK", "00700", 116, "HKD"),
                 ("KR", "005930.KS", "005930", 177, "KRW"), ("ASSET", "GOLD", "GC00Y", 101, "USD"),
                 ("ASSET", "OIL", "CL00Y", 102, "USD"), ("ASSET", "US5Y", "US5Y", 171, "%")]
        for market, symbol, code, exchange, currency in cases:
            rows = ["2026-10-09 10:00,100,102,103,99,10", "2026-10-09 10:01,102,101,104,100,20"]
            with self.subTest(symbol=symbol), patch("quant_news_monitor.portfolio_chart._request_json", return_value=eastmoney(code, exchange, rows)):
                result = _fetch_backup_chart(market, symbol, "1d", "intraday", 3)
                self.assertEqual(result["currency"], currency)
                self.assertEqual(result["candles"][0]["open"], 100)
        with patch("quant_news_monitor.portfolio_chart._request_json", return_value=eastmoney("MSFT", 105)):
            with self.assertRaisesRegex(RuntimeError, "主体"):
                _fetch_backup_chart("HK", "0700.HK", "1d", "intraday", 3)

    def test_invalid_ohlc_and_future_points_are_not_repaired_or_filled(self):
        rows = ["2026-10-09 10:00,100,102,101,99,10", "2099-10-09 10:01,100,102,103,99,10",
                "2026-10-09 10:02,100,102,103,99,10", "2026-10-09 10:05,102,101,104,100,20"]
        with patch("quant_news_monitor.portfolio_chart._request_json", return_value=eastmoney("00700", 116, rows)):
            result = _fetch_backup_chart("HK", "0700.HK", "1d", "intraday", 3)
        self.assertEqual(result["stats"]["points"], 2)
        self.assertEqual(result["candles"][1]["timestamp"] - result["candles"][0]["timestamp"], 180)

    def test_btc_backup_keeps_usdt_denominator_and_uses_supported_week_interval(self):
        rows = [[1791504000000, "100", "103", "99", "102", "10"]]
        for mode, period, interval in [("intraday", "1d", "1m"), ("weekly", "1y", "1w")]:
            with self.subTest(mode=mode), patch("quant_news_monitor.portfolio_chart._request_json", return_value=rows) as request:
                result = _fetch_backup_chart("ASSET", "BTC", period, mode, 3)
                self.assertEqual(parse_qs(urlsplit(request.call_args.args[0]).query)["interval"], [interval])
                self.assertEqual(result["currency"], "USDT")
                self.assertIn("不是 Coinbase BTC/USD", result["note"])

    def test_btc_backup_caps_valid_unique_minutes_to_latest_300(self):
        rows = [[1788393600000 + i * 60000, "100", "103", "99", "102", "10"] for i in range(350)]
        with patch("quant_news_monitor.portfolio_chart._request_json", return_value=list(reversed(rows)) + [rows[-1]]):
            result = _fetch_backup_chart("ASSET", "BTC", "1d", "intraday", 3)
        self.assertEqual(result["stats"]["points"], 300)
        self.assertEqual(result["candles"][0]["timestamp"], rows[50][0] // 1000)
        self.assertEqual(result["stats"]["latest_timestamp"], rows[-1][0] // 1000)

    def test_korean_minute_source_has_real_ohlc_and_delta_volume(self):
        payload = {"code": "005930", "periodType": "day", "priceInfos": [
            {"localDateTime": "20261009085900", "currentPrice": 100, "openPrice": 100, "highPrice": 103, "lowPrice": 99, "accumulatedTradingVolume": 10},
            {"localDateTime": "20261009090000", "currentPrice": 102, "openPrice": 100, "highPrice": 103, "lowPrice": 99, "accumulatedTradingVolume": 30},
            {"localDateTime": "20261009160000", "currentPrice": 105, "openPrice": 102, "highPrice": 106, "lowPrice": 101, "accumulatedTradingVolume": 60}]}
        with patch("quant_news_monitor.portfolio_chart._request_json", return_value=payload):
            result = _fetch_naver_chart("KR", "005930.KS", "1d", "intraday", 3)
        self.assertEqual(result["stats"]["points"], 1)
        self.assertEqual(result["candles"][0]["datetime"], "2026-10-09T00:00:00+00:00")
        self.assertEqual(result["candles"][0]["volume"], 20)

    def test_naver_weekly_is_real_daily_aggregation_not_relabelled_daily(self):
        payload = {"code": "AAPL.O", "periodType": "month", "priceInfos": [
            {"localDate": "20261005", "openPrice": 100, "highPrice": 104, "lowPrice": 99, "closePrice": 103, "accumulatedTradingVolume": 10},
            {"localDate": "20261006", "openPrice": 103, "highPrice": 105, "lowPrice": 101, "closePrice": 102, "accumulatedTradingVolume": 20}]}
        with patch("quant_news_monitor.portfolio_chart._request_json", side_effect=[listing(), payload]):
            result = _fetch_naver_chart("US", "AAPL", "1y", "weekly", 3)
        self.assertEqual(result["stats"]["points"], 1)
        self.assertEqual([result["candles"][0][key] for key in ("open", "high", "low", "close", "volume")], [100, 105, 99, 102, 30])

    def test_backup_transport_rejects_untrusted_hosts_and_paths_before_network(self):
        for url in ("http://push2his.eastmoney.com/api/qt/stock/kline/get", "https://api.stock.naver.com/private",
                    "https://data-api.binance.vision/api/v3/order", "https://evil.example/api/v3/klines"):
            with self.subTest(url=url), patch("quant_news_monitor.portfolio_chart.urllib.request.urlopen") as request:
                with self.assertRaises(ValueError):
                    _request_json(url, timeout_seconds=3)
                request.assert_not_called()

    def test_sina_cn_minutes_use_real_ohlc_and_drop_invalid_values(self):
        payload = [
            {"day": "2026-10-09 10:00:00", "open": "100", "high": "103", "low": "99", "close": "102", "volume": "10"},
            {"day": "2026-10-09 10:01:00", "open": "100", "high": "101", "low": "99", "close": "102", "volume": "10"}]
        with patch("quant_news_monitor.portfolio_chart._request_json", return_value=payload) as request:
            result = _fetch_sina_cn_minutes("600519.SS", "1d", 3)
        self.assertEqual(result["stats"]["points"], 1)
        self.assertEqual(result["candles"][0]["datetime"], "2026-10-09T02:00:00+00:00")
        self.assertEqual(parse_qs(urlsplit(request.call_args.args[0]).query)["symbol"], ["sh600519"])

    def test_cn_second_backup_is_used_after_independent_provider_failure(self):
        expected = {"note": "新浪真实分钟 K"}
        with patch("quant_news_monitor.portfolio_chart._fetch_primary_chart", side_effect=ChartDataUnavailable("limited")), \
             patch("quant_news_monitor.portfolio_chart._fetch_backup_chart", side_effect=ChartDataUnavailable("disconnected")), \
             patch("quant_news_monitor.portfolio_chart._fetch_sina_cn_minutes", return_value=expected) as sina:
            result = fetch_portfolio_chart("CN", "600519.SS", mode="intraday")
        self.assertIn("新浪真实", result["note"])
        sina.assert_called_once_with("600519.SS", "1d", 3)

    def test_us_second_backup_is_general_and_only_used_when_other_sources_fail(self):
        for symbol in ("AAPL", "MSFT", "SCO", "BRK.B"):
            with self.subTest(symbol=symbol), \
                 patch("quant_news_monitor.portfolio_chart._fetch_primary_chart", side_effect=ChartDataUnavailable("limited")), \
                 patch("quant_news_monitor.portfolio_chart._fetch_backup_chart", side_effect=ChartDataUnavailable("disconnected")), \
                 patch("quant_news_monitor.portfolio_chart._fetch_sina_us_minutes", return_value={"note": "真实分钟 K"}) as sina:
                self.assertIn("真实分钟", fetch_portfolio_chart("US", symbol, mode="intraday")["note"])
                sina.assert_called_once_with(symbol, "1d", 3)

    def test_sina_us_minutes_keep_ohlc_usd_and_new_york_time_without_filling_gaps(self):
        payload = [
            {"d": "2026-10-08 16:00:00", "o": "100", "h": "103", "l": "99", "c": "102", "v": "10"},
            {"d": "2026-10-09 09:30:00", "o": "102", "h": "104", "l": "101", "c": "103", "v": "20"},
            {"d": "2026-10-09 09:33:00", "o": "103", "h": "105", "l": "102", "c": "104", "v": "30"},
            {"d": "2026-10-09 16:00:00", "o": "104", "h": "106", "l": "103", "c": "105", "v": "40"}]
        for period, count in (("1d", 3), ("5d", 4)):
            with self.subTest(period=period), patch("quant_news_monitor.portfolio_chart._request_json", return_value=payload) as request:
                result = _fetch_sina_us_minutes("SCO", period, 3)
            self.assertEqual(result["symbol"], "SCO")
            self.assertEqual(result["stats"]["points"], count)
            self.assertEqual(result["currency"], "USD")
            self.assertEqual(result["interval"], "1m")
            self.assertFalse(result["extended_hours"])
            self.assertEqual(result["candles"][-1]["datetime"], "2026-10-09T20:00:00+00:00")
            self.assertIn("不含盘前盘后", result["note"])
            self.assertIn("不保证覆盖完整", result["note"])
            self.assertEqual(parse_qs(urlsplit(request.call_args.args[0]).query), {"symbol": ["SCO"], "type": ["1"], "___qn": ["3"]})
        self.assertEqual(result["candles"][2]["timestamp"] - result["candles"][1]["timestamp"], 180)

    def test_sina_us_rejects_price_only_bad_ohlc_future_and_extended_rows(self):
        payload = [{"d": date, "o": 100, "h": 103, "l": 99, "c": 102, "v": 10} for date in (
            "2026-10-09 09:00:00", "2026-10-09 16:01:00", "2026-10-10 10:00:00", "2026-10-09 10:00:30", "2099-10-09 10:00:00")]
        payload += [{"d": "2026-10-09 10:00:00", "c": 102},
                    {"d": "2026-10-09 10:01:00", "o": 100, "h": 101, "l": 99, "c": 102}]
        with patch("quant_news_monitor.portfolio_chart._request_json", return_value=payload):
            with self.assertRaisesRegex(RuntimeError, "未补造"):
                _fetch_sina_us_minutes("AAPL", "1d", 3)
        with patch("quant_news_monitor.portfolio_chart._request_json") as request:
            with self.assertRaises(ChartDataUnavailable):
                _fetch_sina_us_minutes("^FVX", "1d", 3)
            request.assert_not_called()

    def test_sina_us_uses_seasonal_exchange_offset_not_fixed_beijing_conversion(self):
        rows = [{"d": date, "o": 100, "h": 103, "l": 99, "c": 102} for date in (
            "2026-01-09 16:00:00", "2026-07-09 16:00:00")]
        with patch("quant_news_monitor.portfolio_chart._request_json", return_value=rows):
            result = _fetch_sina_us_minutes("AAPL", "5d", 3)
        self.assertEqual([row["datetime"] for row in result["candles"]],
                         ["2026-01-09T21:00:00+00:00", "2026-07-09T20:00:00+00:00"])


if __name__ == "__main__":
    unittest.main()
