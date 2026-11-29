import copy
import json
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from quant_news_monitor.config_store import ConfigStore
from quant_news_monitor.portfolio_chart import fetch_stock_candles
from quant_news_monitor.portfolio_research import PortfolioResearch
from quant_news_monitor.research_ledger import ResearchLedger


class ResearchFinalTests(unittest.TestCase):
    def setup_service(self, folder):
        now = datetime.now(timezone.utc)
        app = SimpleNamespace(research_ledger=ResearchLedger(Path(folder) / 'research.db'))
        service = PortfolioResearch(app)
        points = [{'time': (now-timedelta(days=20-i)).isoformat(), 'close': 100+i, 'adjusted_close': 50+i/2} for i in range(20)]
        service.data = {'histories': {'US:AAPL': {'points': points}, 'US:SPY': {'points': points}}, 'events': [
            {'target': 'US:AAPL', 'title': 'Fixture earnings', 'date': (now+timedelta(days=7)).date().isoformat(),
             'observed_at': now.isoformat(), 'source_url': 'https://www.apple.com/newsroom/', 'status': 'estimated'}]}
        return service, app

    def payload(self):
        return dict(target='US:AAPL', direction=1, method='event-forward-v2', author='Analyst', note='Original',
                    expectation='Source consensus, not a promise', confirmation='Guidance improves', invalidation='Event cancelled',
                    benchmark='US:SPY', fee_bps=5, slippage_bps=5, tax_bps=2, borrow_bps=100)

    def test_immutable_revisions_and_portfolio_scope(self):
        with TemporaryDirectory() as folder:
            service, app = self.setup_service(folder)
            first = service.freeze(self.payload())
            second = service.freeze({**self.payload(), 'parent_id': first['id'], 'note': 'New evidence'})
            self.assertEqual(second['version'], 2)
            self.assertNotEqual(first['id'], second['id'])
            rows = {r['id']: r for r in service.snapshot()['records']}
            self.assertEqual(rows[first['id']]['note'], 'Original')
            self.assertEqual(len(rows[first['id']]['inputs']['benchmark']['points']), 20)
            other = PortfolioResearch(app, 'other')
            other.data = copy.deepcopy(service.data)
            with self.assertRaises(ValueError):
                other.freeze({**self.payload(), 'parent_id': first['id']})
            self.assertEqual(other.snapshot()['records'], [])

    def test_missing_sources_future_receipt_duplicate_bars_and_invalid_conditions_rejected(self):
        with TemporaryDirectory() as folder:
            service, _ = self.setup_service(folder)
            original = copy.deepcopy(service.data)
            for key, value in [('author', ''), ('expectation', ''), ('tax_bps', True), ('borrow_bps', -1), ('benchmark', 'FUND:110022')]:
                with self.subTest(key=key), self.assertRaises(ValueError):
                    service.freeze({**self.payload(), key: value})
            for change in ['source', 'future', 'duplicates']:
                service.data = copy.deepcopy(original)
                if change == 'source': service.data['events'][0]['source_url'] = ''
                elif change == 'future': service.data['events'][0]['observed_at'] = '2099-01-01T00:00:00Z'
                else: service.data['histories']['US:AAPL']['points'] = [original['histories']['US:AAPL']['points'][0]] * 10
                with self.subTest(change=change), self.assertRaises(ValueError): service.freeze(self.payload())
            self.assertEqual(service.snapshot()['records'], [])

    def test_team_account_metadata_validated_atomically(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / 'config.json'
            path.write_text('{}', encoding='utf-8')
            store = ConfigStore(path)
            saved = store.set_portfolio_account({'owner': 'Analyst', 'strategy': 'Growth', 'benchmark': 'US:SPY', 'top5_limit': 70})
            self.assertEqual(saved['owner'], 'Analyst')
            before = store.read()
            for values in [{'owner': 'x'*61}, {'strategy': 'line\nbreak'}, {'top5_limit': 0}, {'benchmark': 'FUND:110022'}]:
                with self.assertRaises(ValueError): store.set_portfolio_account(values)
                self.assertEqual(store.read(), before)

    def test_adjusted_close_does_not_replace_chart_ohlc(self):
        dates = [int((datetime.now(timezone.utc)-timedelta(days=i)).timestamp()) for i in (4, 3, 2)]
        payload = {'chart': {'result': [{'meta': {'symbol': 'AAPL', 'currency': 'USD', 'dataGranularity': '1d'},
            'timestamp': dates, 'indicators': {'quote': [{'open': [100]*3, 'high': [101]*3, 'low': [99]*3, 'close': [100]*3, 'volume': [1000]*3}], 'adjclose': [{'adjclose': [50]*3}]}}], 'error': None}}
        with patch('quant_news_monitor.portfolio_chart._request_json', return_value=payload):
            chart = fetch_stock_candles('AAPL', '6m', mode='daily')
        self.assertEqual(chart['candles'][-1]['close'], 100)
        self.assertEqual(chart['candles'][-1]['adjusted_close'], 50)


if __name__ == '__main__':
    unittest.main()
