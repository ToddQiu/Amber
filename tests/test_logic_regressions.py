import copy
import json
import sqlite3
import unittest
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from quant_news_monitor.analyzers import RuleAnalyzer
from quant_news_monitor.market_scanner import EvidenceArticle, MarketMovementScanner, MovementCandidate, _article_rank
from quant_news_monitor.models import NewsItem
from quant_news_monitor.movement_reason import movement_reason
from quant_news_monitor.portfolio_alerts import evaluate_risk
from quant_news_monitor.portfolio_monitor import build_portfolio_analysis
from quant_news_monitor.storage import NewsStore


NOW = datetime(2026, 10, 22, 14, tzinfo=timezone.utc)


class PortfolioLogicRegressions(unittest.TestCase):
    def setUp(self):
        self.identity = patch('quant_news_monitor.security_master.cached_identity', return_value=None)
        self.identity.start()
        self.addCleanup(self.identity.stop)
        self.positions = [{'market': 'US', 'symbol': 'TEST', 'quantity': 10, 'average_cost': 100,
                           'currency': 'USD', 'risk_settings': {'enabled': True, 'weight_max_pct': 50}}]
        self.snapshot = {'status': 'live', 'quotes': [{'symbol': 'TEST', 'price': 80, 'previous_close': 90,
            'status': 'live', 'currency': 'USD', 'quote_time': NOW.isoformat()}], 'fx_rates': {'CNY': 1}}
        self.account = {'base_currency': 'USD', 'principal': 1000, 'principal_currency': 'USD', 'cash': 0}

    def analyze(self):
        return build_portfolio_analysis(self.positions, self.snapshot, [], [], now=NOW, account=self.account)

    def test_retained_or_invalid_prices_do_not_claim_current_principal_return(self):
        original = copy.deepcopy(self.snapshot)
        for fields in [{'status': 'stale'}, {'status': 'error'}, {'status': 'waiting'}, {'price': 0},
                       {'price': -1}, {'quote_time': (NOW-timedelta(days=30)).isoformat()},
                       {'quote_time': None}, {'quote_time': 'invalid'}, {'quote_error': 'offline'},
                       {'quote_time': (NOW+timedelta(hours=1)).isoformat()}]:
            with self.subTest(fields=fields):
                self.snapshot = copy.deepcopy(original)
                self.snapshot['quotes'][0].update(fields)
                result = self.analyze()['summary']
                self.assertNotEqual(result['principal_status'], 'available')
                self.assertIsNone(result['principal_return_pct'])
                self.assertIsNone(result['principal_loss_pct'])
                self.assertFalse(result['valuation_current'])
                self.assertIsNone(result['daily_pnl_base'])
        self.snapshot = original
        self.snapshot['restored_from_cache'] = True
        self.assertIsNone(self.analyze()['summary']['principal_return_pct'])

    def test_legacy_principal_cannot_bypass_quote_freshness(self):
        self.snapshot['fx_rates']['USD'] = 7.2
        for stamp in [None, 'invalid', (NOW-timedelta(days=30)).isoformat()]:
            with self.subTest(stamp=stamp):
                self.snapshot['quotes'][0]['quote_time'] = stamp
                result = build_portfolio_analysis(self.positions, self.snapshot, [], [],
                    now=NOW, principal_cny=7200)['summary']
                self.assertNotEqual(result['principal_status'], 'available')
                self.assertIsNone(result['principal_return_pct'])
                self.assertIsNone(result['principal_pnl_cny'])

    def test_verified_close_is_valid_and_does_not_mutate_the_account(self):
        self.snapshot['quotes'][0].update(status='closed', quote_time=(NOW-timedelta(days=1)).isoformat())
        original = copy.deepcopy((self.positions, self.snapshot, self.account))
        result = self.analyze()['summary']
        self.assertAlmostEqual(result['principal_return_pct'], -20)
        self.assertTrue(result['valuation_current'])
        self.assertEqual((self.positions, self.snapshot, self.account), original)

    def test_native_currency_weights_and_alerts_ignore_unrelated_fx_failure(self):
        for currency, market, symbol in [('USD', 'US', 'TEST'), ('CNY', 'CN', '601169.SS')]:
            with self.subTest(currency=currency):
                self.positions[0].update(currency=currency, market=market, symbol=symbol)
                self.snapshot['quotes'][0].update(currency=currency, symbol=symbol)
                self.snapshot.update(status='partial', fx_valid=False, errors=['USD_KRW: unavailable'])
                self.account.update(base_currency=currency, principal_currency=currency)
                result = self.analyze()
                self.assertEqual(result['positions'][0]['weight_pct'], 100)
                self.assertEqual(result['summary']['top_position_weight_pct'], 100)
                self.assertEqual(result['allocations'][0]['weight_pct'], 100)
                if currency == 'USD':
                    self.assertIsNone(result['allocations'][0]['value_cny'])
                self.assertNotEqual(result['analysis']['title'], '估值数据不完整')
                state, events = evaluate_risk(result, self.snapshot, {}, NOW)
                self.assertEqual([e['kind'] for e in events], ['weight_max_pct'])
                self.assertAlmostEqual(result['summary']['principal_return_pct'], -20)

    def test_only_required_fx_controls_current_valuation_and_weight_alerts(self):
        self.account.update(base_currency='CNY', principal_currency='CNY', principal=7200)
        self.snapshot.update(status='partial', fx_valid=False, fx_rates={'USD': 7.2, 'CNY': 1},
            fx_details={'USD_CNY': {'price': 7.2, 'status': 'live', 'quote_time': NOW.isoformat()},
                        'USD_KRW': {'price': 1400, 'status': 'stale'}}, errors=['USD_KRW: unavailable'])
        result = self.analyze()
        self.assertAlmostEqual(result['summary']['principal_return_pct'], -20)
        self.assertEqual(len(evaluate_risk(result, self.snapshot, {}, NOW)[1]), 1)
        self.snapshot['fx_details']['USD_CNY']['status'] = 'stale'
        result = self.analyze()
        self.assertEqual(result['summary']['net_assets_base'], 5760)
        self.assertIsNone(result['summary']['principal_return_pct'])
        self.assertIsNone(result['summary']['daily_pnl_base'])
        self.assertFalse(result['summary']['valuation_current'])
        self.assertEqual(evaluate_risk(result, self.snapshot, {}, NOW)[1], [])

    def test_missing_position_does_not_renormalize_known_weights_to_100(self):
        self.positions.append({**self.positions[0], 'symbol': 'MISSING'})
        result = self.analyze()
        self.assertFalse(result['summary']['positions_valuation_complete'])
        self.assertTrue(all(row['weight_pct'] is None for row in result['positions']))
        self.assertIsNone(result['summary']['top_position_weight_pct'])
        self.assertEqual(evaluate_risk(result, self.snapshot, {}, NOW)[1], [])

    def test_legacy_cny_account_ignores_other_portfolios_fx_failure(self):
        self.positions[0].update(market='CN', symbol='601169.SS', currency='CNY')
        self.snapshot['quotes'][0].update(symbol='601169.SS', currency='CNY')
        self.snapshot.update(status='partial', errors=['USD_KRW: offline'], fx_valid=False)
        summary = build_portfolio_analysis(self.positions, self.snapshot, [], [],
            principal_cny=1000, now=NOW)['summary']
        self.assertAlmostEqual(summary['principal_return_pct'], -20)

    def test_stale_principal_fx_does_not_invalidate_native_holdings_but_blocks_return(self):
        self.account.update(principal=7200, principal_currency='CNY')
        self.snapshot.update(fx_rates={'USD': 7.2},
            fx_details={'USD_CNY': {'price': 7.2, 'status': 'stale'}})
        summary = self.analyze()['summary']
        self.assertTrue(summary['valuation_current'])
        self.assertEqual(summary['net_assets_base'], 800)
        self.assertEqual(summary['principal_base'], 1000)
        self.assertIsNone(summary['principal_return_pct'])

    def test_directory_preserves_restored_runtime_for_the_overview(self):
        from types import SimpleNamespace
        from quant_news_monitor.webapp import AppState
        self.snapshot['restored_from_cache'] = True
        state = SimpleNamespace(portfolio_monitor=SimpleNamespace(snapshot=lambda book_id: self.snapshot))
        result = AppState.portfolio_directory(state, raw={
            'portfolio': {**self.account, 'positions': self.positions}})['portfolios'][0]
        self.assertTrue(result['runtime']['restored_from_cache'])
        self.assertFalse(result['summary']['valuation_current'])


class MovementLogicRegressions(unittest.TestCase):
    def item(self, title, summary=''):
        return NewsItem('US', 'AVTX', title, summary, 'test', 'https://example.com/news', NOW,
                        target_name='Avalo Therapeutics', target_aliases=('Avalo Therapeutics',))

    def test_target_revision_does_not_override_conflicting_fundamental_evidence(self):
        for title, summary in [
            ('Wedbush raises Avalo Therapeutics price target to $34 from $22', 'Avalo Therapeutics cuts guidance'),
            ('Wedbush adjusts Avalo Therapeutics price target to $22 from $34', 'Avalo Therapeutics raises guidance')]:
            with self.subTest(title=title):
                item = self.item(title, summary)
                analysis = RuleAnalyzer().analyze(item)
                self.assertEqual(analysis.metadata['evidence_status'], 'mixed')
                result = movement_reason(item, analysis, -10, NOW)
                self.assertEqual(result['relation'], 'mixed')
                self.assertIn(summary, [r['text'] for r in result['facts']])
                self.assertIn('净影响尚不明确', result['summary'])

    def test_maintained_dividend_or_other_company_rating_is_not_target_rating(self):
        base = 'Wedbush raises Avalo Therapeutics price target to $34 from $22'
        for extra in [', company maintains its dividend', '. Apple maintains its Outperform rating',
                      ', maintains revenue guidance', ', maintains its rating under review']:
            item = self.item(base + extra)
            result = movement_reason(item, RuleAnalyzer().analyze(item), 10, NOW)
            self.assertNotIn('同时维持原评级', result.get('fact_summary', ''))
        item = self.item(base + ', maintains Outperform Rating')
        self.assertIn('同时维持原评级', movement_reason(item, RuleAnalyzer().analyze(item), 10, NOW)['fact_summary'])

    def test_invalid_top_article_does_not_hide_lower_ranked_valid_evidence(self):
        candidate = MovementCandidate('US', 'AVTX', 'Avalo Therapeutics, Inc.', 'NASDAQ', 'Health',
                                      'USD', 10, -39.23, 1e6, 4, 1e9, 'price', 95)
        articles = []
        for title, category, age in [('AVTX stock plunges 39% after earnings', 'earnings', 1),
                                     ('Avalo Therapeutics cuts guidance', 'guidance', 40)]:
            when = NOW-timedelta(hours=age)
            rank = _article_rank(candidate, title, '', category, -1, when, NOW)
            articles.append(EvidenceArticle(title, '', 'test', 'https://example.com/news', when, category, -1, rank))
        scanner = MarketMovementScanner(RuleAnalyzer(), now=lambda: NOW)
        with patch('quant_news_monitor.market_scanner._fetch_bing_articles', return_value=articles):
            movement = scanner._explain_candidate(candidate, 'audit', NOW)
        self.assertEqual(movement.evidence_title, articles[1].title)
        self.assertEqual(movement.reason_details['status'], 'linked')

    def test_saved_v1_evidence_is_rechecked_without_overwriting_raw_records(self):
        from quant_news_monitor.market_scanner import _movement_from_candidate
        candidate = MovementCandidate('US', 'AVTX', 'Avalo Therapeutics, Inc.', 'NASDAQ', 'Health',
                                      'USD', 10, -10, 1e6, 4, 1e9, 'price', 95)
        title = 'Wedbush raises Avalo Therapeutics price target to $34 from $22'
        evidence = EvidenceArticle(title, '', 'test', 'https://example.com/news', NOW, 'analyst', 1, 10)
        old = {'version': 1, 'status': 'linked', 'relation': 'opposed', 'facts': [
            {'text': title}, {'text': 'Avalo Therapeutics cuts guidance'}]}
        movement = _movement_from_candidate(candidate, 'test', NOW, category='analyst', summary='old summary',
            confidence=.5, evidence=evidence, analyzer='old', reason_details=old)
        with TemporaryDirectory() as folder:
            path = Path(folder)/'news.db'
            store = NewsStore(path)
            with patch('quant_news_monitor.storage.utc_now', return_value=NOW):
                store.save_market_movements([movement])
            result = store.latest_market_movements()[0]
            self.assertEqual(result['reason_details']['version'], 3)
            self.assertEqual(result['reason_details']['relation'], 'mixed')
            with closing(sqlite3.connect(path)) as db:
                self.assertEqual(json.loads(db.execute('SELECT reason_details FROM market_movements').fetchone()[0]), old)


if __name__ == '__main__':
    unittest.main()
