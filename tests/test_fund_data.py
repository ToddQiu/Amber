import json
import unittest
from unittest.mock import patch

from quant_news_monitor.fund_data import (
    fetch_china_fund_history,
    fetch_china_fund_quote,
    search_china_funds,
)


class FakeResponse:
    def __init__(self, payload: dict):
        self.raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, traceback):
        return False

    def read(self, limit: int) -> bytes:
        return self.raw[:limit]


class FundDataTests(unittest.TestCase):
    def test_search_returns_normalized_public_funds(self) -> None:
        payload = {
            "ErrCode": 0,
            "Datas": [
                {
                    "CODE": "110022",
                    "NAME": "易方达消费行业股票",
                    "FundBaseInfo": {
                        "FCODE": "110022",
                        "SHORTNAME": "易方达消费行业股票",
                        "FTYPE": "股票型",
                        "JJGS": "易方达基金",
                        "DWJZ": 2.962,
                        "FSRQ": "2026-09-04",
                        "ISBUY": "1",
                    },
                }
            ],
        }
        with patch(
            "quant_news_monitor.fund_data.urllib.request.urlopen",
            return_value=FakeResponse(payload),
        ) as request:
            results = search_china_funds("易方达")

        self.assertEqual(results[0]["code"], "110022")
        self.assertEqual(results[0]["fund_type"], "股票型")
        self.assertEqual(results[0]["latest_nav"], 2.962)
        self.assertTrue(results[0]["purchasable"])
        self.assertIn("key=%E6%98%93%E6%96%B9%E8%BE%BE", request.call_args.args[0].full_url)

    def test_quote_uses_two_confirmed_nav_records(self) -> None:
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

        self.assertEqual(quote["price"], 2.962)
        self.assertEqual(quote["previous_close"], 2.922)
        self.assertAlmostEqual(quote["change_pct"], 1.368925, places=5)
        self.assertEqual(quote["nav_date"], "2026-09-04")
        self.assertEqual(quote["price_label"], "已确认净值")
        self.assertIn("110022", quote["source_url"])

    def test_invalid_fund_code_is_rejected(self) -> None:
        with self.assertRaisesRegex(ValueError, "6 位数字"):
            fetch_china_fund_quote("ABC")

    def test_history_returns_ascending_nav_points_and_period_stats(self) -> None:
        payload = {
            "ErrCode": 0,
            "Data": {
                "LSJZList": [
                    {"FSRQ": "2026-09-04", "DWJZ": "3.0000", "JZZZL": "2.04"},
                    {"FSRQ": "2026-09-03", "DWJZ": "2.9400", "JZZZL": "-0.34"},
                    {"FSRQ": "2026-09-02", "DWJZ": "2.9500", "JZZZL": "0.68"},
                ]
            },
        }
        with patch(
            "quant_news_monitor.fund_data.urllib.request.urlopen",
            return_value=FakeResponse(payload),
        ) as request:
            history = fetch_china_fund_history("110022", "3m")

        self.assertEqual(history["kind"], "nav")
        self.assertEqual(history["points"][0]["date"], "2026-09-02")
        self.assertEqual(history["points"][-1]["nav"], 3.0)
        self.assertEqual(history["stats"]["high"], 3.0)
        self.assertEqual(history["stats"]["low"], 2.94)
        self.assertAlmostEqual(history["stats"]["change_pct"], 1.6949, places=4)
        self.assertEqual(request.call_count, 4)
        requested_urls = [call.args[0].full_url for call in request.call_args_list]
        self.assertTrue(all("pageSize=20" in url for url in requested_urls))
        self.assertTrue(any("pageIndex=4" in url for url in requested_urls))


if __name__ == "__main__":
    unittest.main()
