import json
import unittest
import urllib.error
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.parse import quote

from quant_news_monitor.analyzers import RuleAnalyzer
from quant_news_monitor.market_scanner import (
    MARKET_RULES,
    MarketMovementScanner,
    _candidate_from_row,
    _direct_news_url,
    _looks_like_article,
    _hk_company_names,
)
from quant_news_monitor.models import MarketMovement
from quant_news_monitor.storage import NewsStore


class MarketScannerTests(unittest.TestCase):
    def test_failed_market_window_gets_a_second_pass(self) -> None:
        scanner = MarketMovementScanner(RuleAnalyzer())
        first_pass = [OSError("connection dropped") for _ in MARKET_RULES]
        recovered = [[] for _ in MARKET_RULES]

        with (
            patch.object(scanner, "_scan_market", side_effect=first_pass + recovered) as scan,
            patch("quant_news_monitor.market_scanner.time.sleep"),
        ):
            summary = scanner.run()

        self.assertEqual(scan.call_count, len(MARKET_RULES) * 2)
        self.assertEqual(summary.errors, ())

    def test_relative_volume_can_trigger_movement(self) -> None:
        rule = next(item for item in MARKET_RULES if item.market == "US")
        row = [
            "MU",
            "Micron Technology, Inc.",
            140.0,
            3.2,
            5_000_000,
            4.5,
            180_000_000_000,
            "Electronic Technology",
            "NASDAQ",
            "USD",
        ]
        candidate = _candidate_from_row(rule, "NASDAQ:MU", row)
        self.assertIsNotNone(candidate)
        self.assertEqual(candidate.movement_type, "volume")
        self.assertGreater(candidate.intensity_score, 0)

    def test_focus_symbols_only_scans_samsung_and_hynix(self) -> None:
        scanner = MarketMovementScanner(
            RuleAnalyzer(),
            max_per_market=1,
            focus_symbols={"KR": {"005930.KS", "000660.KS"}},
        )
        korean_rule = next(item for item in MARKET_RULES if item.market == "KR")
        rows = [
            (
                "KRX:005930",
                ["005930", "Samsung Electronics", 266_250, 4.2, 2_000_000, 2.1, 1_500_000_000_000_000, "Technology", "KRX", "KRW"],
            ),
            (
                "KRX:000660",
                ["000660", "SK hynix", 1_737_000, -3.5, 800_000, 2.4, 1_200_000_000_000_000, "Technology", "KRX", "KRW"],
            ),
            (
                "KRX:035420",
                ["035420", "NAVER", 300_000, 8.0, 900_000, 3.0, 50_000_000_000_000, "Technology", "KRX", "KRW"],
            ),
        ]

        with patch.object(scanner, "_request_rows", return_value=rows):
            candidates = scanner._scan_market(korean_rule)

        self.assertEqual({item.symbol for item in candidates}, {"005930", "000660"})
        self.assertEqual([rule.market for rule in scanner._active_rules()], ["KR"])

    def test_focused_request_keeps_etfs_and_checks_every_exchange(self) -> None:
        scanner = MarketMovementScanner(
            RuleAnalyzer(),
            focus_symbols={"US": {"MU", "GDXU"}},
        )
        us_rule = next(item for item in MARKET_RULES if item.market == "US")

        class Response:
            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return None

            @staticmethod
            def read(_limit):
                return b'{"data": []}'

        with patch(
            "quant_news_monitor.market_scanner.urllib.request.urlopen",
            return_value=Response(),
        ) as urlopen:
            scanner._request_rows(us_rule, "change", "desc")

        request = urlopen.call_args.args[0]
        payload = json.loads(request.data.decode("utf-8"))
        filter_fields = {item["left"] for item in payload["filter"]}
        self.assertNotIn("type", filter_fields)
        self.assertNotIn("market_cap_basic", filter_fields)
        self.assertIn("NASDAQ:GDXU", payload["symbols"]["tickers"])
        self.assertIn("NYSE:GDXU", payload["symbols"]["tickers"])
        self.assertIn("AMEX:GDXU", payload["symbols"]["tickers"])

    def test_hong_kong_scan_uses_current_chinese_names_without_changing_other_markets(self) -> None:
        scanner = MarketMovementScanner(RuleAnalyzer(), focus_symbols={"HK": {"830"}})

        class Response:
            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return None

            @staticmethod
            def read(_limit):
                row = ["830", "China State Construction Development Holdings Limited", 5.0, 9.2, 5000000, 4.5, 5000000000, "Construction", "HKEX", "HKD"]
                return json.dumps({"data": [{"s": "HKEX:830", "d": row}]}, ensure_ascii=False).encode("utf-8")

        for rule, language in zip(MARKET_RULES, ("zh", "en", "en", "ko")):
            with self.subTest(market=rule.market), patch(
                "quant_news_monitor.market_scanner.urllib.request.urlopen", return_value=Response()
            ) as urlopen:
                rows = scanner._request_rows(rule, "change", "desc")
                payload = json.loads(urlopen.call_args.args[0].data)
                self.assertEqual(payload["options"]["lang"], language)
                self.assertEqual(urlopen.call_count, 1)
                if rule.market == "HK":
                    self.assertIn("HKEX:830", payload["symbols"]["tickers"])
                    with patch.object(scanner, "_request_rows", return_value=rows), patch(
                        "quant_news_monitor.market_scanner._hk_company_names", return_value={"830": "中國建築興業"}
                    ) as names:
                        candidate = scanner._scan_market(rule)[0]
                    self.assertEqual(candidate.name, "中國建築興業")
                    self.assertEqual(candidate.symbol, "830")
                    self.assertEqual(candidate.change_pct, 9.2)
                    names.assert_called_once()

    def test_hk_name_directory_is_code_based_and_cached_not_fuzzy_translated(self) -> None:
        _hk_company_names.cache_clear()
        self.addCleanup(_hk_company_names.cache_clear)

        class Response:
            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return None

            @staticmethod
            def read(_limit):
                return json.dumps([
                    {"c": "00918", "n": "龍翼航空科技"}, {"c": "02309", "n": "大象未來集團"},
                    {"c": "00700", "n": "騰訊控股"}, {"c": "KEEP", "n": "不匹配"},
                    {"c": "00000", "n": "无效"}, {"c": "00830", "n": " "}, None
                ], ensure_ascii=False).encode("utf-8")

        with patch("quant_news_monitor.market_scanner.urllib.request.urlopen", return_value=Response()) as source:
            names = _hk_company_names(1, 15)
            self.assertEqual(names, {"918": "龍翼航空科技", "2309": "大象未來集團", "700": "騰訊控股"})
            self.assertEqual(_hk_company_names(1, 15), names)
            self.assertEqual(source.call_count, 1)
            _hk_company_names(2, 15)
            self.assertEqual(source.call_count, 2)

    def test_hk_names_failure_keeps_quotes_and_does_not_retry_each_row(self) -> None:
        _hk_company_names.cache_clear()
        self.addCleanup(_hk_company_names.cache_clear)
        scanner = MarketMovementScanner(RuleAnalyzer(), focus_symbols={"HK": {"830"}})
        rule = next(item for item in MARKET_RULES if item.market == "HK")
        row = ["830", "Original company name", 5.0, 9.2, 5000000, 4.5, 5000000000, "Construction", "HKEX", "HKD"]
        with patch.object(scanner, "_request_rows", return_value=[("HKEX:830", row)]), patch(
            "quant_news_monitor.market_scanner.urllib.request.urlopen", side_effect=urllib.error.URLError("offline")
        ) as source, self.assertLogs("quant_news_monitor.market_scanner", level="WARNING"):
            first = scanner._scan_market(rule)[0]
            second = scanner._scan_market(rule)[0]
        self.assertEqual(first.name, "Original company name")
        self.assertEqual(second.symbol, "830")
        self.assertEqual(source.call_count, 1)

    def test_bing_redirect_is_unwrapped_to_publisher(self) -> None:
        publisher = "https://www.reuters.com/technology/example/"
        redirect = f"https://www.bing.com/news/apiclick.aspx?url={quote(publisher, safe='')}"
        self.assertEqual(_direct_news_url(redirect), publisher)

    def test_quote_page_is_not_treated_as_evidence_article(self) -> None:
        self.assertFalse(
            _looks_like_article(
                "https://finance.yahoo.com/quote/MU/latest-news/",
                "Micron Technology, Inc.",
            )
        )
        self.assertTrue(
            _looks_like_article(
                "https://www.reuters.com/technology/micron-expands-memory-output-2026-08-23/",
                "Micron expands memory output",
            )
        )

    def test_latest_scan_is_persisted(self) -> None:
        with TemporaryDirectory() as temp_dir:
            store = NewsStore(Path(temp_dir) / "monitor.db")
            now = datetime.now(timezone.utc)
            movement = MarketMovement(
                scan_id=now.isoformat(),
                detected_at=now,
                market="US",
                symbol="MU",
                name="Micron Technology",
                exchange="NASDAQ",
                sector="Technology",
                currency="USD",
                price=140.0,
                change_pct=9.2,
                volume=5_000_000,
                relative_volume=3.4,
                market_cap=180_000_000_000,
                movement_type="price_volume",
                intensity_score=64.0,
                reason_category="capacity",
                reason_summary="最可能由投资扩产驱动。",
                confidence=0.72,
                evidence_title="Micron expands capacity",
                evidence_url="https://example.com/micron",
                evidence_source="example.com",
                evidence_published_at=now,
            )
            self.assertEqual(store.save_market_movements([movement]), 1)
            newer_cn = replace(
                movement,
                scan_id="2026-08-24T01:00:00+00:00",
                market="CN",
                symbol="300864",
                name="南大环境",
                exchange="SZSE",
                currency="CNY",
            )
            self.assertEqual(store.save_market_movements([newer_cn]), 1)
            latest = store.latest_market_movements()
            by_market = {item["market"]: item for item in latest}
            self.assertEqual(by_market["US"]["symbol"], "MU")
            self.assertEqual(by_market["US"]["direction"], "up")
            self.assertEqual(by_market["CN"]["symbol"], "300864")
            self.assertEqual(by_market["US"]["evidence_url"], "https://example.com/micron")


if __name__ == "__main__":
    unittest.main()
