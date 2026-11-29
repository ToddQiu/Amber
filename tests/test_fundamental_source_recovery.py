"""A blocked SEC ticker directory must not disable verified company facts."""
import io
import json
import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.error import HTTPError
from datetime import date

from quant_news_monitor.fundamentals import FundamentalMonitor, annual_facts
from quant_news_monitor.research_ledger import ResearchLedger


class FundamentalSourceRecoveryTests(unittest.TestCase):
    def test_revenue_including_assessed_tax_is_retained_without_mixed_basis_growth(self):
        including = 'RevenueFromContractWithCustomerIncludingAssessedTax'
        excluding = 'RevenueFromContractWithCustomerExcludingAssessedTax'
        def row(value, start, end, filed):
            return {'val': value, 'start': start, 'end': end, 'filed': filed, 'form': '10-K', 'fp': 'FY'}
        current = row(4812005000, '2025-02-01', '2026-01-31', '2026-03-05')
        prior = row(4000000000, '2024-02-01', '2025-01-31', '2025-03-05')
        facts = {'facts': {'us-gaap': {including: {'units': {'USD': [current]}},
                                     excluding: {'units': {'USD': [prior]}}}}}
        metric = annual_facts(facts, today=date(2026, 11, 29))['metrics']['revenue']
        self.assertEqual(metric['value'], 4812005000)
        self.assertEqual(metric['tag'], including)
        self.assertIn('含代收税', metric['label'])
        self.assertIsNone(metric['growth_pct'])
        facts['facts']['us-gaap'][including]['units']['USD'].append(prior)
        self.assertAlmostEqual(annual_facts(facts, today=date(2026, 11, 29))['metrics']['revenue']['growth_pct'], 20.300125)

    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / 'config.json'
        self.path.write_text(json.dumps({'fundamentals_enabled': True, 'watchlist': []}), encoding='utf8')
        self.ledger = ResearchLedger(Path(self.tmp.name) / 'research.db')
        self.monitor = FundamentalMonitor(self.path, self.ledger, [{'ticker': 'AAPL'}, {'ticker': 'NEW'}])
        self.monitor._rows['AAPL'] = {
            'symbol': 'AAPL', 'cik': 320193, 'status': 'available', 'metrics': {'revenue': {'value': 99}},
            'api_url': 'https://data.sec.gov/api/xbrl/companyfacts/CIK0000320193.json'}
        self.facts = {'cik': 320193, 'entityName': 'Apple Inc.', 'facts': {'us-gaap': {
            'Revenues': {'units': {'USD': [{'val': 100, 'start': '2025-01-01', 'end': '2025-12-31',
                                           'filed': '2026-02-01', 'form': '10-K', 'fp': 'FY'}]}}}}}

    def blocked_catalog(self, url, **kwargs):
        if 'company_tickers' in url:
            raise HTTPError(url, 403, 'blocked', {}, io.BytesIO())
        return json.dumps(self.facts).encode()

    def test_directory_denial_keeps_verified_facts_updating_and_unknown_waiting(self):
        with patch.object(self.monitor, '_fetch', side_effect=self.blocked_catalog) as fetch, \
                patch('quant_news_monitor.fundamentals._fetch_yahoo_quote', side_effect=OSError('no quote')):
            self.monitor.refresh()
            rows = {row['symbol']: row for row in self.monitor.snapshot()['items']}
            self.assertEqual(rows['AAPL']['metrics']['revenue']['value'], 100)
            self.assertEqual(rows['AAPL']['status'], 'available')
            self.assertEqual(rows['NEW']['status'], 'error')
            self.assertNotIn('cik', rows['NEW'])
            self.assertGreater(self.monitor._catalog_not_before - time.monotonic(), 86300)
            self.assertLess(self.monitor._not_before, time.monotonic())
            self.monitor._due['AAPL'] = 0
            self.monitor.refresh()
            self.assertEqual(sum('company_tickers' in call.args[0] for call in fetch.call_args_list), 1)
            self.assertEqual(sum('companyfacts' in call.args[0] for call in fetch.call_args_list), 2)

    def test_legacy_catalog_backoff_is_preserved_without_blocking_data_host(self):
        self.monitor._save_schedule('__provider__', 86400, error='www.sec.gov temporarily unavailable: HTTPError')
        restarted = FundamentalMonitor(self.path, self.ledger, [])
        self.assertGreater(restarted._catalog_not_before - time.monotonic(), 86300)
        self.assertLess(restarted._not_before, time.monotonic())
        self.monitor._save_schedule('__provider__', 86400, error='data.sec.gov temporarily unavailable: HTTPError')
        restarted = FundamentalMonitor(self.path, self.ledger, [])
        self.assertGreater(restarted._not_before - time.monotonic(), 86300)

    def test_catalog_recovery_supersedes_legacy_backoff_on_restart(self):
        self.monitor._save_schedule('__provider__', 86400, error='www.sec.gov unavailable')
        self.monitor._save_schedule('__catalog__', 0)
        restarted = FundamentalMonitor(self.path, self.ledger, [])
        self.assertLessEqual(restarted._catalog_not_before, time.monotonic())
        self.assertIsNone(restarted._catalog_error)

    def test_cache_identity_must_match_symbol_and_exact_official_api_url(self):
        self.assertEqual(self.monitor._known_ciks(), {'AAPL': 320193})
        for changed in ({'symbol': 'OTHER'}, {'cik': True}, {'cik': 320193.0},
                        {'api_url': 'https://example.com/CIK0000320193.json'}, {'cik': 1}):
            with self.subTest(changed=changed):
                old = self.monitor._rows['AAPL'].copy()
                self.monitor._rows['AAPL'].update(changed)
                self.assertEqual(self.monitor._known_ciks(), {})
                self.monitor._rows['AAPL'] = old

    def test_valid_catalog_replaces_cached_mapping_and_unknown_is_unsupported(self):
        catalog = {'0': {'ticker': 'AAPL', 'cik_str': 123}}
        with patch.object(self.monitor, '_fetch', return_value=json.dumps(catalog).encode()), \
                patch.object(self.monitor, '_refresh_company') as refresh:
            self.monitor.refresh()
        self.assertEqual(sorted((call.args for call in refresh.call_args_list)), [('AAPL', 123), ('NEW', None)])


if __name__ == '__main__':
    unittest.main()
