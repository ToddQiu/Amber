import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.error import HTTPError

from quant_news_monitor.etf_issuers import fetch_issuer_fund
from quant_news_monitor.etf_research import latest_holdings, save_holdings
from quant_news_monitor.etf_sources import load_etf
from quant_news_monitor.research_ledger import ResearchLedger


class Http:
    def __init__(self, payloads):
        self.payloads = payloads
        self.urls = []

    def fetch(self, url, **kwargs):
        self.urls.append(url)
        result = self.payloads(url) if callable(self.payloads) else self.payloads
        if isinstance(result, Exception):
            raise result
        return result.encode() if isinstance(result, str) else result


SOXL = '''Direxion Daily Semiconductor Bull 3X ETF
SOXL
"TradeDate","AccountTicker","SecurityDescription","StockTicker","Cusip","HoldingsPercent"
"2026-11-27","SOXL","NVIDIA CORP","NVDA","67066G104","30"
"2026-11-27","SOXL","SEMICONDUCTOR INDEX SWAP","","SWAP","270"
"2026-11-27","SOXL","CASH","","CASH","50"
'''
BUG = '''Global X Cybersecurity ETF
Fund Holdings Data as of 11/27/2026
% of Net Assets,Ticker,Name,SEDOL,Market Price ($),Shares Held,Market Value ($)
99.9,NET,CLOUDFLARE INC,A,1,1,1
0.14,,CASH,,1,1,1
-0.04,,OTHER PAYABLE & RECEIVABLES,,1,1,1
'''
GDXU = '''<span>GDXU</span><p>3X Leveraged Exposure GDXJ</p>
<ul class='index-components'><li><strong>77.51%</strong> VANECK GOLD MINERS ETF</li>
<li><strong>22.49%</strong> VANECK JUNIOR GOLD MINERS</li></ul>
<p>Components as of SOD 11/27/2026</p>'''
AIPO = '''<section data-slug="aipo">Data as of 11/30/2026</section>
<table id="table-full-holdings"><tr><th>Ticker</th><th>Name</th><th>CUSIP</th><th>ETF Weight</th><th>Shares</th></tr>
<tr><td>NVDA</td><td>NVIDIA</td><td>67066G104</td><td>99.5%</td><td>1</td></tr>
<tr><td></td><td>US Dollars</td><td></td><td>0.5%</td><td>1</td></tr></table>'''
INTW = '''var PRODUCT_ID = 123; var TICKER = "INTW";
var HOLDINGS_URL = "https://knockoutv2.azurewebsites.net/api/ProductHoldings/triggers/When_a_HTTP_request_is_received/invoke" + "?sig=public-page-fixture";'''
INTW_POSITIONS = json.dumps([{"security": "INTC SWAP", "weight": 2.000206},
                             {"security": "US Dollars", "weight": 1.0}]).encode()


class IssuerTests(unittest.TestCase):
    def test_leveraged_weights_stay_exposure_not_asset_coverage(self):
        fund = fetch_issuer_fund("SOXL", Http(SOXL), "2026-11-27")
        self.assertEqual(fund["weight_basis"], "notional_exposure")
        self.assertEqual(fund["weight_total_pct"], 350)
        self.assertIsNone(fund["coverage_pct"])
        self.assertEqual([r["type"] for r in fund["holdings"]], ["stock", "swap", "cash"])
        self.assertEqual(fund["holdings"][1]["key"], "")

    def test_soxl_rejects_wrong_product_mixed_dates_and_future_disclosure(self):
        for raw in (SOXL.replace('"SOXL",', '"SOXS",', 1),
                    SOXL.replace('"2026-11-27",', '"2026-11-26",', 1),
                    SOXL.replace('2026-11-27', '2026-11-28')):
            with self.subTest(raw=raw[:45]), self.assertRaises(ValueError):
                fetch_issuer_fund("SOXL", Http(raw), "2026-11-27")

    def test_intw_uses_published_date_and_keeps_swap_separate_from_intc_stock(self):
        http = Http(lambda url: INTW if url.endswith("/intw/") else json.dumps({"Ticker": "INTW", "NavDate": "2026-11-25"}))
        with patch("quant_news_monitor.etf_issuers._intw_post", return_value=INTW_POSITIONS) as post:
            fund = fetch_issuer_fund("INTW", http, "2026-11-27")
        self.assertEqual(post.call_args.args[1], "2026-11-25")
        self.assertAlmostEqual(fund["holdings"][0]["weight"], 200.0206)
        self.assertEqual(fund["holdings"][0]["type"], "swap")
        self.assertEqual(fund["holdings"][0]["key"], "")
        self.assertEqual(fund["holdings"][1]["weight"], 100)

    def test_intw_rejects_unrelated_endpoint_and_product(self):
        for page in (INTW.replace('"INTW"', '"OTHER"'), INTW.replace("knockoutv2.azurewebsites.net", "example.org")):
            with self.subTest(page=page[:55]), self.assertRaises(ValueError), patch("quant_news_monitor.etf_issuers._intw_post") as post:
                fetch_issuer_fund("INTW", Http(page), "2026-11-27")
            post.assert_not_called()

    def test_gdxu_is_dated_reference_index_not_actual_holdings(self):
        fund = fetch_issuer_fund("GDXU", Http(GDXU), "2026-11-27")
        self.assertEqual(fund["weight_basis"], "index_reference")
        self.assertEqual([r["symbol"] for r in fund["holdings"]], ["GDX", "GDXJ"])
        self.assertIsNone(fund["coverage_pct"])
        self.assertEqual(fund["weight_total_pct"], 100)
        with self.assertRaises(ValueError):
            fetch_issuer_fund("GDXU", Http(GDXU), "2026-11-26")

    def test_bug_uses_previous_business_day_only_after_404(self):
        missing = OSError("unpublished")
        missing.__cause__ = HTTPError("https://assets.globalxetfs.com/", 404, "not found", {}, None)
        http = Http(lambda url: missing if "20261130" in url else BUG.replace("\n", "\r\n"))
        fund = fetch_issuer_fund("BUG", http, "2026-11-30")
        self.assertEqual(len(http.urls), 2)
        self.assertIn("20261127", http.urls[-1])
        self.assertAlmostEqual(fund["coverage_pct"], 100)
        self.assertEqual(fund["holdings"][-1]["weight"], -0.04)
        self.assertEqual(fund["holdings"][-1]["type"], "other")
        unavailable = OSError("rate limited")
        unavailable.__cause__ = HTTPError("https://assets.globalxetfs.com/", 429, "rate limit", {}, None)
        http = Http(unavailable)
        with self.assertRaises(OSError):
            fetch_issuer_fund("BUG", http, "2026-11-30")
        self.assertEqual(len(http.urls), 1)

    def test_bug_rejects_wrong_fund_and_wrong_disclosure_date(self):
        for raw in (BUG.replace("Cybersecurity", "Other"), BUG.replace("11/27/2026", "11/26/2026")):
            with self.subTest(raw=raw[:45]), self.assertRaises(ValueError):
                fetch_issuer_fund("BUG", Http(raw), "2026-11-27")

    def test_aipo_preserves_disclosure_date_and_rejects_future_file(self):
        with self.assertRaisesRegex(ValueError, "尚未到达"):
            fetch_issuer_fund("AIPO", Http(AIPO), "2026-11-29")
        fund = fetch_issuer_fund("AIPO", Http(AIPO), "2026-11-30")
        self.assertEqual(fund["as_of"], "2026-11-30")
        self.assertEqual(fund["weight_basis"], "net_assets")
        self.assertEqual(fund["coverage_pct"], 100)

    def test_failed_refresh_retains_existing_official_snapshot(self):
        with TemporaryDirectory() as temp:
            ledger = ResearchLedger(Path(temp) / "research.db")
            old = fetch_issuer_fund("AIPO", Http(AIPO.replace("11/30/2026", "11/27/2026")), "2026-11-27")
            save_holdings(ledger, {"AIPO": old})
            with patch("quant_news_monitor.etf_sources._http.fetch", side_effect=OSError("offline")), \
                    patch("quant_news_monitor.etf_sources.fetch_issuer_fund", side_effect=ValueError("未来披露日期")):
                result = load_etf(ledger, "AIPO")
            # Returned copy carries staleness marking and industry labels;
            # the retained snapshot itself is unchanged.
            fund = {k: v for k, v in result["fund"].items()
                    if k not in ("age_days", "stale", "expired", "disclosure_status",
                                 "disclosure_label", "disclosure")}
            fund["holdings"] = [{k: v for k, v in row.items()
                                 if k not in ("sector", "industry")}
                                for row in fund["holdings"]]
            self.assertEqual(fund, old)
            self.assertEqual(latest_holdings(ledger)["version"], 1)
            self.assertTrue(any("未来披露日期" in warning
                                for warning in result["warnings"]))

    def test_foreign_fund_research_does_not_classify_exposure_as_stock_assets(self):
        from quant_news_monitor.instrument_fundamentals import foreign_fund_evidence
        fund = fetch_issuer_fund("SOXL", Http(SOXL), "2026-11-27")
        with patch("quant_news_monitor.etf_issuers.fetch_issuer_fund", return_value=fund), \
                patch("quant_news_monitor.instrument_fundamentals._holdings_classification") as classify:
            evidence = foreign_fund_evidence("SOXL", "2026-11-27")
        classify.assert_not_called()
        self.assertEqual(evidence[0]["coverage"], "notional_exposure")
        self.assertIsNone(evidence[0]["coverage_pct"])


if __name__ == "__main__":
    unittest.main()
