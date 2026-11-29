import json
import threading
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from quant_news_monitor import security_master as master
from quant_news_monitor.security_profiles import ProfileCollector, fetch_profiles
from quant_news_monitor.startup_cache import SnapshotStore
from quant_news_monitor.portfolio_monitor import build_portfolio_analysis


class Response:
    def __init__(self, data):
        self.data = json.dumps(data).encode()
    def __enter__(self):
        return self
    def __exit__(self, *args):
        pass
    def read(self, size):
        return self.data[:size]


class SecurityProfilesTests(unittest.TestCase):
    def setUp(self):
        self.profiles = dict(master._profiles)
        master._profiles.clear()
    def tearDown(self):
        master._profiles.clear()
        master._profiles.update(self.profiles)

    def test_verified_fund_metadata_is_not_a_company_sector(self):
        rows = [{'s': 'AMEX:GDXU', 'd': ['GDXU', 'MicroSectors Gold Miners 3X Leveraged ETN', 'Miscellaneous', 'Investment Trusts/Mutual Funds', 'fund', 'USD']}]
        with patch('quant_news_monitor.security_profiles.urlopen', return_value=Response({'data': rows})) as request:
            value = fetch_profiles('US', ['GDXU'])['US:GDXU']
        self.assertEqual(value['asset_type'], 'etn')
        self.assertIsNone(value['sector'])
        self.assertIsNone(value['industry'])
        self.assertIn('classification_as_of', value)
        payload = json.loads(request.call_args.args[0].data)
        self.assertEqual(payload['filter'][0]['right'], ['GDXU'])
        self.assertNotIn('quantity', json.dumps(payload))

    def test_strict_market_currency_duplicate_and_empty_classification(self):
        good = {'s': 'NYSE:MP', 'd': ['MP', 'MP Materials', 'Non-Energy Minerals', 'Other Metals/Minerals', 'stock', 'USD']}
        for rows in ([{**good, 's': 'LSE:MP'}], [{**good, 'd': good['d'][:-1]+['HKD']}], [good, good], [{**good, 'd': ['MP', 'MP Materials', None, None, 'stock', 'USD']}]):
            with patch('quant_news_monitor.security_profiles.urlopen', return_value=Response({'data': rows})):
                self.assertEqual(fetch_profiles('US', ['MP']), {})

    def test_hk_and_kosdaq_normalization(self):
        for market, symbol, provider in [('HK', '0700.HK', 'HKEX:700'), ('KR', '123456.KQ', 'KRX:123456')]:
            code = provider.split(':')[1]
            row = {'s': provider, 'd': [code, 'Company', 'Technology Services', 'Software', 'stock', master.CURRENCIES[market]]}
            with patch('quant_news_monitor.security_profiles.urlopen', return_value=Response({'data': [row]})), \
                 patch('quant_news_monitor.market_scanner._hk_company_names', return_value={'700': '腾讯控股'}):
                profiles = fetch_profiles(market, [symbol])
                self.assertIn(market + ':' + symbol, profiles)
                if market == 'HK':
                    self.assertEqual(profiles['HK:0700.HK']['name'], '腾讯控股')

    def test_market_name_preference_keeps_chinese_identity_and_english_us_name(self):
        base = {'market': 'CN', 'symbol': '601169.SS', 'name': '北京银行', 'currency': 'CNY'}
        with patch.dict(master._cache, {'CN:601169.SS': (time.monotonic(), base)}):
            master.remember_profiles({'CN:601169.SS': {**base, 'name': 'Bank of Beijing', 'sector': 'Finance'}})
            self.assertEqual(master.cached_identity('CN', '601169.SS')['name'], '北京银行')
            self.assertEqual(master.display_name('CN', '601169.SS', 'Bank of Beijing'), '北京银行')
            self.assertEqual(master.cached_identity('CN', '601169.SS')['sector'], 'Finance')
        master.remember_profiles({'US:AAPL': {'name': '苹果', 'sector': 'Electronic Technology'}})
        self.assertEqual(master.cached_identity('US', 'AAPL')['name'], 'Apple Inc.')
        self.assertEqual(master.display_name('US', 'AAPL', '苹果'), 'Apple Inc.')
        self.assertEqual(master.display_name('US', 'AAPL', 'AAPL'), 'Apple Inc.')

    def test_display_name_uses_ticker_when_us_english_name_is_missing(self):
        with patch('quant_news_monitor.security_master.cached_identity', return_value={'name': '中文别名'}):
            self.assertEqual(master.display_name('US', 'ZZTEST', '另一个中文名'), 'ZZTEST')
        self.assertEqual(master.preferred_name('US', '中文别名'), '中文别名')
        self.assertEqual(master.preferred_name('CN', 'Huatai-PineBridge CSI 300 ETF', '300ETF'), '300ETF')

    def test_display_identity_does_not_cross_markets_with_same_numeric_code(self):
        with patch.dict(master._cache, {
            'CN:600000.SS': (time.monotonic(), {'name': '浦发银行'}),
            'FUND:600000': (time.monotonic(), {'name': '测试基金'}),
        }):
            self.assertEqual(master.display_name('CN', '600000'), '浦发银行')
            self.assertEqual(master.display_name('FUND', '600000'), '测试基金')

    def test_china_profile_requests_chinese_and_quote_name_beats_english_profile(self):
        row = {'s': 'SSE:601169', 'd': ['601169', '北京银行', 'Finance', 'Regional Banks', 'stock', 'CNY']}
        with patch('quant_news_monitor.security_profiles.urlopen', return_value=Response({'data': [row]})) as request:
            value = fetch_profiles('CN', ['601169.SS'])['CN:601169.SS']
        self.assertEqual(json.loads(request.call_args.args[0].data)['options']['lang'], 'zh')
        self.assertEqual(value['name'], '北京银行')
        self.assertEqual(value['industry'], 'Regional Banks')
        master.remember_profiles({'CN:601169.SS': {**value, 'name': 'Bank of Beijing'}})
        position = {'market': 'CN', 'symbol': '601169.SS', 'name': 'Bank of Beijing', 'quantity': 10, 'average_cost': 5, 'currency': 'CNY'}
        result = build_portfolio_analysis([position], {'quotes': [{'symbol': '601169.SS', 'name': '北京银行', 'currency': 'CNY', 'price': 6}], 'fx_rates': {'CNY': 1}}, [], [])
        self.assertEqual(result['positions'][0]['name'], '北京银行')
        self.assertEqual(position['name'], 'Bank of Beijing')

    def test_async_refresh_persists_and_daily_cache_skips_network(self):
        stamp = datetime.now(timezone.utc).isoformat()
        result = {'US:MP': {'market': 'US', 'symbol': 'MP', 'name': 'MP Materials', 'sector': 'Non-Energy Minerals', 'industry': 'Other Metals/Minerals', 'classification_as_of': stamp}}
        started, release = threading.Event(), threading.Event()
        def fetch(*args):
            started.set()
            release.wait(3)
            return result
        with TemporaryDirectory() as directory:
            store = SnapshotStore(Path(directory) / 'cache.db')
            collector = ProfileCollector(store)
            with patch('quant_news_monitor.security_profiles.fetch_profiles', side_effect=fetch) as query:
                collector.request([{'market': 'US', 'symbol': 'MP', 'quantity': 123}])
                self.assertTrue(started.wait(1))
                self.assertTrue(collector.thread.is_alive())
                collector.request([{'market': 'US', 'symbol': 'MP'}])
                release.set()
                collector.thread.join(3)
                collector.request([{'market': 'US', 'symbol': 'MP'}])
                self.assertEqual(query.call_count, 1)
            master._profiles.clear()
            restored = ProfileCollector(store)
            self.assertEqual(restored.items['US:MP']['sector'], 'Non-Energy Minerals')
            self.assertEqual(master.cached_identity('US', 'MP')['classification_as_of'], stamp)

    def test_failure_keeps_old_classification_and_does_not_retry_each_quote(self):
        collector = ProfileCollector()
        with patch('quant_news_monitor.security_profiles.fetch_profiles', side_effect=OSError('offline')) as query:
            collector.request([{'market': 'US', 'symbol': 'MP'}])
            collector.thread.join(2)
            collector.request([{'market': 'US', 'symbol': 'MP'}])
            self.assertEqual(query.call_count, 1)
        saved = master.cached_identity('US', 'MP')
        self.assertEqual(saved['sector'], 'Non-Energy Minerals')
        self.assertTrue(saved['classification_error'])

    def test_portfolio_keeps_cost_quantity_and_product_evidence(self):
        source = {'market': 'US', 'symbol': 'AVGX', 'name': 'Legacy', 'quantity': 3, 'average_cost': 17, 'currency': 'USD', 'asset_type': 'stock'}
        result = build_portfolio_analysis([source], {'quotes': [], 'fx_rates': {}}, [], [])['positions'][0]
        self.assertEqual(result['quantity'], 3)
        self.assertEqual(result['average_cost'], 17)
        self.assertEqual(result['asset_type'], 'etf')
        self.assertIn('2 倍', result['investment_focus'])
        self.assertTrue(result['product_source_url'].startswith('https://www.defianceetfs.com/'))
        self.assertEqual(source['name'], 'Legacy')
        self.assertEqual(source['asset_type'], 'stock')


if __name__ == '__main__':
    unittest.main()
