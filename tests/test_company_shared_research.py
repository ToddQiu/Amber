"""Real authenticated MH research target forwarding and shared-book filtering."""
import json
import unittest
from unittest.mock import patch
from urllib.parse import urlencode
import test_hosted_portfolio_workspace as _shared


class CompanySharedResearchTests(unittest.TestCase):
    setUp = _shared.SharedPortfolioWorkspaceTests.setUp
    tearDown = _shared.SharedPortfolioWorkspaceTests.tearDown
    request = _shared.SharedPortfolioWorkspaceTests.request
    api = _shared.SharedPortfolioWorkspaceTests.api
    member = _shared.SharedPortfolioWorkspaceTests.member

    def test_shared_company_research_forwards_target_and_keeps_book_scoping(self):
        target = 'CN:600177.SS'
        # This exercises authenticated research scoping, independently of live quote availability.
        with patch('quant_news_monitor.security_master.resolve', side_effect=lambda market, symbol: {
                'market': market, 'symbol': symbol, 'name': symbol, 'asset_type': 'etf' if symbol == '518850.SS' else 'stock'}):
            for symbol in ('600177.SS', '518850.SS'):
                self.state.config_store.add_position({'portfolio_id': self.book, 'market': 'CN',
                                                     'symbol': symbol, 'quantity': 1, 'average_cost': 10})
        research = self.state.get_portfolio_research(self.book)
        research.data.update(target=target, funds={
            '518850': {'name': '本组合黄金基金'}, 'SPY': {'name': '其他组合ETF资料'},
        }, posts=[
            {'id': 'visible', 'targets': [target], 'title': '本组合消息'},
            {'id': 'private', 'targets': ['US:MSFT'], 'title': '其他组合消息'},
            {'id': 'mixed', 'targets': [target, 'US:MSFT'], 'assessments': [
                {'target': target, 'score': 1}, {'target': 'US:MSFT', 'score': -1},
            ]},
        ])
        def assert_scoped(data):
            self.assertEqual(data['requested_target'], target)
            self.assertEqual(set(data['funds']), {'518850'})
            self.assertEqual([post['id'] for post in data['posts']], ['visible', 'mixed'])
            self.assertEqual(data['posts'][1]['targets'], [target])
            self.assertEqual(data['posts'][1]['assessments'], [{'target': target, 'score': 1}])

        with patch.object(research, 'ensure_analysis', return_value=False) as ensure_analysis, \
             patch.object(research, 'ensure_company', return_value=False) as ensure_company, \
             patch.object(research, 'snapshot', wraps=research.snapshot) as snapshot:
            # Exercise the authenticated MH route and its actual _BookResearch proxy.
            data = self.api('/api/portfolio/research?' + urlencode({'year': 2026, 'target': target}), self.winnie)
            assert_scoped(data)
            ensure_analysis.assert_called_once_with(2026)
            ensure_company.assert_called_once_with(target)
            snapshot.assert_called_once_with(2026, target=target)
            user = self.accounts.identify(self.winnie['Cookie'].split('=', 1)[1])
            shared = self.server.shared_state(user, self.server.member_state(user), self.book)
            wrapper = shared.get_portfolio_research(self.book)
            snapshot.reset_mock()
            assert_scoped(wrapper.snapshot(2026))
            snapshot.assert_called_once_with(2026)
            snapshot.reset_mock()
            assert_scoped(wrapper.snapshot())
            snapshot.assert_called_once_with(None)
        self.assertEqual(set(research.data['funds']), {'518850', 'SPY'})
        self.assertEqual(len(research.data['posts']), 3)
        self.api('/api/portfolio/research?' + urlencode({'target': target}), self.guest, status=403)
