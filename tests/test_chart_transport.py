import http.client
import json
import ssl
import unittest
from urllib.error import HTTPError, URLError
from unittest.mock import patch

from quant_news_monitor.portfolio_chart import ChartDataUnavailable, _request_json
from quant_news_monitor.portfolio_chart import _PROVIDER_RETRY_UNTIL


URL = "https://query1.finance.yahoo.com/v8/finance/chart/AAPL?interval=1m&range=1d&includePrePost=true"
SINA_US_URL = "https://stock.finance.sina.com.cn/usstock/api/jsonp_v2.php/stockChart/US_MinKService.getMinK?symbol=AAPL&type=1&___qn=3"


class Response:
    def __init__(self, payload=None, error=None):
        self.raw = json.dumps(payload or {"chart": {"result": []}}).encode()
        self.error = error
    def __enter__(self): return self
    def __exit__(self, *args): return False
    def read(self, limit):
        if self.error: raise self.error
        return self.raw[:limit]


class ChartTransportTests(unittest.TestCase):
    def setUp(self):
        _PROVIDER_RETRY_UNTIL.clear()

    def tearDown(self):
        _PROVIDER_RETRY_UNTIL.clear()

    def test_coinbase_minute_transport_stays_on_its_exact_public_endpoint(self):
        url = "https://api.exchange.coinbase.com/products/BTC-USD/candles?granularity=60"
        rows = [[1788393600, 99, 103, 100, 102, 10]]
        with patch("quant_news_monitor.portfolio_chart.urllib.request.urlopen", side_effect=[URLError("interrupted"), Response(rows)]) as opener, \
             patch("quant_news_monitor.portfolio_chart.time.sleep"):
            self.assertEqual(_request_json(url, timeout_seconds=12), rows)
        self.assertEqual([call.args[0].full_url for call in opener.call_args_list], [url, url])
        for invalid in [url.replace("BTC-USD", "ETH-USD"), url.replace("api.exchange.coinbase.com", "example.com"),
                        url.replace("https://", "http://"), url.replace("https://", "https://secret@")]:
            with self.subTest(url=invalid), patch("quant_news_monitor.portfolio_chart.urllib.request.urlopen") as opener:
                with self.assertRaises(ValueError):
                    _request_json(invalid, timeout_seconds=12)
                opener.assert_not_called()

    def test_ssl_eof_uses_same_provider_backup_without_changing_chart_parameters(self):
        eof = URLError(ssl.SSLEOFError(8, "UNEXPECTED_EOF_WHILE_READING"))
        with patch("quant_news_monitor.portfolio_chart.urllib.request.urlopen", side_effect=[eof, Response()]) as opener, \
             patch("quant_news_monitor.portfolio_chart.time.sleep"):
            result = _request_json(URL, timeout_seconds=12)
        self.assertIn("chart", result)
        self.assertEqual(opener.call_count, 2)
        self.assertEqual(opener.call_args_list[1].args[0].full_url, URL.replace("query1.", "query2."))
        self.assertNotIn("context", opener.call_args.kwargs)

    def test_incomplete_read_is_retried_but_attempts_are_bounded(self):
        with patch("quant_news_monitor.portfolio_chart.urllib.request.urlopen", return_value=Response(error=http.client.IncompleteRead(b"{"))) as opener, \
             patch("quant_news_monitor.portfolio_chart.time.sleep"):
            with self.assertRaisesRegex(ChartDataUnavailable, "连接暂时中断"):
                _request_json(URL, timeout_seconds=12)
        self.assertEqual(opener.call_count, 3)

    def test_certificate_validation_failure_never_uses_a_backup_or_insecure_context(self):
        error = URLError(ssl.SSLCertVerificationError(1, "CERTIFICATE_VERIFY_FAILED"))
        with patch("quant_news_monitor.portfolio_chart.urllib.request.urlopen", side_effect=error) as opener:
            with self.assertRaisesRegex(ChartDataUnavailable, "证书验证失败"):
                _request_json(URL, timeout_seconds=12)
        self.assertEqual(opener.call_count, 1)

    def test_rate_and_access_limits_do_not_trigger_endpoint_rotation(self):
        for status in (401, 403, 429, 503):
            with self.subTest(status=status):
                _PROVIDER_RETRY_UNTIL.clear()
                error = HTTPError(URL, status, "limited", {"Retry-After": "120"}, None)
                with patch("quant_news_monitor.portfolio_chart.urllib.request.urlopen", side_effect=error) as opener:
                    with self.assertRaises(ChartDataUnavailable) as caught:
                        _request_json(URL, timeout_seconds=12)
                self.assertEqual(opener.call_count, 1)
                self.assertEqual(caught.exception.retry_after_seconds, 120)

    def test_server_failure_retries_but_not_missing_symbols(self):
        with patch("quant_news_monitor.portfolio_chart.urllib.request.urlopen", side_effect=[HTTPError(URL, 502, "bad gateway", {}, None), Response()]) as opener, \
             patch("quant_news_monitor.portfolio_chart.time.sleep"):
            _request_json(URL, timeout_seconds=12)
        self.assertEqual(opener.call_count, 2)
        with patch("quant_news_monitor.portfolio_chart.urllib.request.urlopen", side_effect=HTTPError(URL, 404, "not found", {}, None)) as opener:
            with self.assertRaisesRegex(ChartDataUnavailable, "404"):
                _request_json(URL, timeout_seconds=12)
        self.assertEqual(opener.call_count, 1)

    def test_invalid_json_can_recover_but_oversized_responses_cannot(self):
        invalid = Response()
        invalid.raw = b'{"chart":'
        with patch("quant_news_monitor.portfolio_chart.urllib.request.urlopen", side_effect=[invalid, Response()]), \
             patch("quant_news_monitor.portfolio_chart.time.sleep"):
            self.assertIn("chart", _request_json(URL, timeout_seconds=12))
        oversized = Response()
        oversized.raw = b"x" * 3_000_001
        with patch("quant_news_monitor.portfolio_chart.urllib.request.urlopen", return_value=oversized) as opener:
            with self.assertRaisesRegex(ValueError, "响应过大"):
                _request_json(URL, timeout_seconds=12)
        self.assertEqual(opener.call_count, 1)

    def test_valid_json_with_wrong_shape_is_a_provider_failure_not_a_bad_user_request(self):
        with patch("quant_news_monitor.portfolio_chart.urllib.request.urlopen", return_value=Response([1, 2])) as opener:
            with self.assertRaisesRegex(ChartDataUnavailable, "格式无效"):
                _request_json(URL, timeout_seconds=12)
        self.assertEqual(opener.call_count, 1)

    def test_retry_budget_exhaustion_does_not_start_another_request(self):
        with patch("quant_news_monitor.portfolio_chart.time.monotonic", side_effect=[0, 0, 0, 30, 30, 30]), \
             patch("quant_news_monitor.portfolio_chart.urllib.request.urlopen", side_effect=TimeoutError()) as opener:
            with self.assertRaises(ChartDataUnavailable):
                _request_json(URL, timeout_seconds=12)
        self.assertEqual(opener.call_count, 1)

    def test_rate_limit_is_shared_across_yahoo_nodes_and_symbols(self):
        with patch("quant_news_monitor.portfolio_chart.urllib.request.urlopen",
                   side_effect=HTTPError(URL, 429, "limited", {"Retry-After": "120"}, None)) as opener:
            with self.assertRaises(ChartDataUnavailable):
                _request_json(URL, timeout_seconds=12)
            with self.assertRaisesRegex(ChartDataUnavailable, "冷却"):
                _request_json(URL.replace("query1", "query2").replace("AAPL", "MSFT"), timeout_seconds=12)
        self.assertEqual(opener.call_count, 1)

    def test_sina_us_jsonp_is_parsed_as_json_never_executed(self):
        rows = [{"d": "2026-10-09 16:00:00", "o": 100, "h": 103, "l": 99, "c": 102}]
        for prefix in ("", "/*<script>location.href='//sina.com';</script>*/\n"):
            response = Response()
            response.raw = (prefix + "stockChart(" + json.dumps(rows) + ");").encode()
            with self.subTest(prefix=prefix), patch("quant_news_monitor.portfolio_chart.urllib.request.urlopen", return_value=response) as opener:
                self.assertEqual(_request_json(SINA_US_URL, timeout_seconds=3), rows)
                self.assertNotIn("context", opener.call_args.kwargs)
        for body in ("otherCallback([]);", "stockChart([]); alert('x');", "stockChart({'d':'invalid JSON'});", "stockChart({});"):
            response = Response()
            response.raw = body.encode()
            with self.subTest(body=body), patch("quant_news_monitor.portfolio_chart.urllib.request.urlopen", return_value=response), \
                 patch("quant_news_monitor.portfolio_chart.time.sleep"):
                with self.assertRaises(ChartDataUnavailable):
                    _request_json(SINA_US_URL, timeout_seconds=3)
            _PROVIDER_RETRY_UNTIL.clear()

    def test_sina_us_endpoint_and_minute_parameters_are_restricted(self):
        for url in (SINA_US_URL.replace("type=1", "type=5"), SINA_US_URL + "&symbol=MSFT",
                    SINA_US_URL.replace("stockChart", "alert"), SINA_US_URL.replace("symbol=AAPL", "symbol=%5EFVX"),
                    SINA_US_URL.replace("https://", "http://"), SINA_US_URL.replace("https://", "https://secret@")):
            with self.subTest(url=url), patch("quant_news_monitor.portfolio_chart.urllib.request.urlopen") as opener:
                with self.assertRaises(ValueError):
                    _request_json(url, timeout_seconds=3)
                opener.assert_not_called()


if __name__ == "__main__":
    unittest.main()
