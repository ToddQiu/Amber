import copy
import importlib.util
import json
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from quant_news_monitor.config_store import ConfigStore
from quant_news_monitor.portfolio_monitor import build_portfolio_analysis
from quant_news_monitor.portfolio_chart import fetch_portfolio_chart
from quant_news_monitor.portfolio_export import _quote_fields
from quant_news_monitor.security_master import normalize

spec = importlib.util.spec_from_file_location('migration', Path(__file__).parents[1] / 'deploy/migrate_wenzhou_instruments.py')
migration = importlib.util.module_from_spec(spec)
spec.loader.exec_module(migration)
BOOK = 'a' * 32


def source():
    return {'portfolio': {'name': 'Other', 'positions': []}, 'watchlist': [], 'portfolios': [{
        'id': BOOK, 'name': '温州实盘', 'positions': [], 'base_currency': 'CNY',
        'cash_mode': 'manual', 'cash_balances': {'CNY': 672633.21},
        'receivable_balances': {'CNY': 1500000},
        'receivable_positions': [{'name': 'GC007', 'quantity': 15000, 'displayed_cost': 100,
                                 'market_value_cny': 1500000, 'symbol': '204007.SS'}],
        'unresolved_positions': [{'name': '黄金9999', 'quantity': 5900, 'displayed_cost': 10.1986,
                                 'market_value_cny': 43353.2, 'symbol': None}],
        'position_imports': [dict(id='repo', name='GC007', symbol='204007.SS', recorded_at='2026-11-26T14:00:00Z'),
                             dict(id='gold', name='黄金9999', symbol=None, recorded_at='2026-11-26T14:00:00Z')]}]}


class NormalInstrumentsTests(TestCase):
    def test_migration_preserves_history_cash_and_other_books_and_is_idempotent(self):
        old = source()
        data = migration.migrate(old, BOOK)
        book = data['portfolios'][0]
        self.assertEqual(data['portfolio'], old['portfolio'])
        self.assertEqual(old['portfolios'][0]['positions'], [])
        self.assertEqual(book['cash_balances'], old['portfolios'][0]['cash_balances'])
        self.assertEqual(book['receivable_balances'], {'CNY': 0})
        self.assertEqual(book['receivable_positions'] + book['unresolved_positions'], [])
        self.assertEqual([r['id'] for r in book['position_imports']], ['repo', 'gold'])
        self.assertEqual(book['position_imports'][1]['symbol'], '518850.SS')
        self.assertNotIn('trades', book)
        self.assertEqual(migration.migrate(data, BOOK), data)
        book['positions'].clear()  # A later closure must not be undone by rerunning migration.
        self.assertEqual(migration.migrate(data, BOOK), data)

    def test_rates_never_become_principal_prices_or_fake_daily_returns(self):
        book = migration.migrate(source(), BOOK)['portfolios'][0]
        now = datetime(2026, 11, 27, 8, 15, tzinfo=timezone.utc)
        quotes = [dict(symbol='204007.SS', price=1.43, previous_close=1.42, change_pct=.7),
                  dict(symbol='518850.SS', price=7.529, previous_close=7.348, change_pct=2.463255)]
        for q in quotes:
            q.update(currency='CNY', status='closed', quote_time=now.isoformat())
        result = build_portfolio_analysis(book['positions'], dict(status='live', quotes=quotes, fx_rates={'CNY':1}), [], [], now=now, account=book)
        repo, gold = result['positions']
        self.assertEqual(repo['market_value_base'], 1500000)
        self.assertEqual(repo['repo_rate_pct'], 1.43)
        self.assertEqual(repo['pnl_base'], 0)
        self.assertIsNone(repo['daily_pnl_base'])
        self.assertFalse(repo['signal_available'])
        self.assertAlmostEqual(gold['market_value_base'], 44421.1)
        self.assertAlmostEqual(gold['pnl_base'], -15750.64)
        self.assertAlmostEqual(result['summary']['net_assets_base'], 2217054.31)
        self.assertEqual(result['recorded_assets'], [])
        self.assertIn('年化利率：1.430%', _quote_fields(repo)['报价说明'])
        result = build_portfolio_analysis(book['positions'][:1], dict(status='live', quotes=[], fx_rates={'CNY':1}), [], [], now=now, account={})
        self.assertEqual(result['positions'][0]['market_value_base'], 1500000)
        self.assertIsNone(result['positions'][0]['repo_rate_pct'])

    def test_regular_adjustment_and_ledger_work_for_both_instruments(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp)/'config.json'
            data = migration.migrate(source(), BOOK)
            path.write_text(json.dumps(data), encoding='utf-8')
            store = ConfigStore(path)
            for symbol in ('GC007', '518850.SS'):
                position = store.adjust_position(dict(portfolio_id=BOOK, market='CN', symbol=symbol, action='sell',
                    quantity=1, execution_price=100 if symbol == 'GC007' else 7.529, fee=0,
                    trade_date='2026-11-27', sell_reason='测试结算', cost_fees_confirmed=True))
                self.assertIsNotNone(position)
            book = store.read()['portfolios'][0]
            self.assertEqual(len(book['trades']), 2)
            self.assertEqual(len(book['position_imports']), 2)
            self.assertEqual(book['trades'][0]['symbol'], '204007.SS')

    def test_repo_chart_rates_and_identity(self):
        self.assertEqual(normalize('CN', 'GC007'), ('CN', '204007.SS'))
        self.assertEqual(normalize('CN', '204007'), ('CN', '204007.SS'))
        with patch('quant_news_monitor.portfolio_chart._fetch_primary_chart', return_value={'note':'公开来源'}):
            chart = fetch_portfolio_chart('CN', '204007.SS')
        self.assertEqual(chart['currency'], '%')
        self.assertIn('年化利率', chart['note'])
