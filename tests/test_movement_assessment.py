from copy import deepcopy
from datetime import datetime, timedelta, timezone
from pathlib import Path
from threading import Event
from types import SimpleNamespace
import json
import unittest
from unittest.mock import patch

from quant_news_monitor.config import AnalysisConfig
from quant_news_monitor.movement_assessment import automatic_assessment, calculations, _chart_context
from quant_news_monitor.movement_investigation import MovementInvestigation, movement_signature, collect_evidence
from quant_news_monitor.market_sessions import CalendarUnavailable
from quant_news_monitor.models import NewsItem


NOW = datetime(2026, 11, 27, 8, 10, tzinfo=timezone.utc)
MOVE = dict(market='HK', symbol='2687.HK', name='卓越睿新', price=187.90, change_pct=160.43,
            currency='HKD', volume=1_880_000, relative_volume=18.8, detected_at=NOW.isoformat(), scan_id='hk-1')
QUOTE = dict(symbol='2687.HK', price=187.90, change_pct=160.43, currency='HKD',
             quote_time=(NOW-timedelta(minutes=10)).isoformat(), source='腾讯财经', source_url='https://gu.qq.com/hk02687')
HISTORY = dict(QUOTE, source='Yahoo Finance', instrument_type='EQUITY', splits=[])
BENCHMARK = dict(symbol='^HSI', change_pct=1.2, quote_time=QUOTE['quote_time'], source='Yahoo Finance')


def context(**kwargs):
    return dict(pending=False, quote=deepcopy(QUOTE), history=deepcopy(HISTORY), benchmark=deepcopy(BENCHMARK), **kwargs)


class AutomaticAssessmentTests(unittest.TestCase):
    def test_large_move_is_calculated_not_checklist(self):
        result = automatic_assessment(MOVE, context=context(), now=NOW)
        rows = {row['key']: row for row in result['calculations']}
        self.assertAlmostEqual(rows['reference_price']['value'], 187.9/2.6043, places=6)
        self.assertAlmostEqual(rows['reverse_move_pct']['value'], (1/2.6043-1)*100, places=6)
        self.assertIn('1,780.00%', rows['volume_multiple']['text'])
        self.assertIn('100,000', rows['volume_multiple']['text'])
        self.assertEqual(rows['valuation_bridge']['value'], 2.6043)
        self.assertIn('不是已披露业绩或预测', rows['valuation_bridge']['text'])
        checks = {row['key']: row for row in result['checks']}
        self.assertEqual(checks['quote']['status'], 'verified')
        self.assertIn('+159.23', checks['benchmark']['text'])
        self.assertIn('未返回不等于', checks['corporate_actions']['text'])
        self.assertIn('原因仍未核实', result['conclusion'])
        self.assertFalse(result['hypotheses'])

    def test_price_fall_needs_asymmetric_recovery(self):
        rows = {row['key']: row for row in calculations(dict(MOVE, price=40, change_pct=-60))}
        self.assertEqual(rows['reference_price']['value'], 100)
        self.assertEqual(rows['reverse_move_pct']['value'], 150)
        self.assertIn('反弹 150.00%', rows['reverse_move_pct']['text'])

    def test_missing_invalid_math_is_not_zero_or_nan(self):
        for bad in (None, True, float('nan'), -100, -120):
            self.assertEqual(calculations(dict(MOVE, change_pct=bad)), [])
        rows = calculations(dict(MOVE, relative_volume=None, volume=0))
        self.assertNotIn('volume_multiple', [row['key'] for row in rows])
        json.dumps(automatic_assessment(MOVE, now=NOW), allow_nan=False)

    def test_no_earnings_scenario_for_unclassified_or_fund_instrument(self):
        self.assertNotIn('valuation_bridge', [row['key'] for row in calculations(MOVE)])
        data = context()
        data['history']['instrument_type'] = 'ETF'
        result = automatic_assessment(dict(MOVE, asset_type='stock'), context=data, now=NOW)
        self.assertNotIn('valuation_bridge', [row['key'] for row in result['calculations']])

    def test_mismatched_quotes_dont_become_market_excess_returns(self):
        data = context()
        data['quote']['price'] = 72
        result = automatic_assessment(MOVE, context=data, now=NOW)
        checks = {row['key']: row for row in result['checks']}
        self.assertEqual(checks['quote']['status'], 'conflict')
        self.assertEqual(checks['benchmark']['status'], 'missing')
        self.assertNotIn('+159.23', checks['benchmark']['text'])

    def test_other_trading_day_extended_future_or_foreign_index_not_compared(self):
        for changed_move, changed_benchmark in (
            (MOVE, dict(BENCHMARK, quote_time=(NOW-timedelta(days=1)).isoformat())),
            (dict(MOVE, movement_type='extended_price'), BENCHMARK),
            (MOVE, dict(BENCHMARK, quote_time=(NOW+timedelta(hours=1)).isoformat())),
            (MOVE, dict(BENCHMARK, quote_time=(NOW-timedelta(hours=2)).isoformat())),
            (MOVE, dict(BENCHMARK, symbol='^GSPC')),
        ):
            data = context()
            data['benchmark'] = changed_benchmark
            checks = {row['key']: row for row in automatic_assessment(changed_move, context=data, now=NOW)['checks']}
            self.assertEqual(checks['benchmark']['status'], 'missing')

    def test_currency_identity_and_staleness_are_checked(self):
        for invalid in (dict(QUOTE, currency='USD'), dict(QUOTE, symbol='0700.HK'),
                        dict(QUOTE, quote_time=(NOW-timedelta(days=8)).isoformat())):
            data = context()
            data.update(quote=invalid, history=None)
            checks = {row['key']: row for row in automatic_assessment(MOVE, context=data, now=NOW)['checks']}
            self.assertEqual(checks['quote']['status'], 'missing')

    def test_monday_intraday_scan_does_not_pair_friday_quotes_with_friday_index(self):
        monday = datetime(2026, 11, 30, 3, 0, tzinfo=timezone.utc)
        result = automatic_assessment(dict(MOVE, detected_at=monday.isoformat()), context=context(), now=monday)
        checks = {row['key']: row for row in result['checks']}
        self.assertEqual(checks['quote']['status'], 'conflict')
        self.assertEqual(checks['benchmark']['status'], 'missing')

    def test_weekend_and_preopen_resolve_previous_session_but_name_it(self):
        for moment in (datetime(2026, 11, 29, 16, 30, tzinfo=timezone.utc),
                       datetime(2026, 11, 30, 0, 30, tzinfo=timezone.utc)):
            result = automatic_assessment(dict(MOVE, detected_at=moment.isoformat()), context=context(), now=moment)
            checks = {row['key']: row for row in result['checks']}
            self.assertEqual(checks['quote']['status'], 'verified')
            self.assertEqual(checks['benchmark']['status'], 'verified')
            self.assertIn('行情交易日 2026-11-27', checks['benchmark']['text'])
            self.assertIn(moment.isoformat(), checks['quote']['text'])

    def test_missing_session_calendar_without_quote_time_cannot_claim_same_period(self):
        with patch('quant_news_monitor.movement_assessment._CALENDAR.session', side_effect=CalendarUnavailable('missing')):
            result = automatic_assessment(MOVE, context=context(), now=NOW)
        checks = {row['key']: row for row in result['checks']}
        self.assertEqual(checks['benchmark']['status'], 'missing')
        self.assertIn('交易日历未能确认', checks['quote']['text'])
        # An explicit source timestamp supplies the original trading period.
        with patch('quant_news_monitor.movement_assessment._CALENDAR.session', side_effect=CalendarUnavailable('missing')):
            result = automatic_assessment(dict(MOVE, quote_time=QUOTE['quote_time']), context=context(), now=NOW)
        self.assertEqual(next(row for row in result['checks'] if row['key'] == 'benchmark')['status'], 'verified')

    def test_late_article_is_not_prior_cause(self):
        late = dict(id='N1', title='卓越睿新(02687)股价上涨160%', source='public news',
                    published_at=(NOW+timedelta(minutes=1)).isoformat(), url='https://example.test/news', scope='title_only')
        result = automatic_assessment(MOVE, news=[late], context=context(), now=NOW+timedelta(minutes=2))
        checks = {row['key']: row for row in result['checks']}
        self.assertIn('0 条发布早于采样、1 条晚于采样', checks['events']['text'])
        self.assertIn('不作为此前行情', checks['events']['text'])
        self.assertIn('原因仍未核实', result['conclusion'])

    def test_volatility_trigger_report_is_written_as_observation_not_upside_cause(self):
        news = dict(id='N1', title='《異動股》卓越睿新(02687)觸發市調機制，現升逾倍',
                    source='etnet.com.hk', published_at=(NOW-timedelta(hours=1)).isoformat(),
                    url='https://www.etnet.com.hk/report', scope='title_only')
        result = automatic_assessment(MOVE, news=[news], context=context(), now=NOW)
        check = next(row for row in result['checks'] if row['key'] == 'reported_0')
        self.assertIn(news['title'], check['text'])
        self.assertIn('波动发生后的交易机制反应', check['text'])
        self.assertIn('不能反过来', check['text'])
        self.assertEqual(check['evidence'], ['N1'])

    def test_cooperation_headline_is_prioritized_without_inventing_profit_contribution(self):
        news = [dict(id=f'N{index}', title='卓越睿新(02687)股價大幅上升', source='AAstocks',
                     published_at=(NOW-timedelta(minutes=index)).isoformat(),
                     url=f'https://example.test/price{index}', scope='title_only') for index in range(1, 4)]
        news.append(dict(id='N4', title='卓越睿新旗下智慧樹與騰訊雲達成戰略合作大明白V5上線WorkBuddy',
                         source='Publisher', published_at=(NOW-timedelta(hours=1)).isoformat(),
                         url='https://example.test/partnership', scope='title_only'))
        result = automatic_assessment(MOVE, news=news, context=context(), now=NOW)
        check = next(row for row in result['checks'] if row['key'] == 'reported_0')
        self.assertEqual(check['evidence'], ['N4'])
        self.assertIn('智慧樹與騰訊雲', check['text'])
        self.assertIn('尚未建立合同金额、利润贡献与估值增量的量化对应', check['text'])
        self.assertIn('合作／产品报道线索', result['conclusion'])
        self.assertIn('原因仍未核实', result['conclusion'])

    def test_failed_sources_keep_calculations_and_exact_attempts(self):
        data = dict(pending=False, quote_attempt='腾讯财经', benchmark_attempt='Yahoo Finance 恒生指数',
                    news_audit=[dict(source='Bing News', status='error')])
        result = automatic_assessment(MOVE, context=data, now=NOW)
        checks = {row['key']: row for row in result['checks']}
        self.assertTrue(result['calculations'])
        self.assertIn('腾讯财经', checks['quote']['text'])
        self.assertIn('Bing News', checks['events']['text'])
        self.assertTrue(result['complete'])

    def test_chart_uses_last_prior_daily_close_not_range_first_close(self):
        target = int((NOW-timedelta(minutes=10)).timestamp())
        payload = dict(chart=dict(result=[dict(
            meta=dict(symbol='2687.HK', regularMarketPrice=187.9, regularMarketTime=target,
                      exchangeTimezoneName='Asia/Hong_Kong', currency='HKD', instrumentType='EQUITY', chartPreviousClose=50),
            timestamp=[target-2*86400, target-86400, target],
            indicators=dict(quote=[dict(close=[60, 72.15, 187.9])]),
            events=dict(splits={}),
        )]))
        with patch('quant_news_monitor.portfolio_chart._request_json', return_value=payload):
            result = _chart_context('2687.HK', NOW)
        self.assertEqual(result['previous_close'], 72.15)
        self.assertAlmostEqual(result['change_pct'], (187.9/72.15-1)*100)
        payload['chart']['result'][0]['meta']['symbol'] = '0700.HK'
        with patch('quant_news_monitor.portfolio_chart._request_json', return_value=payload):
            with self.assertRaises(ValueError):
                _chart_context('2687.HK', NOW)


class AutomaticInvestigationTests(unittest.TestCase):
    def test_keyless_initial_calculations_async_cache_and_model_isolation(self):
        config = SimpleNamespace(analysis=AnalysisConfig('rules', 'gpt-5-mini', None),
            storage=SimpleNamespace(database=Path('not-used.db')))
        entered, release = Event(), Event()
        def collect(*args, **kwargs):
            entered.set()
            release.wait(3)
            return []
        with patch('quant_news_monitor.movement_investigation.load_config', return_value=config), \
             patch('quant_news_monitor.movement_investigation.current_movement', return_value=deepcopy(MOVE)), \
             patch('quant_news_monitor.movement_investigation.collect_evidence', side_effect=collect) as evidence, \
             patch('quant_news_monitor.movement_investigation.collect_market_context', return_value=context()), \
             patch('quant_news_monitor.movement_investigation.model_investigation') as model:
            worker = MovementInvestigation(SimpleNamespace(config_path='unused.json'))
            try:
                first = worker.ensure('HK', '2687')
                self.assertEqual(first['status'], 'running')
                self.assertTrue(first['analysis']['calculations'])
                self.assertFalse(first['analysis']['complete'])
                self.assertNotEqual(first['movement_signature'], movement_signature(MOVE))
                self.assertTrue(entered.wait(1))
                self.assertEqual(worker.ensure('HK', '2687', force=True)['movement_signature'], first['movement_signature'])
                self.assertEqual(evidence.call_count, 1)
                self.assertEqual(worker.snapshot('HK', '0700', first['movement_signature'])['status'], 'error')
                self.assertEqual(worker.snapshot('HK', '2687')['status'], 'idle')
                release.set()
                worker.executor.shutdown(wait=True)
                result = worker.snapshot('HK', '2687', first['movement_signature'])
                self.assertEqual(result['status'], 'ready')
                self.assertEqual(result['analysis']['method'], 'automatic')
                self.assertTrue(result['analysis']['complete'])
                model.assert_not_called()
            finally:
                release.set()
                worker.shutdown()

    def test_force_retries_a_finished_snapshot_but_default_reuses_it(self):
        config = SimpleNamespace(analysis=AnalysisConfig('rules', 'gpt-5-mini', None),
            storage=SimpleNamespace(database=Path('not-used.db')))
        with patch('quant_news_monitor.movement_investigation.load_config', return_value=config), \
             patch('quant_news_monitor.movement_investigation.current_movement', return_value=deepcopy(MOVE)):
            worker = MovementInvestigation(SimpleNamespace(config_path='unused.json'))
            try:
                with patch.object(worker.executor, 'submit') as submit:
                    first = worker.ensure('HK', '2687')
                    key = first['movement_signature']
                    with worker.lock:
                        worker.cache[key]['status'] = 'ready'
                        worker.pending.discard(key)
                    self.assertEqual(worker.ensure('HK', '2687')['status'], 'ready')
                    submit.assert_called_once()
                    self.assertEqual(worker.ensure('HK', '2687', force=True)['status'], 'running')
                    self.assertEqual(submit.call_count, 2)
            finally:
                worker.shutdown()

    def test_price_report_does_not_stop_search_of_other_enabled_sources(self):
        config = SimpleNamespace(sources=SimpleNamespace(bing_news_rss=True, google_news_rss=True, yahoo_finance_rss=True))
        headline = NewsItem('HK', '2687.HK', '《異動股》卓越睿新(02687)觸發市調機制，現升逾倍', '',
                            'etnet', 'https://example.test/price', NOW-timedelta(hours=1))
        with patch('quant_news_monitor.movement_investigation.BingNewsRssSource') as bing, \
             patch('quant_news_monitor.movement_investigation.GoogleNewsRssSource') as google, \
             patch('quant_news_monitor.movement_investigation.YahooFinanceRssSource') as yahoo:
            bing.return_value.collect.return_value = [headline]
            google.return_value.collect.return_value = []
            yahoo.return_value.collect.return_value = []
            audit = []
            result = collect_evidence(config, MOVE, NOW, audit=audit)
        self.assertEqual(len(result), 1)
        google.assert_called_once_with(timeout_seconds=6, cache_seconds=0)
        yahoo.assert_called_once_with(timeout_seconds=6, cache_seconds=0)
        self.assertEqual(len(audit), 3)

    def test_provider_exception_does_not_erase_results_or_leak_raw_error(self):
        config = SimpleNamespace(analysis=AnalysisConfig('rules', 'gpt-5-mini', None),
            storage=SimpleNamespace(database=Path('not-used.db')))
        with patch('quant_news_monitor.movement_investigation.load_config', return_value=config), \
             patch('quant_news_monitor.movement_investigation.current_movement', return_value=deepcopy(MOVE)), \
             patch('quant_news_monitor.movement_investigation.collect_evidence', side_effect=RuntimeError('private token')), \
             patch('quant_news_monitor.movement_investigation.collect_market_context', side_effect=ValueError('private token')):
            worker = MovementInvestigation(SimpleNamespace(config_path='unused.json'))
            first = worker.ensure('HK', '2687')
            worker.executor.shutdown(wait=True)
            result = worker.snapshot('HK', '2687', first['movement_signature'])
            self.assertEqual(result['status'], 'ready')
            self.assertTrue(result['analysis']['calculations'])
            self.assertNotIn('private token', json.dumps(result))
            worker.shutdown()


if __name__ == '__main__':
    unittest.main()
