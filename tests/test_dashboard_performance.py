import copy
import json
import threading
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.request import urlopen

from test_webapp import make_config
from quant_news_monitor.webapp import AppState, DashboardServer


class DashboardPerformanceTests(unittest.TestCase):
    def test_news_window_is_filtered_before_serialization_and_expands_on_settings_change(self):
        from datetime import timedelta
        from quant_news_monitor.models import NewsItem, utc_now
        from quant_news_monitor.analyzers import RuleAnalyzer
        from quant_news_monitor.storage import NewsStore
        from quant_news_monitor import storage
        config = json.loads(self.state.config_path.read_text(encoding='utf-8'))
        config['lookback_hours'] = 24
        self.state.config_path.write_text(json.dumps(config), encoding='utf-8')
        store = NewsStore(Path(self.folder.name) / 'data' / 'monitor.db')
        for age in (1, 48):
            item = NewsItem('US', 'MU', f'Micron report {age}', '', 'manual',
                f'https://example.com/{age}', utc_now()-timedelta(hours=age))
            store.add_items([item])
            store.save_analysis(item, RuleAnalyzer().analyze(item), utc_now())
        with patch.object(storage, '_serialize_news_row', wraps=storage._serialize_news_row) as serialize:
            data = self.state._news_inputs(store.database_path)['value']
            self.assertEqual(len(data['news']), 1)
            self.assertEqual(serialize.call_count, 1)
        self.assertEqual(data['total_news'], 2)
        self.assertEqual(len(store.recent_news(100)), 2)
        config['lookback_hours'] = 72
        self.state.config_path.write_text(json.dumps(config), encoding='utf-8')
        self.assertEqual(len(self.state._news_inputs(store.database_path)['value']['news']), 2)

    def setUp(self):
        self.folder = TemporaryDirectory()
        self.state = AppState(make_config(Path(self.folder.name)), start_asset_monitor=False)
        self.addCleanup(self.folder.cleanup)
        self.addCleanup(self.state.shutdown)

    def test_compact_policy_factors_keep_scores_without_repeating_full_evidence(self):
        from quant_news_monitor.models import utc_now, iso_utc
        post = {'id':'qa-policy', 'url':'https://example.com/policy', 'created_at':iso_utc(utc_now()),
                'text':'China tariffs hurt Micron semiconductor exports',
                'analysis':{'theme_signals':{'china':-1, 'tariffs':-1},'general_score':-0.5,'confidence':0.8},
                'facts':{'title':'China tariffs hurt semiconductor exports', 'text':'evidence '*5000}}
        original = self.state.trump_monitor.snapshot()
        with patch.object(self.state.trump_monitor, 'snapshot', return_value={**original, 'posts':[post]}):
            full = self.state.dashboard()
            brief = self.state.dashboard(compact=True)
        expected = full['watchlist'][0]['trump_factor']
        actual = brief['watchlist'][0]['trump_factor']
        self.assertTrue(expected['evidence'])
        self.assertFalse(actual.get('evidence'))
        self.assertEqual(actual['post_count'], expected['post_count'])
        self.assertAlmostEqual(actual['score'], expected['score'], places=3)
        self.assertEqual(actual['latest_post_url'], expected['latest_post_url'])
        self.assertLess(len(json.dumps(brief)), len(json.dumps(full)) / 2)

    def test_portfolio_snapshot_keeps_analysis_and_changes_without_global_assembly(self):
        self.state.config_store.add_position({'market':'US', 'symbol':'MU', 'quantity':1,'average_cost':100})
        full = self.state.dashboard(compact=True)
        with patch.object(self.state, 'dashboard', side_effect=AssertionError('whole dashboard queried')), \
             patch('quant_news_monitor.webapp.NewsStore.latest_market_movements', side_effect=AssertionError('market scan queried')):
            result = self.state.portfolio_snapshot('default')
            self.assertNotIn('news', result)
            self.assertEqual(result['portfolio']['summary'], full['portfolio']['summary'])
            self.assertEqual(result['portfolio']['positions'], full['portfolio']['positions'])
            self.state.config_store.remove_position('US','MU')
            after = self.state.portfolio_snapshot('default')
            self.assertEqual(after['portfolio']['positions'], [])
            self.assertEqual(after['portfolios'][0]['summary']['position_count'],0)
            other = self.state.config_store.save_portfolio('Other')['id']
            self.assertEqual(self.state.portfolio_snapshot(other)['portfolio']['id'],other)
            with self.assertRaises(ValueError): self.state.portfolio_snapshot('missing')

    def test_runtime_poll_does_not_read_or_assemble_news(self):
        with patch('quant_news_monitor.webapp.NewsStore', side_effect=AssertionError('status queried news')):
            result = self.state.runtime_snapshot('default')
        self.assertIn('scan_in_progress', result['runtime'])
        self.assertIn('refresh_in_progress', result['portfolio']['runtime'])
        self.assertNotIn('news', result)

    def test_compact_snapshot_keeps_summary_and_lazy_trade_details(self):
        trade = self.state.config_store.add_historical_trade({'market':'US', 'symbol':'MU',
            'quantity':2, 'average_cost':100, 'execution_price':110, 'fee':1,
            'cost_fees_confirmed':True, 'trade_date':'2026-11-01', 'sell_reason':'止盈'})
        full = self.state.dashboard()
        brief = self.state.dashboard(compact=True)
        self.assertEqual(full['portfolio']['trades']['summary'], brief['portfolio']['trades']['summary'])
        self.assertEqual(brief['portfolio']['trades']['records'], [])
        self.assertFalse(brief['portfolio']['trades']['records_loaded'])
        details = self.state.portfolio_details('default')
        self.assertEqual(details['trades']['records'][0]['id'], trade['id'])
        self.assertEqual(details['trades']['records'][0]['sell_reason'], '止盈')
        self.assertEqual(details['portfolio_id'], 'default')

    def test_repeated_brief_reads_share_news_but_account_edits_are_immediate(self):
        from quant_news_monitor.storage import NewsStore
        original = NewsStore.recent_news
        with patch.object(NewsStore, 'recent_news', autospec=True, side_effect=original) as read:
            self.state.dashboard(compact=True)
            self.state.config_store.set_portfolio_account({'cash':123, 'cash_currency':'CNY'})
            second = self.state.dashboard(compact=True)
            self.assertEqual(second['portfolio']['account']['cash'], 123)
            self.assertEqual(read.call_count, 1)
            self.state.invalidate_read_snapshots()
            self.state.dashboard(compact=True)
            self.assertEqual(read.call_count, 2)

    def test_details_do_not_cross_portfolios(self):
        other = self.state.config_store.save_portfolio('Other')['id']
        self.state.config_store.add_historical_trade({'market':'US', 'symbol':'MU',
            'quantity':1, 'average_cost':100, 'execution_price':110, 'fee':0,
            'cost_fees_confirmed':True, 'trade_date':'2026-11-01'})
        self.assertEqual(self.state.portfolio_details(other)['trades']['records'], [])
        with self.assertRaises(ValueError):
            self.state.portfolio_details('nonexistent')

    def test_cached_inputs_are_unchanged_by_response_decoration_or_caller_edits(self):
        from quant_news_monitor.models import NewsItem, utc_now
        from quant_news_monitor.analyzers import RuleAnalyzer
        from quant_news_monitor.storage import NewsStore
        store = NewsStore(Path(self.folder.name) / 'data' / 'monitor.db')
        item = NewsItem('US', 'MU', 'Micron raises guidance', '', 'manual',
                        'https://example.com/report', utc_now())
        store.add_items([item])
        store.save_analysis(item, RuleAnalyzer().analyze(item), utc_now())
        snapshot = self.state._news_inputs(store.database_path)
        original = copy.deepcopy(snapshot['value'])
        brief = self.state.dashboard(compact=True)
        news = self.state.news_snapshot(cached=True)
        self.assertTrue(brief['news'])
        brief['news'][0]['analysis_metadata']['changed'] = True
        news['news'][0]['title'] = 'caller edit'
        self.assertEqual(self.state._news_inputs(store.database_path)['value'], original)
        self.assertEqual(self.state.news_snapshot(cached=True)['news'][0]['title'], item.title)

    def test_http_compact_runtime_and_full_research_details(self):
        self.state.config_store.add_position({'market':'US', 'symbol':'MU', 'quantity':1, 'average_cost':100})
        card = self.state.research_ledger.save_card({'name':'Micron', 'target':'US:MU', 'kind':'stock',
            'stance':'neutral', 'facts':'完整正文' * 100})
        server = DashboardServer(('127.0.0.1', 0), self.state)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            def read(path):
                with urlopen(f'http://127.0.0.1:{server.server_port}{path}', timeout=5) as response:
                    return json.load(response)
            brief = read('/api/dashboard?details=0')
            self.assertFalse(brief['portfolio']['trades']['records_loaded'])
            self.assertEqual(len(brief['portfolio']['positions'][0]['workspace']['cards'][0]['facts']), 240)
            full = read('/api/portfolio/details?market=US&symbol=MU')
            self.assertEqual(full['cards'][0]['facts'], card['facts'])
            self.assertNotIn('news', read('/api/runtime'))
        finally:
            server.shutdown()
            server.server_close()
            thread.join(2)
