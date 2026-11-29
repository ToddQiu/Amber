import base64
import io
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from openpyxl import Workbook

from quant_news_monitor.etf_research import (
    holding_key, holding_type, import_payload, parse_import, parse_weight, save_holdings,
)
from quant_news_monitor.research_ledger import ResearchLedger


CSV = b"as of 10/05/2026\n% of Net Assets,Ticker,Name\n3.40,TEST,Test Company\n0.00,,CASH\n-0.02,,OTHER PAYABLE & RECEIVABLES\n0.03,NQZ6 Index,NASDAQ 100 E-MINI DEC26\n\"Legal footer\"\n"


class EtfImportTests(unittest.TestCase):
    def test_csv_keeps_cash_future_negative_and_original_weights(self):
        fund = parse_import(CSV, "bug.csv", symbol="BUG")["BUG"]
        self.assertEqual(fund["as_of"], "2026-10-05")
        self.assertEqual([row["type"] for row in fund["holdings"]], ["stock", "cash", "other", "future"])
        self.assertEqual([row["weight"] for row in fund["holdings"]], [3.4, 0, -.02, .03])
        self.assertEqual(fund["holdings"][2]["raw_weight"], "-0.02")
        self.assertAlmostEqual(sum(row["weight"] for row in fund["holdings"]), 3.41)

    def test_excel_reads_all_three_sheets_and_summary_dates_sources(self):
        workbook = Workbook()
        summary = workbook.active
        summary.title = "日期和来源汇总"
        for symbol, day in (("IGV", 2), ("XSW", 5), ("WCLD", 5)):
            summary.append([symbol, f"2026/10/{day}", f"https://example.com/{symbol}"])
            sheet = workbook.create_sheet(f"{symbol} 完整持仓")
            sheet.append(["公司", "代碼", "權重(%)"])
            sheet.append(["Company A", "TEST", .014])
            sheet["C2"].number_format = "0.00%"
            sheet.append(["现金", "USD", -.01])
        data = io.BytesIO()
        workbook.save(data)
        funds = parse_import(data.getvalue(), "holdings.xlsx")
        self.assertEqual(set(funds), {"IGV", "XSW", "WCLD"})
        self.assertEqual(funds["IGV"]["as_of"], "2026-10-02")
        self.assertEqual(funds["WCLD"]["source_urls"], ["https://example.com/WCLD"])
        self.assertAlmostEqual(funds["XSW"]["holdings"][0]["weight"], 1.4)
        self.assertEqual(funds["XSW"]["holdings"][0]["raw_weight"], "0.014")
        self.assertEqual(funds["XSW"]["holdings"][1]["weight"], -.01)

    def test_missing_dates_or_weights_do_not_turn_into_today_or_zero(self):
        for data in (b"Name,Ticker,Weight\nTest,TEST,1", b"as of 10/05/2026\nName,Ticker,Weight\nTest,TEST,"):
            with self.subTest(data=data), self.assertRaises(ValueError):
                parse_import(data, "bug.csv", symbol="BUG")
        with self.assertRaises(ValueError):
            parse_import(CSV, "bug.csv", symbol="BUG", as_of="2026-10-02")
        for invalid in (None, "nan", "inf", "N/A", True):
            with self.subTest(value=invalid), self.assertRaises(ValueError):
                parse_weight(invalid)

    def test_weight_units_are_not_inferred_from_magnitude(self):
        self.assertEqual(parse_weight(.014), .014)
        self.assertAlmostEqual(parse_weight(.014, "0.00%"), 1.4)
        self.assertEqual(parse_weight("0.014%"), .014)
        self.assertEqual(parse_weight("0.00"), 0)

    def test_identity_respects_market_and_share_class(self):
        self.assertEqual(holding_key("4704 JP", "stock"), holding_key("4704.T", "stock"))
        self.assertEqual(holding_key("053800 KS", "stock"), holding_key("053800.KS", "stock"))
        self.assertNotEqual(holding_key("ABC", "stock"), holding_key("ABC LN", "stock"))
        self.assertNotEqual(holding_key("GOOG", "stock"), holding_key("GOOGL", "stock"))
        self.assertEqual(holding_key("USD", "cash"), "")
        self.assertEqual(holding_key("???", "stock"), "")
        self.assertEqual(holding_type("Future PLC", "FUTR"), "stock")
        self.assertEqual(holding_type("Index Company", "IDX", "Equity"), "stock")

    def test_import_merges_without_losing_existing_funds_and_is_idempotent(self):
        with TemporaryDirectory() as directory:
            ledger = ResearchLedger(Path(directory) / "research.db")
            first = save_holdings(ledger, parse_import(CSV, "bug.csv", symbol="BUG"))
            repeated = save_holdings(ledger, parse_import(CSV, "bug.csv", symbol="BUG"))
            self.assertEqual(first["input_id"], repeated["input_id"])
            second = import_payload(ledger, {"filename": "wcld.csv", "symbol": "WCLD", "data": base64.b64encode(CSV).decode()})
            snapshot = ledger.input_detail(second["input_id"])
            self.assertEqual(second["version"], 2)
            self.assertEqual(set(snapshot["payload"]["funds"]), {"BUG", "WCLD"})
            self.assertEqual(set(ledger.input_detail(first["input_id"])["payload"]["funds"]), {"BUG"})

    def test_invalid_file_is_rejected_before_persistence(self):
        for data, filename in ((b"not a zip", "test.xlsx"), (CSV, "test.exe"), (b"x" * 1_000_001, "bug.csv")):
            with self.subTest(filename=filename), self.assertRaises(ValueError):
                parse_import(data, filename, symbol="BUG")

    def test_official_sheet_header_date_and_separated_legal_footer(self):
        workbook = Workbook()
        sheet = workbook.active
        sheet.title = "holdings"
        for row in [["Ticker Symbol:", "XSW"], ["Holdings:", "As of 05-Oct-2026"], ["Name", "Ticker", "Weight"],
                    ["Stock", "TEST", 1.099066], ["US DOLLAR", "-", -.001075], [],
                    ["Legal disclosure, not a stock row"]]:
            sheet.append(row)
        data = io.BytesIO()
        workbook.save(data)
        fund = parse_import(data.getvalue(), "issuer.xlsx")["XSW"]
        self.assertEqual(fund["as_of"], "2026-10-05")
        self.assertEqual(len(fund["holdings"]), 2)
        self.assertEqual(fund["holdings"][1]["type"], "cash")
        self.assertEqual(fund["holdings"][1]["weight"], -.001075)

    def test_holdings_date_is_not_confused_with_inception_date(self):
        csv = b'Fund Holdings as of,"Oct 02, 2026"\nInception Date,"Jul 10, 2001"\nTicker,Name,Asset Class,Weight (%)\nTEST,Test Company,Equity,2.50\n'
        self.assertEqual(parse_import(csv, "igv.csv", symbol="IGV")["IGV"]["as_of"], "2026-10-02")

    def test_official_bug_fixture_has_30_stocks_and_33_rows(self):
        path = Path(__file__).parents[1] / "data/research_sources/etf/bug_full-holdings_20261005.csv"
        if not path.exists():
            self.skipTest("Official CSV is a local research input, not packaged test data")
        holdings = parse_import(path.read_bytes(), path.name, symbol="BUG")["BUG"]["holdings"]
        self.assertEqual(len(holdings), 33)
        self.assertEqual(sum(row["type"] == "stock" for row in holdings), 30)
        self.assertAlmostEqual(sum(row["weight"] for row in sorted((r for r in holdings if r["type"] == "stock"), key=lambda r: -r["weight"])[:10]), 64.36)


if __name__ == "__main__":
    unittest.main()
