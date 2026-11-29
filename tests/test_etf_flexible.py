import io
import json
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from openpyxl import Workbook
from quant_news_monitor.etf_research import parse_import, save_holdings, latest_holdings
from quant_news_monitor.etf_sources import load_etf
from quant_news_monitor.research_ledger import ResearchLedger

CSV = b'Fund Holdings as of,"Oct 15, 2026"\nTicker,Name,Asset Class,Weight (%)\nAAA,Test,Equity,99.5\nUSD,USD CASH,Cash,.5\n'


class FlexibleEtfTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.ledger = ResearchLedger(Path(self.temp.name) / "research.db")

    def test_arbitrary_symbol_csv_and_single_sheet_import(self):
        self.assertEqual(parse_import(CSV, "a.csv", symbol="soxx")["SOXX"]["symbol"], "SOXX")
        book = Workbook()
        book.active.title = "Holdings"
        book.active.append(["Name", "Ticker", "Weight"])
        book.active.append(["Test", "AAA", 99.5])
        buffer = io.BytesIO()
        book.save(buffer)
        fund = parse_import(buffer.getvalue(), "a.xlsx", symbol="QQQ", as_of="2026-10-15")["QQQ"]
        self.assertEqual(fund["holdings"][0]["weight"], 99.5)

    def test_concurrent_imports_preserve_both_symbols(self):
        funds = [parse_import(CSV, "a.csv", symbol=s) for s in ("SOXX", "SPY", "QQQ")]
        with ThreadPoolExecutor(3) as pool:
            list(pool.map(lambda f: save_holdings(self.ledger, f), funds))
        self.assertEqual(set(latest_holdings(self.ledger)["payload"]["funds"]), {"SOXX", "SPY", "QQQ"})

    def test_uppercase_metadata_sheet_is_not_an_etf(self):
        book = Workbook()
        book.active.title = "SUMMARY"
        book.active.append(["Document", "ETF holdings"])
        sheet = book.create_sheet("QQQ")
        sheet.append(["Name", "Ticker", "Weight"])
        sheet.append(["Test", "AAA", 10])
        buffer = io.BytesIO()
        book.save(buffer)
        self.assertEqual(set(parse_import(buffer.getvalue(), "a.xlsx", as_of="2026-10-15")), {"QQQ"})

    def test_loader_retains_newer_import_and_checks_etf_identity(self):
        newer = parse_import(CSV.replace(b"15,", b"16,"), "a.csv", symbol="SOXX")
        save_holdings(self.ledger, newer)
        wrong = json.dumps({"chart":{"result":[{"meta":{"symbol":"MSFT","instrumentType":"EQUITY"}}]}}).encode()
        with patch("quant_news_monitor.etf_sources._http.fetch", side_effect=[wrong, CSV]):
            result = load_etf(self.ledger, "SOXX")
        self.assertIsNone(result["market"])
        self.assertEqual(result["fund"]["as_of"], "2026-10-16")
        self.assertEqual(len(result["warnings"]), 2)
        self.assertEqual(latest_holdings(self.ledger)["version"], 1)

    def test_loader_network_failure_preserves_snapshot(self):
        save_holdings(self.ledger, parse_import(CSV, "a.csv", symbol="SOXX"))
        with patch("quant_news_monitor.etf_sources._http.fetch", side_effect=OSError("offline")):
            result = load_etf(self.ledger, "SOXX")
        self.assertEqual(len(result["fund"]["holdings"]), 2)
        self.assertIsNone(result["market"])
        self.assertEqual(latest_holdings(self.ledger)["version"], 1)

    def test_official_success_is_idempotent_and_keeps_provenance(self):
        market = json.dumps({"chart":{"result":[{"meta":{"symbol":"SOXX","instrumentType":"ETF"}}]}}).encode()
        with patch("quant_news_monitor.etf_sources._http.fetch", side_effect=[market, CSV, market, CSV]):
            first = load_etf(self.ledger, "SOXX")
            second = load_etf(self.ledger, "SOXX")
        self.assertEqual(first["fund"], second["fund"])
        self.assertEqual(first["fund"]["coverage"], "full")
        self.assertTrue(first["fund"]["source_url"].startswith("https://www.ishares.com/"))
        self.assertEqual(latest_holdings(self.ledger)["version"], 1)

    def test_invalid_input_never_makes_network_request(self):
        with patch("quant_news_monitor.etf_sources._http.fetch") as fetch:
            for symbol in ("../foo", "https://example.org", "", "A,B", "A"*20):
                with self.subTest(symbol=symbol), self.assertRaises(ValueError):
                    load_etf(self.ledger, symbol)
            fetch.assert_not_called()


if __name__ == "__main__":
    unittest.main()
