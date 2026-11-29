from copy import deepcopy
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from threading import Event
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from quant_news_monitor.config import AnalysisConfig
from quant_news_monitor.models import NewsItem
from quant_news_monitor.movement_investigation import (
    MovementInvestigation, collect_evidence, current_movement, model_investigation,
    movement_signature, validate_analysis, _news_page, _has_event_detail,
)


NOW = datetime(2026, 11, 13, 3, tzinfo=timezone.utc)
MOVEMENT = {'market': 'US', 'symbol': 'XLAB', 'name': 'Exascale Labs Holdings Inc.',
            'scan_id': 'scan-1', 'detected_at': NOW.isoformat(), 'price': 2.13,
            'currency': 'USD', 'change_pct': 104.47, 'volume': 8_000_000,
            'relative_volume': 26.9, 'movement_type': 'price_volume'}
RESULT = {'conclusion': '当前只能提出待核实假设，量价不能证明消息驱动。[M1]',
          'hypotheses': [{'cause': '假设：事件改变盈利预期。',
                         'mechanism': '若存在实质新披露，盈利预期修订可能推动价格变化。',
                         'evidence': ['价格大涨且相对量较高，仅支持交易活跃。[M1]'],
                         'against': '没有取得可确认此假设的公告全文。',
                         'verify': '核对公司公告的发布时间及盈利指引是否修订。',
                         'invalidate': '若正式披露否认相关事项，则否定该事件解释。'}]}
SOURCES = [{'id': 'N1', 'title': 'Exascale Labs reports revenue growth',
            'excerpt': 'Exascale Labs reported quarterly revenue of 20 million dollars, compared with 10 million dollars a year earlier.',
            'published_at': NOW.isoformat(), 'source': 'Example public news', 'url': 'https://example.test/report',
            'scope': 'title_summary', 'timing': 'before_detection'}]


class MovementInvestigationTests(unittest.TestCase):
    def setUp(self):
        self.config = SimpleNamespace(analysis=AnalysisConfig('openai', 'gpt-5-mini', 'fake-unit-key'),
            storage=SimpleNamespace(database=Path('not-used.db')),
            sources=SimpleNamespace(bing_news_rss=True, google_news_rss=False, yahoo_finance_rss=False))
        self.config_patch = patch('quant_news_monitor.movement_investigation.load_config', return_value=self.config)
        self.config_patch.start()
        self.addCleanup(self.config_patch.stop)
        self.movement = deepcopy(MOVEMENT)
        self.current = patch('quant_news_monitor.movement_investigation.current_movement',
                             side_effect=lambda *args: deepcopy(self.movement))
        self.current_mock = self.current.start()
        self.addCleanup(self.current.stop)
        self.worker = MovementInvestigation(SimpleNamespace(config_path='unused.json'))
        self.addCleanup(self.worker.shutdown)

    def test_no_key_is_actionable_and_does_not_fetch(self):
        self.config.analysis = AnalysisConfig('rules', 'gpt-5-mini', None)
        with patch('quant_news_monitor.movement_investigation.collect_evidence') as collect:
            result = self.worker.request('US', 'XLAB')
        self.assertEqual(result['status'], 'error')
        self.assertIn('设置 → API Key', result['error'])
        collect.assert_not_called()

    def test_request_is_async_deduplicated_and_does_not_reuse_changed_move(self):
        entered, release = Event(), Event()
        def generate(*args):
            entered.set()
            release.wait(3)
            return deepcopy(RESULT)
        with patch('quant_news_monitor.movement_investigation.collect_evidence', return_value=SOURCES), \
             patch('quant_news_monitor.movement_investigation.model_investigation', side_effect=generate) as model:
            first = self.worker.request('US', 'XLAB')
            self.assertEqual(first['status'], 'running')
            self.assertTrue(entered.wait(1))
            self.assertEqual(self.worker.request('US', 'XLAB', force=True)['movement_signature'], first['movement_signature'])
            self.assertEqual(model.call_count, 1)
            self.movement.update(price=2.25, change_pct=115.99, scan_id='scan-2')
            changed = self.worker.snapshot('US', 'XLAB')
            self.assertEqual(changed['status'], 'idle')
            self.assertIsNone(changed['analysis'])
            self.assertNotEqual(changed['movement_signature'], first['movement_signature'])
            release.set()
            self.worker.executor.shutdown(wait=True)
        self.assertEqual(self.worker.snapshot('US', 'XLAB')['status'], 'idle')
        self.assertEqual(self.worker.snapshot('US', 'XLAB', first['movement_signature'])['status'], 'ready')
        foreign = self.worker.snapshot('US', 'AAPL', first['movement_signature'])
        self.assertEqual(foreign['status'], 'error')
        self.assertIsNone(foreign['analysis'])
        self.movement = deepcopy(MOVEMENT)
        ready = self.worker.snapshot('US', 'XLAB')
        self.assertEqual(ready['status'], 'ready')
        self.assertEqual(ready['analysis']['sources'][0]['id'], 'M1')
        self.assertIn('26.90', ready['analysis']['facts'][1])
        ready['analysis']['facts'].clear()
        self.assertTrue(self.worker.snapshot('US', 'XLAB')['analysis']['facts'])

    def test_queue_is_bounded_and_provider_errors_are_sanitized(self):
        with self.worker.lock:
            self.worker.pending.update(str(index) for index in range(8))
        result = self.worker.request('US', 'XLAB')
        self.assertEqual(result['status'], 'error')
        self.assertIn('其他标的', result['error'])
        with self.worker.lock:
            self.worker.pending.clear()
        with patch('quant_news_monitor.movement_investigation.collect_evidence', side_effect=RuntimeError('fake-private-key')):
            self.worker.request('US', 'XLAB')
            self.worker.executor.shutdown(wait=True)
        result = self.worker.snapshot('US', 'XLAB')
        self.assertEqual(result['status'], 'error')
        self.assertNotIn('fake-private-key', json.dumps(result))

    def test_force_refresh_replaces_ready_result_but_plain_request_reuses(self):
        signature, _, result = self.worker._identity('US', 'XLAB')
        self.worker.cache[signature] = {**result, 'status': 'ready', 'analysis': {'conclusion': 'old'}}
        with patch('quant_news_monitor.movement_investigation.collect_evidence', return_value=SOURCES), \
             patch('quant_news_monitor.movement_investigation.model_investigation', return_value=deepcopy(RESULT)) as model:
            self.assertEqual(self.worker.request('US', 'XLAB')['analysis']['conclusion'], 'old')
            model.assert_not_called()
            self.assertEqual(self.worker.request('US', 'XLAB', force=True)['status'], 'running')
            self.worker.executor.shutdown(wait=True)
        self.assertEqual(self.worker.snapshot('US', 'XLAB')['analysis']['conclusion'], RESULT['conclusion'])

    def test_signature_covers_volume_even_when_price_is_unchanged(self):
        self.assertNotEqual(movement_signature(MOVEMENT), movement_signature({**MOVEMENT, 'relative_volume': 30}))

    def test_schema_rejects_unknown_refs_unattributed_claims_and_links(self):
        for value in ('来源报道。[N99]', '来源报道。[M1,N99]', '参见 https://unknown.test', '无来源的判断。'):
            with self.subTest(value=value):
                result = deepcopy(RESULT)
                result['hypotheses'][0]['evidence'] = [value]
                with self.assertRaises(ValueError):
                    validate_analysis(result, [])
        self.assertEqual(validate_analysis(RESULT, []), RESULT)
        result = deepcopy(RESULT)
        result['hypotheses'][0]['evidence'] = ['Q3收入与H1收入的来源口径待对比。[N1]']
        self.assertEqual(validate_analysis(result, [{'id': 'N1'}]), result)

    def test_model_payload_uses_public_snapshot_only(self):
        client = Mock()
        client.responses.create.return_value = SimpleNamespace(output_text=json.dumps(RESULT, ensure_ascii=False))
        row = {**MOVEMENT, 'quantity': 333, 'average_cost': 88, 'private_notes': 'never-send'}
        with patch('openai.OpenAI', return_value=client):
            result = model_investigation(self.config.analysis, row, [])
        self.assertEqual(result, RESULT)
        call = client.responses.create.call_args.kwargs
        self.assertFalse(call['store'])
        body = call['input'][1]['content']
        for private in ('quantity', 'average_cost', 'private_notes', 'never-send'):
            self.assertNotIn(private, body)
        self.assertIn('104.47', body)

    def test_fresh_sources_filter_dates_and_mark_post_detection_titles(self):
        before = NOW - timedelta(hours=1)
        after = NOW + timedelta(minutes=5)
        items = [NewsItem('US', 'XLAB', 'Exascale Labs raises guidance', 'The company expects higher revenue from its announced customer orders during the next quarter.', 'Publisher',
                          'https://example.test/one', before),
                 NewsItem('US', 'XLAB', 'Exascale Labs comments after spike', '', 'Publisher',
                          'https://example.test/two', after),
                 NewsItem('US', 'XLAB', 'Future', '', 'Publisher', 'https://example.test/future', NOW + timedelta(days=1)),
                 NewsItem('US', 'XLAB', 'Old', '', 'Publisher', 'https://example.test/old', NOW - timedelta(days=4)),
                 NewsItem('US', 'XLAB', 'Unrelated Corporation raises guidance', '', 'Publisher', 'https://example.test/unrelated', before)]
        provider = Mock()
        provider.collect.return_value = items
        with patch('quant_news_monitor.movement_investigation.BingNewsRssSource', return_value=provider) as factory:
            evidence = collect_evidence(self.config, MOVEMENT, NOW + timedelta(minutes=10))
        factory.assert_called_once_with(timeout_seconds=6, cache_seconds=0)
        self.assertEqual(len(evidence), 2)
        self.assertEqual(evidence[0]['timing'], 'after_detection')
        self.assertEqual(evidence[1]['timing'], 'before_detection')
        self.assertEqual(evidence[1]['scope'], 'title_summary')

    def test_static_quote_and_company_profile_pages_are_not_news(self):
        self.assertFalse(_news_page('https://news.google.com/rss/articles/opaque',
            'Exascale Labs Holdings Inc. (XLAB) Stock Price, News, Quote & History - Yahoo! Finance Canada'))
        self.assertFalse(_news_page('https://money.usnews.com/investing/stocks/xlab-exascale-labs-holdings-inc-ordinary-shares-class-a',
            'Exascale Labs Holdings Inc. - Ordinary Shares - Class A'))
        self.assertFalse(_news_page('https://finance.yahoo.com/quote/XLAB', 'Exascale Labs'))
        self.assertTrue(_news_page('https://example.test/news/form-4-2026', 'Form 4 Exascale Labs Holdings Inc For: 11 November'))

    def test_repeated_rss_title_is_thin_and_static_stored_source_is_excluded(self):
        title = 'Form 4 Exascale Labs Holdings Inc For: 11 November'
        provider = Mock()
        provider.collect.return_value = [NewsItem('US', 'XLAB', title,
            f'<a href="https://example.test/form4">{title}</a> <font>Publisher</font>', 'Publisher',
            'https://example.test/form4', NOW-timedelta(hours=1))]
        movement = {**MOVEMENT, 'evidence_published_at': NOW.isoformat(),
                    'evidence_title': 'Exascale Labs Holdings Inc. - Ordinary Shares - Class A',
                    'evidence_url': 'https://money.usnews.com/investing/stocks/xlab', 'evidence_source': 'US News'}
        with patch('quant_news_monitor.movement_investigation.BingNewsRssSource', return_value=provider):
            rows = collect_evidence(self.config, movement, NOW)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['scope'], 'title_only')
        self.assertFalse(_has_event_detail(rows[0]))

    def test_form4_title_produces_specific_checks_without_model_story(self):
        thin = [{**SOURCES[0], 'title': 'Form 4 Exascale Labs Holdings Inc For: 11 November',
                 'excerpt': '', 'scope': 'title_only'}]
        with patch('quant_news_monitor.movement_investigation.collect_evidence', return_value=thin), \
             patch('quant_news_monitor.movement_investigation.model_investigation') as model:
            self.worker.request('US', 'XLAB')
            self.worker.executor.shutdown(wait=True)
        result = self.worker.snapshot('US', 'XLAB')['analysis']
        self.assertEqual(result['method'], 'evidence_check')
        self.assertIn('原因仍未核实', result['conclusion'])
        self.assertIn('交易性质', result['hypotheses'][0]['verify'])
        self.assertIn('价格基准', result['hypotheses'][1]['cause'])
        self.assertNotIn('散户', json.dumps(result, ensure_ascii=False))
        model.assert_not_called()

    def test_internal_metadata_labels_are_not_exposed_as_model_prose(self):
        result = deepcopy(RESULT)
        result['hypotheses'][0]['evidence'] = ['标题 timing=before_detection，scope=title_only。[M1]']
        text = validate_analysis(result, [])['hypotheses'][0]['evidence'][0]
        self.assertEqual(text, '标题 发布早于采样，仅标题。[M1]')


class MovementResolutionTests(unittest.TestCase):
    def test_market_matching_and_latest_extended_event(self):
        app = SimpleNamespace(config_store=SimpleNamespace(read=lambda: {
            'portfolio': {'positions': [{'market': 'US', 'symbol': 'XLAB'}]}}),
            portfolio_monitor=SimpleNamespace(snapshot=lambda: {'quotes': [{'symbol': 'XLAB', 'status': 'live'}]}))
        extended = {**MOVEMENT, 'detected_at': (NOW + timedelta(minutes=1)).isoformat(), 'price': 2.3, 'movement_type': 'extended_price'}
        with patch('quant_news_monitor.movement_investigation.NewsStore') as store, \
             patch('quant_news_monitor.movement_investigation.build_extended_monitor', return_value={'events': [extended]}) as build:
            store.return_value.latest_market_movements.return_value = [MOVEMENT, {**MOVEMENT, 'symbol': 'OTHER'}]
            self.assertEqual(current_movement(app, 'unused', 'US', 'XLAB'), extended)
            self.assertEqual(build.call_args.args[0][0]['quote_status'], 'live')
            with self.assertRaises(ValueError):
                current_movement(app, 'unused', 'CN', '601169.SS')


class MovementEndpointTests(unittest.TestCase):
    def test_get_and_post_use_server_identity_and_async_status(self):
        from test_webapp import DashboardServerTests
        fixture = DashboardServerTests()
        fixture.setUp()
        try:
            response = {'status': 'running', 'market': 'US', 'symbol': 'XLAB', 'movement_signature': 'test',
                        'movement': {}, 'analysis': None, 'error': None}
            with patch.object(fixture.state.movement_investigation, 'request', return_value=response) as request, \
                 patch.object(fixture.state.movement_investigation, 'snapshot', return_value=response) as snapshot:
                status, data = fixture.request('/api/movements/investigation', {'market': 'US', 'symbol': 'XLAB', 'price': 999})
                self.assertEqual(status, 202)
                self.assertEqual(data, response)
                request.assert_called_once_with('US', 'XLAB', force=False)
                status, data = fixture.request('/api/movements/investigation?market=US&symbol=XLAB')
                self.assertEqual(status, 200)
                snapshot.assert_called_once_with('US', 'XLAB', '')
        finally:
            fixture.tearDown()


if __name__ == '__main__':
    unittest.main()
