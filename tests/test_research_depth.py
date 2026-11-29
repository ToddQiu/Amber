import json
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from quant_news_monitor.config_store import ConfigStore
from quant_news_monitor.portfolio_research import PortfolioResearch, fetch_peers
from quant_news_monitor.research_ledger import ResearchLedger


class ResearchDepthTests(unittest.TestCase):
    def test_collect_fills_all_held_industries_and_keeps_prior_peer_evidence(self):
        with TemporaryDirectory() as directory:
            path = Path(directory)
            config = path / 'config.json'
            config.write_text(json.dumps({'portfolio': {'positions': [
                {'market': 'US', 'symbol': 'AAPL', 'quantity': 1, 'average_cost': 1, 'currency': 'USD'},
                {'market': 'CN', 'symbol': '601988.SS', 'quantity': 1, 'average_cost': 1, 'currency': 'CNY'}]}}))
            now = datetime.now(timezone.utc)
            date = (now + timedelta(days=35)).date().isoformat()
            identity = {'symbol': 'AAPL', 'name': 'Apple', 'market': 'US', 'exchange': 'NASDAQ', 'industry': 'Hardware', 'earnings_date': date,
                        'eps_forecast': 1.2, 'fiscal_quarter': 'Sep 2026', 'sources': [{'name': 'TradingView', 'url': 'https://example.com/tv'}, {'name': 'Nasdaq', 'url': 'https://example.com/nasdaq'}]}
            app = SimpleNamespace(config_store=ConfigStore(config), research_ledger=ResearchLedger(path/'research.db'),
                                  earnings_calendar=SimpleNamespace(query=lambda **kwargs: {'items': [identity], 'runtime': {'collected_at': now.isoformat()}}))
            service = PortfolioResearch(app)
            old_consensus = {'target': 'US:AAPL', 'observed_at': (now-timedelta(days=1)).isoformat(), 'annual': {'rows': []}}
            service.data['consensus'] = {'US:AAPL': old_consensus}
            service.data['peers'] = [{'target': 'CN:601398.SS', 'name': 'ICBC', 'observed_at': (now-timedelta(days=1)).isoformat()}]
            def fetch(rows, market='US', industry=None):
                return [{'target': 'US:AAPL' if market == 'US' else 'CN:601988.SS', 'name': 'Apple' if market == 'US' else 'Bank of China',
                         'market': market, 'industry': 'Hardware' if market == 'US' else 'Major Banks', 'sector': 'Tech' if market == 'US' else 'Finance', 'observed_at': now.isoformat()}]
            chart = {'currency': 'USD', 'source': 'QA', 'candles': [{'date': (now-timedelta(days=1)).date().isoformat(), 'close': 10, 'adjusted_close': 5}]}
            with patch('quant_news_monitor.portfolio_research.fetch_peers', side_effect=fetch) as metrics, patch('quant_news_monitor.portfolio_research.fetch_consensus', side_effect=OSError('QA offline')), patch('quant_news_monitor.portfolio_chart.fetch_portfolio_chart', return_value=chart):
                service._collect('US:AAPL')
            result = service.snapshot()
            self.assertFalse(result['error'])
            self.assertEqual(result['consensus']['US:AAPL'], old_consensus)
            self.assertTrue(any('年度一致预期未更新' in error for error in result['errors']))
            self.assertEqual({r['target'] for r in result['peers']}, {'US:AAPL', 'CN:601988.SS', 'CN:601398.SS'})
            self.assertTrue(any(call.args[1:] == ('CN',) for call in metrics.call_args_list))
            self.assertEqual(result['histories']['US:AAPL']['currency'], 'USD')
            event = result['events'][0]
            self.assertIn('Sep 2026', event['eps_basis'])
            self.assertEqual(event['source_url'], 'https://example.com/nasdaq')
            self.assertEqual(event['kind'], 'earnings')

    def test_scanner_quarterly_eps_does_not_invent_reporting_currency(self):
        values = ['601988', 'Bank of China', 'Finance', 'Major Banks', 100, 6, 5, 2, 10, 1794000000, 0.25,.6,2,10,12,15,None,'CNY','stock',['common'],True,None]
        response = SimpleNamespace(read=lambda size: json.dumps({'data': [{'s': 'SSE:601988', 'd': values}]}).encode())
        class Context:
            def __enter__(self): return response
            def __exit__(self, *args): pass
        with patch('quant_news_monitor.portfolio_research.urlopen', return_value=Context()):
            result = fetch_peers([], 'CN', 'Major Banks')[0]
        self.assertEqual(result['eps_forecast'], .25)
        self.assertIn('下一财季', result['eps_basis'])
        self.assertEqual(result['net_income']['currency'], 'unverified')
        self.assertNotIn('eps_currency', result)


if __name__ == '__main__':
    unittest.main()
