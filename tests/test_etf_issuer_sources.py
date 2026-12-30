import io
import json
import unittest
import urllib.error
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from quant_news_monitor.etf_issuers import fetch_issuer_fund
from quant_news_monitor.etf_research import latest_holdings, save_holdings
from quant_news_monitor.etf_sources import _enrich_industries, load_etf
from quant_news_monitor.research_ledger import ResearchLedger


SOXL = b'''Direxion Daily Semiconductor Bull 3X ETF
SOXL
Shares Outstanding:100

"TradeDate","AccountTicker","StockTicker","SecurityDescription","Shares","Price","MarketValue","Cusip","HoldingsPercent"
"11/27/2026 12:00:00 AM","SOXL","AMD","ADVANCED MICRO DEVICES",1,1,1,AMD,65
"11/27/2026 12:00:00 AM","SOXL","","ICESEMI SWAP ASSET LEG",1,1,1,SWAP1,235
"11/27/2026 12:00:00 AM","SOXL","","DREYFUS GOVT CASH",1,1,1,CASH1,85
'''
BUG = b'''Global X Cybersecurity ETF
Fund Holdings Data as of 11/27/2026
% of Net Assets,Ticker,Name,SEDOL,Market Price ($),Shares Held,Market Value ($)
99.9,NET,CLOUDFLARE INC,BJXC5M2,1,1,1
0.2,,CASH,,1,1,1
-0.1,,OTHER PAYABLE & RECEIVABLES,,1,-1,-1
'''
INTW = b'''var PRODUCT_ID = 1122; var TICKER = "INTW";
var HOLDINGS_URL = "https://knockoutv2.azurewebsites.net/api/ProductHoldings/triggers/When_a_HTTP_request_is_received/invoke" + "?api-version=2022-05-01&sig=public-page-token";'''
GDXU = b'''<h4>GDXU</h4><p>3X Leveraged Exposure</p><p>GDX and GDXJ</p>
<ul class='index-components'><li><strong>77.51%</strong> VANECK GOLD MINERS ETF</li><li><strong>22.49%</strong> VANECK JUNIOR GOLD MINERS</li></ul><p>*Index rebalances quarterly. Components as of SOD 11/27/2026, weightings rounded for ease of analysis.</p>'''
AIPO = b'''<a data-slug="aipo"></a>Data as of 11/30/2026.
<table id="table-full-holdings"><tr><th>Ticker</th><th>Name</th><th>CUSIP</th><th>ETF Weight</th><th>Shares</th></tr>
<tr><td>PWR</td><td>Quanta Services Inc</td><td>74762E102</td><td>9.30%</td><td>110,080</td></tr>
<tr><td></td><td>CASH</td><td></td><td>-2.53%</td><td>-123</td></tr></table>'''
ARKK = (b'date,fund,company,ticker,cusip,shares,market value ($),weight (%)\n'
        b'11/27/2026,ARKK,TESLA INC,TSLA,88160R101,1,1,10\n'
        b'11/27/2026,ARKK,COINBASE GLOBAL INC,COIN,19260Q107,1,1,9\n'
        b'11/27/2026,ARKK,OPENAI,,PRIVATE1,1,1,8\n'
        b'11/27/2026,ARKK,GOLDMAN SACHS US TREASURY FUND,,CASH1,1,1,7\n'
        b'11/27/2026,ARKK,EXAMPLE INDEX ETF,EXF,000000001,1,1,6\n'
        + b''.join(b'11/27/2026,ARKK,COMPANY %d,C%d,00000000%d,1,1,5\n' % (i, i, i) for i in range(7))
        + b'11/27/2026,ARKQ,OTHER FUND CO,OTH,000000009,1,1,50\n'
        b'"The data contained herein is for informational purposes only."\n')
TODAY = '2026-11-29'


def http_error(code):
    error = OSError('source unavailable')
    error.__cause__ = urllib.error.HTTPError('https://assets.globalxetfs.com/test', code, 'error', {}, io.BytesIO())
    return error


class IssuerSourceTests(unittest.TestCase):
    def test_semiconductor_swap_estimate_preserves_notional_and_checks_disclosure(self):
        def soxx(day='Nov 25, 2026', count=30):
            head = f'iShares Semiconductor ETF\nFund Holdings as of,"{day}"\nTicker,Name,Asset Class,Weight (%)\n'
            stocks = ''.join(f'S{i},Company {i},Equity,{12 if i == 0 else 3}\n' for i in range(count))
            return (head + stocks + 'USD,Cash,Cash,1\n\n"The content contained herein is owned or licensed by BlackRock"').encode()

        def fetch(proxy):
            return fetch_issuer_fund('SOXL', Mock(fetch=Mock(side_effect=[SOXL,proxy])), TODAY)

        fund = fetch(soxx())
        self.assertEqual(fund['swap_proxy']['as_of'], '2026-11-25')
        self.assertEqual(fund['swap_proxy']['contracts'], 1)
        self.assertEqual(len(fund['holdings']), 3)
        risk = fund['risk_holdings']
        self.assertEqual(len(risk), 31)
        self.assertAlmostEqual(sum(h['weight'] for h in risk), 300)
        self.assertEqual(risk[0]['weight'], 65)
        self.assertAlmostEqual(risk[1]['weight'], 235 * 12 / 99)
        self.assertTrue(all(h['estimated_via'] == 'SOXX' for h in risk[1:]))
        for bad in [soxx(count=29), soxx('Nov 28, 2026'), soxx('Nov 01, 2026'),
                    soxx().replace(b'S1,', b'S2,'), b'other fund', OSError('unavailable')]:
            fallback = fetch(bad)
            self.assertNotIn('swap_proxy', fallback)
            self.assertEqual(fallback['risk_holdings'][1]['key'], 'INDEX:ICESEMIT')

    def test_soxl_raw_notional_weights_and_account_identity(self):
        fund = fetch_issuer_fund('SOXL', Mock(fetch=Mock(return_value=SOXL)), TODAY)
        self.assertEqual(fund['as_of'], '2026-11-27')
        self.assertEqual(fund['weight_basis'], 'notional_exposure')
        self.assertEqual(fund['weight_total_pct'], 385)
        self.assertIsNone(fund['coverage_pct'])
        self.assertEqual([h['type'] for h in fund['holdings']], ['stock', 'swap', 'cash'])
        self.assertEqual([h['key'] for h in fund['holdings']], ['US:AMD', '', ''])
        self.assertEqual([h['key'] for h in fund['risk_holdings']], ['US:AMD', 'INDEX:ICESEMIT'])
        self.assertEqual(sum(h['weight'] for h in fund['risk_holdings']), 300)
        for invalid in (SOXL.replace(b'"SOXL","AMD"', b'"SOXS","AMD"'),
                        SOXL.replace(b'11/27/2026 12:00:00 AM","SOXL","AMD', b'11/26/2026 12:00:00 AM","SOXL","AMD')):
            with self.assertRaises(ValueError):
                fetch_issuer_fund('SOXL', Mock(fetch=Mock(return_value=invalid)), TODAY)

    def test_intw_uses_issuer_product_date_and_keeps_swaps(self):
        http = Mock(fetch=Mock(side_effect=[INTW, b'{"Ticker":"INTW","NavDate":"2026-11-25"}']))
        raw = b'[{"security":"INTC SWAP","weight":2.000206},{"security":"US Dollars","weight":1}]'
        with patch('quant_news_monitor.etf_issuers._intw_post', return_value=raw) as post:
            fund = fetch_issuer_fund('INTW', http, TODAY)
        self.assertEqual(post.call_args.args[1], '2026-11-25')
        self.assertEqual(fund['weight_basis'], 'notional_exposure')
        self.assertIsNone(fund['coverage_pct'])
        self.assertAlmostEqual(fund['weight_total_pct'], 300.0206)
        self.assertEqual([h['type'] for h in fund['holdings']], ['swap', 'cash'])
        self.assertTrue(all(not h['key'] for h in fund['holdings']))
        self.assertEqual(fund['risk_holdings'][0]['key'], 'US:INTC')
        self.assertAlmostEqual(fund['risk_holdings'][0]['weight'], 200.0206)
        self.assertFalse(fund['risk_incomplete'])
        self.assertNotIn('sig=', json.dumps(fund))
        wrong = Mock(fetch=Mock(side_effect=[INTW, b'{"Ticker":"NVDL","NavDate":"2026-11-25"}']))
        with patch('quant_news_monitor.etf_issuers._intw_post') as post, self.assertRaises(ValueError):
            fetch_issuer_fund('INTW', wrong, TODAY)
        post.assert_not_called()

    def test_gdxu_components_are_index_reference_not_equity_holdings(self):
        fund = fetch_issuer_fund('GDXU', Mock(fetch=Mock(return_value=GDXU)), TODAY)
        self.assertEqual(fund['weight_basis'], 'index_reference')
        self.assertEqual([h['symbol'] for h in fund['holdings']], ['GDX', 'GDXJ'])
        self.assertTrue(all(h['type'] == 'fund' and not h['key'] for h in fund['holdings']))
        self.assertAlmostEqual(sum(h['weight'] for h in fund['risk_holdings']), 300)
        self.assertEqual(fund['risk_holdings'][0]['key'], 'US:GDX')
        with self.assertRaises(ValueError):
            fetch_issuer_fund('GDXU', Mock(fetch=Mock(return_value=GDXU.replace(b'11/27/2026', b'12/01/2026'))), TODAY)

    def test_bug_weekend_date_and_only_404_may_fall_back(self):
        http = Mock(fetch=Mock(return_value=BUG))
        fund = fetch_issuer_fund('BUG', http, TODAY)
        self.assertEqual(fund['weight_basis'], 'net_assets')
        self.assertEqual(fund['coverage_pct'], 100)
        self.assertIn('20261127.csv', http.fetch.call_args.args[0])
        self.assertEqual(http.fetch.call_count, 1)
        http = Mock(fetch=Mock(side_effect=[http_error(404), BUG]))
        self.assertEqual(fetch_issuer_fund('BUG', http, '2026-11-30')['as_of'], '2026-11-27')
        self.assertEqual(http.fetch.call_count, 2)
        for code in (403, 429, 503):
            http = Mock(fetch=Mock(side_effect=http_error(code)))
            with self.assertRaises(OSError):
                fetch_issuer_fund('BUG', http, TODAY)
            self.assertEqual(http.fetch.call_count, 1)

    def test_aipo_future_date_rejected_and_negative_cash_preserved(self):
        with self.assertRaisesRegex(ValueError, '2026-11-30'):
            fetch_issuer_fund('AIPO', Mock(fetch=Mock(return_value=AIPO)), TODAY)
        fund = fetch_issuer_fund('AIPO', Mock(fetch=Mock(return_value=AIPO.replace(b'11/30/2026', b'11/27/2026'))), TODAY)
        self.assertEqual(fund['holdings'][0]['key'], 'US:PWR')
        self.assertEqual(fund['holdings'][1]['weight'], -2.53)
        self.assertEqual(fund['holdings'][1]['type'], 'cash')
        self.assertAlmostEqual(fund['coverage_pct'], 6.77)

    def test_arkk_daily_csv_classifies_private_cash_and_fund_rows(self):
        fund = fetch_issuer_fund('ARKK', Mock(fetch=Mock(return_value=ARKK)), TODAY)
        self.assertEqual(fund['as_of'], '2026-11-27')
        self.assertEqual(fund['weight_basis'], 'net_assets')
        self.assertEqual(len(fund['holdings']), 12)
        by_name = {h['name']: h for h in fund['holdings']}
        self.assertEqual((by_name['TESLA INC']['type'], by_name['TESLA INC']['key']), ('stock', 'US:TSLA'))
        self.assertEqual(by_name['OPENAI']['type'], 'other')
        self.assertEqual(by_name['GOLDMAN SACHS US TREASURY FUND']['type'], 'cash')
        self.assertEqual(by_name['EXAMPLE INDEX ETF']['type'], 'fund')
        self.assertNotIn('OTHER FUND CO', by_name)
        for invalid in (ARKK.replace(b'11/27/2026', b'11/30/2026'),
                        ARKK.replace(b'weight (%)', b'weight'),
                        ARKK.replace(b',ARKK,', b',ARKQ,')):
            with self.assertRaises(ValueError):
                fetch_issuer_fund('ARKK', Mock(fetch=Mock(return_value=invalid)), TODAY)

    def test_enrich_industries_fills_known_and_leaves_unknown_blank(self):
        fund = {'holdings': [
                    {'key': 'US:ZZZZ', 'name': 'Zeta', 'type': 'stock', 'weight': 60},
                    {'key': '', 'name': 'CASH', 'type': 'cash', 'weight': 40}],
                'risk_holdings': [
                    {'key': 'US:ZZZZ', 'name': 'Zeta', 'type': 'stock', 'weight': 60}]}
        profile = {'US:ZZZZ': {'name': 'Zeta', 'sector': 'Technology',
                               'industry': 'Semiconductors'}}
        with patch('quant_news_monitor.security_profiles.fetch_profiles',
                   return_value=profile) as fetch:
            enriched = _enrich_industries(fund)
        self.assertEqual(enriched['holdings'][0]['industry'], 'Semiconductors')
        self.assertEqual(enriched['risk_holdings'][0]['industry'], 'Semiconductors')
        self.assertNotIn('industry', enriched['holdings'][1])
        self.assertNotIn('industry', fund['holdings'][0])
        fetch.assert_called_once_with('US', ['ZZZZ'])
        with patch('quant_news_monitor.security_profiles.fetch_profiles',
                   side_effect=OSError('down')):
            blank = _enrich_industries({'holdings': [
                {'key': 'US:YYYY', 'name': 'Why', 'type': 'stock', 'weight': 1}]})
        self.assertNotIn('industry', blank['holdings'][0])

    def test_latest_holdings_enriches_saved_snapshot_on_read(self):
        fund = fetch_issuer_fund('ARKK', Mock(fetch=Mock(return_value=ARKK)), TODAY)
        profile = {'US:TSLA': {'name': 'Tesla', 'sector': 'Consumer Durables',
                               'industry': 'Motor Vehicles'}}
        with TemporaryDirectory() as path:
            ledger = ResearchLedger(Path(path) / 'research.db')
            save_holdings(ledger, {'ARKK': fund})
            with patch('quant_news_monitor.security_profiles.fetch_profiles',
                       return_value=profile):
                latest = latest_holdings(ledger)
        holdings = latest['payload']['funds']['ARKK']['holdings']
        self.assertEqual(holdings[0]['industry'], 'Motor Vehicles')
        self.assertNotIn('industry', fund['holdings'][0])

    def test_saving_another_fund_does_not_enrich_or_rewrite_existing_disclosure(self):
        original = {'as_of': TODAY, 'holdings': [
            {'key': 'US:TEST', 'type': 'stock', 'weight': 99}]}
        with TemporaryDirectory() as path, \
                patch('quant_news_monitor.security_master.cached_identity',
                      return_value={'industry': 'Industrial'}) as lookup, \
                patch('quant_news_monitor.security_profiles.fetch_profiles') as fetch:
            ledger = ResearchLedger(Path(path) / 'research.db')
            save_holdings(ledger, {'AAA': original}, today=TODAY)
            shown = latest_holdings(ledger)['payload']['funds']['AAA']
            self.assertEqual(shown['holdings'][0]['industry'], 'Industrial')
            lookup.reset_mock()
            save_holdings(ledger, {'BBB': {'as_of': TODAY, 'holdings': []}}, today=TODAY)
            stored = latest_holdings(ledger, enrich=False)['payload']['funds']
            self.assertEqual(stored['AAA'], original)
            self.assertNotIn('industry', stored['AAA']['holdings'][0])
            lookup.assert_not_called()
            fetch.assert_not_called()

    def test_loader_retains_old_snapshot_on_invalid_date_and_keeps_basis(self):
        with TemporaryDirectory() as path:
            ledger = ResearchLedger(Path(path) / 'research.db')
            fund = fetch_issuer_fund('SOXL', Mock(fetch=Mock(return_value=SOXL)), TODAY)
            market = b'{"chart":{"result":[{"meta":{"symbol":"SOXL","instrumentType":"ETF"}}]}}'
            with patch('quant_news_monitor.etf_sources._http.fetch', return_value=market), \
                    patch('quant_news_monitor.etf_sources.fetch_issuer_fund', return_value=fund):
                result = load_etf(ledger, 'SOXL', TODAY)
            self.assertEqual(result['fund']['weight_basis'], 'notional_exposure')
            self.assertFalse(result['warnings'])
            self.assertEqual((result['fund']['age_days'], result['fund']['stale']), (2, False))
            with patch('quant_news_monitor.etf_sources._http.fetch', return_value=market), \
                    patch('quant_news_monitor.etf_sources.fetch_issuer_fund', side_effect=ValueError('披露日期尚未到达')):
                result = load_etf(ledger, 'SOXL', TODAY)
            # Returned copy carries staleness marking and industry labels;
            # the stored snapshot itself is unchanged.
            stripped = [{k: v for k, v in row.items() if k not in ('sector', 'industry')}
                        for row in result['fund']['holdings']]
            self.assertEqual(stripped, fund['holdings'])
            self.assertEqual(result['fund']['holdings'][0]['industry'], 'Semiconductors')
            self.assertEqual(result['disclosure']['status'], 'current')
            self.assertIn('披露日期尚未到达', result['warnings'][0])
            self.assertEqual(latest_holdings(ledger)['version'], 1)
            self.assertNotIn('stale', latest_holdings(ledger)['payload']['funds']['SOXL'])
            with patch('quant_news_monitor.etf_sources._http.fetch', return_value=market), \
                    patch('quant_news_monitor.etf_sources.fetch_issuer_fund', side_effect=OSError('down')):
                result = load_etf(ledger, 'SOXL', '2026-12-20')
            self.assertTrue(result['fund']['stale'])
            self.assertTrue(result['fund']['expired'])
            self.assertEqual(result['fund']['disclosure_label'], '披露已过期')
            self.assertTrue(any('披露已过期' in warning for warning in result['warnings']))
            self.assertEqual(latest_holdings(ledger)['version'], 1)

    def test_company_evidence_does_not_label_derivative_exposure_as_asset_coverage(self):
        from quant_news_monitor.instrument_fundamentals import foreign_fund_evidence
        fund = fetch_issuer_fund('GDXU', Mock(fetch=Mock(return_value=GDXU)), TODAY)
        with patch('quant_news_monitor.etf_issuers.fetch_issuer_fund', return_value=fund):
            evidence = foreign_fund_evidence('GDXU', TODAY)[0]
        self.assertEqual(evidence['coverage'], 'index_reference')
        self.assertIsNone(evidence['coverage_pct'])
        self.assertIsNone(evidence['classification_coverage_pct'])


if __name__ == '__main__':
    unittest.main()
