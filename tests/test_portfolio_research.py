import json
import math
import unittest
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from quant_news_monitor.config_store import ConfigStore
from quant_news_monitor.models import utc_now
from quant_news_monitor.portfolio_monitor import PortfolioMonitor, build_portfolio_analysis
from quant_news_monitor.security_master import normalize, resolve
from quant_news_monitor.public_quotes import parse_tencent
from quant_news_monitor.portfolio_research import PortfolioResearch, fetch_peers, sample_attention
from quant_news_monitor.research_ledger import ResearchLedger


class ResearchTests(unittest.TestCase):
    def test_official_identity_replaces_alias_and_preserves_original_cost(self):
        with TemporaryDirectory() as root:
            path = Path(root) / "config.json"
            path.write_text('{}', encoding='utf-8')
            store = ConfigStore(path)
            row = store.add_position({"market": "US", "symbol": "AAPL", "name": "Orange", "quantity": 10,
                                      "average_cost": 780, "currency": "USD", "cost_currency": "HKD",
                                      "cost_fx_rate": 1/7.8, "cost_fx_date": "2026-10-01"})
            self.assertEqual(row["name"], "Apple Inc.")
            self.assertAlmostEqual(row["average_cost"], 100)
            self.assertEqual(row["original_cost"], 780)
            self.assertEqual(row["cost_currency"], "HKD")
            before = store.read()
            with self.assertRaises(ValueError):
                store.add_position({"market": "US", "symbol": "MSFT", "name": "Orange", "quantity": 10, "average_cost": 100, "currency": "HKD"})
            self.assertEqual(store.read(), before)

    def test_display_currency_does_not_relabel_principal_or_cost(self):
        positions = [{"market": "US", "symbol": "AAPL", "name": "Orange", "quantity": 2, "average_cost": 100, "currency": "USD"}]
        snapshot = {"quotes": [{"symbol": "AAPL", "price": 120, "previous_close": 110, "currency": "USD", "status": "live", "quote_time": utc_now().isoformat()}], "fx_rates": {"CNY": 1, "USD": 7}}
        account = {"base_currency": "USD", "principal": 1400, "principal_currency": "CNY", "cash": 70, "cash_currency": "CNY"}
        result = build_portfolio_analysis(positions, snapshot, [], [], account=account)
        self.assertEqual(result["summary"]["total_market_value_base"], 240)
        self.assertEqual(result["summary"]["principal_base"], 200)
        self.assertEqual(result["summary"]["net_assets_base"], 250)
        self.assertEqual(result["summary"]["principal_return_pct"], 25)
        self.assertEqual(positions[0]["name"], "Orange")
        self.assertEqual(result["positions"][0]["name"], "Apple Inc.")
        account["base_currency"] = "HKD"
        missing = build_portfolio_analysis(positions, snapshot, [], [], account=account)
        self.assertIsNone(missing["summary"]["net_assets_base"])
        self.assertFalse(missing["summary"]["base_valuation_complete"])
        snapshot["fx_rates"]["HKD"] = 0.875
        for currency, market_value, cost, principal, cash in [
            ("HKD", 1920, 1600, 1600, 80), ("CNY", 1680, 1400, 1400, 70),
        ]:
            with self.subTest(currency=currency):
                account["base_currency"] = currency
                converted = build_portfolio_analysis(positions, snapshot, [], [], account=account)
                summary = converted["summary"]
                self.assertEqual(summary["total_market_value_base"], market_value)
                self.assertEqual(summary["total_cost_base"], cost)
                self.assertEqual(summary["principal_base"], principal)
                self.assertEqual(summary["cash_base"], cash)
                self.assertEqual(summary["net_assets_base"], market_value + cash)
                self.assertAlmostEqual(summary["principal_return_pct"], 25)
                self.assertEqual(converted["positions"][0]["average_cost"], 100)
                self.assertEqual(converted["positions"][0]["currency"], "USD")
        self.assertEqual(account, {"base_currency": "CNY", "principal": 1400,
                                  "principal_currency": "CNY", "cash": 70, "cash_currency": "CNY"})
        self.assertEqual(positions[0], {"market": "US", "symbol": "AAPL", "name": "Orange",
                                        "quantity": 2, "average_cost": 100, "currency": "USD"})

    def test_quote_failure_is_error_not_forever_waiting(self):
        with TemporaryDirectory() as root:
            path = Path(root) / "config.json"
            path.write_text(json.dumps({"portfolio": {"positions": [{"market": "US", "symbol": "AAPL", "currency": "USD", "quantity": 1, "average_cost": 1}]}}))
            monitor = PortfolioMonitor(str(path))
            with patch('quant_news_monitor.portfolio_monitor._fetch_position_quote', side_effect=OSError('offline')), patch('quant_news_monitor.portfolio_monitor._fetch_yahoo_quote', side_effect=OSError('offline')):
                snapshot = monitor.refresh()
                self.assertEqual(snapshot['quotes'][0]['status'], 'error')
                self.assertIn('quote_error', snapshot['quotes'][0])
                monitor._snapshot['quotes'] = [{'symbol': 'AAPL', 'price': 100, 'quote_time': '2026-10-21T20:00:00Z'}]
                result = monitor.refresh()['quotes'][0]
                self.assertEqual(result['price'], 100)
                self.assertEqual(result['quote_time'], '2026-10-21T20:00:00Z')
                self.assertEqual(result['status'], 'stale')

    def test_native_base_currency_does_not_need_an_unrelated_fx_quote(self):
        now = datetime(2026, 11, 13, 15, 0, tzinfo=timezone.utc)
        position = {"market":"US", "symbol":"AAPL", "quantity":2, "average_cost":100, "currency":"USD"}
        snapshot = {"quotes":[{"symbol":"AAPL", "price":120, "previous_close":110, "currency":"USD", "status":"live", "quote_time":now.isoformat()}], "fx_rates":{"CNY":1}}
        result = build_portfolio_analysis([position], snapshot, [], [], now=now, account={"base_currency":"USD", "cash":0})
        self.assertEqual(result['summary']['net_assets_base'], 240)
        self.assertEqual(result['summary']['total_cost_base'], 200)
        self.assertEqual(result['summary']['daily_pnl_base'], 20)
        snapshot['errors'] = ['unused CNY FX source offline']
        result = build_portfolio_analysis([position], snapshot, [], [], now=now, account={"base_currency":"USD", "principal":200, "principal_currency":"USD"})
        self.assertAlmostEqual(result['summary']['principal_return_pct'], 20)

    def test_symbol_market_validation(self):
        self.assertEqual(normalize('HK', '00700'), ('HK', '0700.HK'))
        self.assertEqual(normalize('KR', '5930'), ('KR', '005930.KS'))
        for market, symbol in [('US', '00700'), ('CN', 'AAPL'), ('HK', '700.KS'), ('FUND', '110022.HK')]:
            with self.assertRaises(ValueError): normalize(market, symbol)

    def test_public_quote_fallback_has_source_time_and_strict_identity(self):
        fields = ['']*48
        fields[1], fields[2], fields[3], fields[4], fields[30], fields[46] = '苹果', 'AAPL.OQ', '120', '100', '2026-01-21 16:00:01', 'Apple Inc.'
        text = 'v_usAAPL="' + '~'.join(fields) + '";'
        quote = parse_tencent(text, 'US', 'AAPL')
        self.assertEqual(quote['name'], 'Apple Inc.')
        self.assertEqual(quote['change_pct'], 20-4.0e-15)
        self.assertTrue(quote['quote_time'].startswith('2026-01-21T21:00:01'))
        with self.assertRaises(ValueError): parse_tencent(text, 'US', 'MSFT')

    def test_imports_record_receipt_time_and_reject_invalid_counts(self):
        with TemporaryDirectory() as root:
            class App: pass
            app = App(); app.research_ledger = ResearchLedger(Path(root)/'research.db')
            service = PortfolioResearch(app)
            event = {'target':'US:AAPL', 'title':'Earnings', 'date':'2026-11-01', 'status':'estimated', 'source_url':'https://www.apple.com/newsroom/', 'observed_at':'2000-01-01T00:00:00Z'}
            service.import_data({'events':[event]})
            saved = service.snapshot()['imports'][0]['events'][0]
            self.assertNotEqual(saved['observed_at'], event['observed_at'])
            with self.assertRaises(ValueError): service.import_data({'attention':[dict(event, platform='X', coverage='fixed', source='X', count=10,total=1)]})
            self.assertEqual(len(service.snapshot()['imports']), 1)
            for data in [{'events': [dict(event, target='broken')]}, {'peers':[dict(event, market='US',name='Apple Inc.',industry='Hardware',pe={'value':20})]}]:
                with self.assertRaises(ValueError): service.import_data(data)
            for target in ['', None, 'AAPL']:
                with self.assertRaises(ValueError): service.refresh(target)

    def test_account_invalid_values_are_validation_errors_and_do_not_write(self):
        with TemporaryDirectory() as root:
            path = Path(root) / 'config.json'
            path.write_text('{}', encoding='utf-8')
            store = ConfigStore(path)
            for values in ({'principal':None}, {'sector_limit':None}, {'position_limit':True}):
                with self.assertRaises(ValueError): store.set_portfolio_account(values)
                self.assertEqual(store.read(), {})

    def test_foreign_cash_only_account_still_fetches_fx(self):
        with TemporaryDirectory() as root:
            path = Path(root) / 'config.json'
            path.write_text(json.dumps({'portfolio':{'positions':[], 'cash':100, 'cash_currency':'USD', 'base_currency':'CNY'}}))
            monitor = PortfolioMonitor(str(path))
            quote = {'price':7, 'currency':'CNY', 'quote_time':'2026-10-21T00:00:00Z', 'status':'delayed', 'source':'Test FX'}
            with patch('quant_news_monitor.portfolio_monitor._fetch_yahoo_quote', return_value=quote):
                snapshot = monitor.refresh()
            self.assertEqual(snapshot['fx_rates']['USD'], 7)
            self.assertEqual(snapshot['fx_details']['USD_CNY']['quote_time'], quote['quote_time'])
            result = build_portfolio_analysis([], snapshot, [], [], account={'cash':100, 'cash_currency':'USD', 'base_currency':'CNY'})
            self.assertEqual(result['summary']['net_assets_base'], 700)

    def test_bank_peer_market_identity_currency_and_missing_metric(self):
        import io
        response = {'data':[{'s':'SSE:601398','d':['601398','ICBC','Finance','Major Banks',1000,None,3,2,100,None,None,.6,2,10,12,15,None,'CNY','stock',['common'],True,None]}]}
        with patch('quant_news_monitor.portfolio_research.urlopen', return_value=io.BytesIO(json.dumps(response).encode())) as request:
            rows = fetch_peers([], 'CN', 'Major Banks')
        self.assertEqual(rows[0]['target'], 'CN:601398.SS')
        self.assertEqual(rows[0]['market_cap']['currency'], 'CNY')
        self.assertIsNone(rows[0]['pe'])
        self.assertIn('/china/scan', request.call_args.args[0].full_url)
        self.assertEqual(json.loads(request.call_args.args[0].data)['options']['lang'], 'zh')
        self.assertEqual(rows[0]['industry'], 'Major Banks')

    def test_hk_peer_uses_exchange_chinese_name_and_preserves_industry_key(self):
        import io
        response = {'data': [{'s': 'HKEX:700', 'd': ['700', 'Tencent Holdings', 'Technology Services', 'Internet Software/Services',
            1000, 20, 3, 2, 100, None, None, .6, 2, 10, 12, 15, None, 'HKD', 'stock', ['common'], True, None]}]}
        with patch('quant_news_monitor.portfolio_research.urlopen', return_value=io.BytesIO(json.dumps(response).encode())) as request, \
             patch('quant_news_monitor.market_scanner._hk_company_names', return_value={'700': '腾讯控股'}):
            rows = fetch_peers([{'provider_ticker': 'HKEX:700'}], 'HK')
        self.assertEqual(rows[0]['name'], '腾讯控股')
        self.assertEqual(rows[0]['target'], 'HK:0700.HK')
        self.assertEqual(rows[0]['industry'], 'Internet Software/Services')
        self.assertEqual(json.loads(request.call_args.args[0].data)['options']['lang'], 'en')

    def test_multi_subject_news_and_classified_social_are_not_lost_in_dedup(self):
        now = '2026-10-22T12:00:00+00:00'
        post = {'title':'shared news', 'published_at':now, 'source':'News', 'url':'https://example.com/a', 'target':'US:MSFT'}
        rows = sample_attention([post, {**post, 'target':'US:AAPL'}, {**post, 'platform':'x', 'targets':['US:AAPL']}], 'US:AAPL', now)
        self.assertTrue(all(row['count']==1 and row['total']==1 for row in rows))


if __name__ == '__main__': unittest.main()
