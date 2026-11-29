import io
import json
import unittest
from unittest.mock import patch

from quant_news_monitor.portfolio_research import METRIC_COLUMNS, fetch_peers


class PeerEngineSourceTests(unittest.TestCase):
    def payload(self, **patches):
        fields = dict(name='MSFT', description='Microsoft', sector='Technology Services', industry='Packaged Software',
                      market_cap_basic=1000, price_earnings_ttm=20, price_book_fq=2, price_sales_current=4,
                      return_on_equity=10, net_margin_ttm=12, total_revenue_yoy_growth_ttm=15,
                      free_cash_flow_margin_ttm=8, currency='USD', type='stock', typespecs=['common'], is_primary=True)
        fields.update(patches)
        return {'data': [{'s': 'NASDAQ:MSFT', 'd': [fields.get(k) for k in METRIC_COLUMNS]}]}

    def fetch(self, **patches):
        with patch('quant_news_monitor.portfolio_research.urlopen', return_value=io.BytesIO(json.dumps(self.payload(**patches)).encode())):
            return fetch_peers([{'exchange': 'NASDAQ', 'symbol': 'MSFT'}])

    def test_metrics_have_provenance_not_invented_fiscal_period(self):
        row = self.fetch()[0]
        for key in ('pb', 'ps', 'roe', 'net_margin', 'revenue_growth', 'fcf_margin'):
            self.assertIsInstance(row[key]['value'], (int, float))
            self.assertEqual(row[key]['date_kind'], 'provider_snapshot')
            self.assertIn(row[key]['provider_field'], METRIC_COLUMNS)
            self.assertNotIn('period', row[key])
        self.assertEqual(row['currency'], 'USD')
        self.assertEqual(row['asset_type'], 'stock')

    def test_wrong_currency_missing_numbers_and_funds(self):
        self.assertEqual(self.fetch(currency='HKD'), [])
        row = self.fetch(net_margin_ttm=None, return_on_equity=True, type='fund')[0]
        self.assertIsNone(row['net_margin'])
        self.assertIsNone(row['roe'])
        self.assertEqual(row['asset_type'], 'fund')

    def test_china_reit_fund_codes_override_provider_common_stock_classification(self):
        for code, exchange in [('508060','SSE'), ('180601','SZSE')]:
            payload=self.payload(name=code,description='中国基础设施REIT',currency='CNY',industry='Real Estate Investment Trusts')
            payload['data'][0]['s']=exchange+':'+code
            def response():return io.BytesIO(json.dumps(payload).encode())
            with patch('quant_news_monitor.portfolio_research.urlopen',side_effect=lambda *a,**k:response()):
                own=fetch_peers([{'provider_ticker':exchange+':'+code}], 'CN')
                peers=fetch_peers([], 'CN', 'Real Estate Investment Trusts')
            self.assertEqual(own[0]['asset_type'],'fund')
            self.assertEqual(peers,[])

    def test_dividend_yield_and_payout_are_independent_source_fields(self):
        row = self.fetch(dividends_yield_current=3, dividend_payout_ratio_ttm=30)[0]
        self.assertEqual(row['dividend_yield']['value'], 3)
        self.assertEqual(row['payout_ratio']['value'], 30)
        self.assertEqual(row['payout_ratio']['provider_field'], 'dividend_payout_ratio_ttm')
        self.assertEqual(row['payout_ratio']['currency'], 'percent')
        self.assertNotIn('period', row['payout_ratio'])
        self.assertEqual(self.fetch(dividend_payout_ratio_ttm=0)[0]['payout_ratio']['value'], 0)
        self.assertIsNone(self.fetch(dividends_yield_current=3)[0]['payout_ratio'])
        self.assertIsNone(self.fetch(dividend_payout_ratio_ttm=True)[0]['payout_ratio'])

    def test_industry_query_keeps_a_bounded_public_universe(self):
        with patch('quant_news_monitor.portfolio_research.urlopen', return_value=io.BytesIO(json.dumps(self.payload()).encode())) as request:
            fetch_peers([], 'US', 'Packaged Software')
        body = json.loads(request.call_args.args[0].data)
        self.assertEqual(body['range'], [0, 16])
        self.assertEqual(body['sort']['sortBy'], 'market_cap_basic')
        self.assertEqual(body['columns'], METRIC_COLUMNS)

    def test_bad_symbol_preferred_and_nonprimary_rows_do_not_break_the_batch(self):
        payload = self.payload()
        preferred = self.payload(typespecs=['preferred'])['data'][0]
        secondary = self.payload(is_primary=False)['data'][0]
        malformed = self.payload(name='BAD/PA')['data'][0]
        malformed['s'] = 'NYSE:BAD/PA'
        payload['data'].extend([preferred, secondary, malformed, None, {'s': 'bad', 'd': None}])
        with patch('quant_news_monitor.portfolio_research.urlopen', return_value=io.BytesIO(json.dumps(payload).encode())):
            rows = fetch_peers([], 'US', 'Packaged Software')
        self.assertEqual([r['target'] for r in rows], ['US:MSFT'])


if __name__ == '__main__':
    unittest.main()
