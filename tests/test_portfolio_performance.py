import copy
import json
import unittest
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlparse

from quant_news_monitor.portfolio_research import PortfolioResearch, fetch_performance_history
from quant_news_monitor.market_sessions import CalendarUnavailable
from quant_news_monitor.research_ledger import ResearchLedger


def payload():
    dates = ['2025-12-31T14:30:00Z', '2026-01-02T14:30:00Z', '2026-11-06T14:30:00Z']
    return {'chart': {'result': [{'meta': {'symbol': 'AAPL', 'currency': 'USD', 'dataGranularity': '1d', 'regularMarketTime': int(datetime(2026, 11, 6, 21, tzinfo=timezone.utc).timestamp())},
            'timestamp': [int(datetime.fromisoformat(day.replace('Z', '+00:00')).timestamp()) for day in dates],
            'indicators': {'quote': [{'close': [100, 101, 110]}], 'adjclose': [{'adjclose': [98, 99, 110]}]}}]}}


class PerformanceHistoryTests(unittest.TestCase):
    def test_repo_analysis_uses_principal_metadata_without_requesting_price_history(self):
        with patch('quant_news_monitor.portfolio_chart._request_json', side_effect=AssertionError('repo rate is not a price')) as request:
            for recent in (False, True):
                result = fetch_performance_history('CN:204007.SS', 2026, recent=recent)
                self.assertEqual(result['valuation_kind'], 'repo_principal')
                self.assertEqual(result['currency'], 'CNY')
                self.assertEqual(result['points'], [])
                self.assertIn('本金', result['source'])
            request.assert_not_called()

    def setUp(self):
        def session(market, day):
            hour = 18 if day.isoformat() == '2026-11-27' else 21
            return SimpleNamespace(close=datetime(day.year, day.month, day.day, hour, tzinfo=timezone.utc))
        self.calendar = patch('quant_news_monitor.portfolio_research._PERFORMANCE_CALENDAR.session', side_effect=session)
        self.calendar.start(); self.addCleanup(self.calendar.stop)

    def test_selected_year_requests_prior_year_anchor_and_keeps_adjustment(self):
        now = datetime(2026, 11, 7, 1, tzinfo=timezone.utc)
        with patch('quant_news_monitor.portfolio_chart._request_json', return_value=payload()) as request:
            result = fetch_performance_history('US:AAPL', 2026, now=now)
        query = parse_qs(urlparse(request.call_args.args[0]).query)
        self.assertEqual(datetime.fromtimestamp(int(query['period1'][0]), timezone.utc).date().isoformat(), '2025-12-15')
        self.assertEqual(query['interval'], ['1d'])
        self.assertEqual(result['points'][0], {'time': '2025-12-31', 'close': 100, 'adjusted_close': 98})
        self.assertEqual(result['currency'], 'USD')
        self.assertIn('history', result['source_url'])

    def test_unfinished_market_day_is_not_a_completed_return(self):
        with patch('quant_news_monitor.portfolio_chart._request_json', return_value=payload()):
            before = fetch_performance_history('US:AAPL', 2026, now=datetime(2026, 11, 6, 20, 45, tzinfo=timezone.utc))
            after = fetch_performance_history('US:AAPL', 2026, now=datetime(2026, 11, 6, 21, 30, tzinfo=timezone.utc))
        self.assertEqual(len(before['points']), 2)
        self.assertEqual(len(after['points']), 3)

    def test_after_close_does_not_promote_a_stale_intraday_source_to_final_close(self):
        body = payload(); body['chart']['result'][0]['meta']['regularMarketTime'] = int(datetime(2026, 11, 6, 18, tzinfo=timezone.utc).timestamp())
        with patch('quant_news_monitor.portfolio_chart._request_json', return_value=body):
            result = fetch_performance_history('US:AAPL', 2026, now=datetime(2026, 11, 6, 21, 30, tzinfo=timezone.utc))
        self.assertEqual(len(result['points']), 2)

    def test_quote_one_minute_before_close_is_not_a_final_close(self):
        body = payload(); body['chart']['result'][0]['meta']['regularMarketTime'] = int(datetime(2026, 11, 6, 20, 59, tzinfo=timezone.utc).timestamp())
        with patch('quant_news_monitor.portfolio_chart._request_json', return_value=body):
            result = fetch_performance_history('US:AAPL', 2026, now=datetime(2026, 11, 6, 21, 30, tzinfo=timezone.utc))
        self.assertEqual(len(result['points']), 2)

    def test_shortened_session_uses_calendar_close_and_unavailable_calendar_excludes_today(self):
        body = payload(); result = body['chart']['result'][0]
        result['timestamp'][-1] = int(datetime(2026, 11, 27, 14, 30, tzinfo=timezone.utc).timestamp())
        result['meta']['regularMarketTime'] = int(datetime(2026, 11, 27, 18, tzinfo=timezone.utc).timestamp())
        now = datetime(2026, 11, 27, 18, 30, tzinfo=timezone.utc)
        with patch('quant_news_monitor.portfolio_chart._request_json', return_value=body):
            accepted = fetch_performance_history('US:AAPL', 2026, now=now)
            with patch('quant_news_monitor.portfolio_research._PERFORMANCE_CALENDAR.session', side_effect=CalendarUnavailable('fixture')):
                excluded = fetch_performance_history('US:AAPL', 2026, now=now)
        self.assertEqual(accepted['points'][-1]['time'], '2026-11-27')
        self.assertEqual(excluded['points'][-1]['time'], '2026-01-02')

    def test_identity_currency_and_interval_are_validated(self):
        for field, value in [('symbol', 'MSFT'), ('currency', 'HKD'), ('dataGranularity', '1wk')]:
            body = payload(); body['chart']['result'][0]['meta'][field] = value
            with self.subTest(field=field), patch('quant_news_monitor.portfolio_chart._request_json', return_value=body):
                with self.assertRaisesRegex(ValueError, '不一致'):
                    fetch_performance_history('US:AAPL', 2026)

    def test_missing_adjustment_stays_missing_and_invalid_year_never_fetches(self):
        body = payload(); body['chart']['result'][0]['indicators']['adjclose'] = []
        with patch('quant_news_monitor.portfolio_chart._request_json', return_value=body):
            result = fetch_performance_history('US:AAPL', 2026, now=datetime(2026, 11, 7, tzinfo=timezone.utc))
        self.assertTrue(all(row['adjusted_close'] is None for row in result['points']))
        for year in [True, '2026', 1999, 9999]:
            with self.subTest(year=year), patch('quant_news_monitor.portfolio_chart._request_json') as request:
                with self.assertRaises(ValueError):
                    fetch_performance_history('US:AAPL', year)
                request.assert_not_called()

    def test_failures_do_not_reuse_another_year_and_records_remain_portfolio_scoped(self):
        other_id = 'a' * 32
        raw = {'portfolio': {'positions': [{'market': 'US', 'symbol': 'AAPL'}, {'market': 'US', 'symbol': 'MSFT'}]},
               'portfolios': [{'id': other_id, 'positions': [{'market': 'US', 'symbol': 'NVDA'}]}]}
        def history(target, year, **kwargs):
            if target == 'US:MSFT': raise OSError('fixture offline')
            return {'year': year, 'currency': 'USD', 'source': 'fixture', 'points': [{'time': f'{year}-01-02', 'close': 100, 'adjusted_close': 100}]}
        with TemporaryDirectory() as root:
            app = SimpleNamespace(research_ledger=ResearchLedger(Path(root) / 'research.db'), config_store=SimpleNamespace(read=lambda: copy.deepcopy(raw)))
            research, other = PortfolioResearch(app), PortfolioResearch(app, other_id)
            with patch('quant_news_monitor.portfolio_research.fetch_performance_history', side_effect=history):
                research._collect_performance(2025); other._collect_performance(2026)
            result = research.snapshot()['performance']
            self.assertEqual(set(result['histories']), {'US:AAPL'})
            self.assertIn('US:MSFT', result['errors'][0])
            self.assertEqual(result['year'], 2025)
            self.assertFalse(result['busy'])
            self.assertEqual(set(other.snapshot()['performance']['histories']), {'US:NVDA'})
            restored = PortfolioResearch(app).snapshot()['performance']
            self.assertEqual(restored['year'], 2025)
            self.assertEqual(restored['histories'], result['histories'])
            with patch('quant_news_monitor.portfolio_research.fetch_performance_history', side_effect=OSError('source down')):
                research._collect_performance(2026)
            self.assertEqual(research.snapshot()['performance']['histories'], {})
            self.assertEqual(research.snapshot()['performance']['year'], 2026)

    def test_busy_refresh_is_not_started_twice(self):
        with TemporaryDirectory() as root:
            app = SimpleNamespace(research_ledger=ResearchLedger(Path(root) / 'research.db'))
            research = PortfolioResearch(app); research.performance_busy = True
            with patch('quant_news_monitor.portfolio_research.threading.Thread') as thread:
                self.assertFalse(research.refresh_performance(2026)); thread.assert_not_called()


if __name__ == '__main__':
    unittest.main()
