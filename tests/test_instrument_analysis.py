from datetime import datetime, timedelta, timezone
from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from types import SimpleNamespace
import json
import unittest
from unittest.mock import Mock, patch

from quant_news_monitor.config import AnalysisConfig
from quant_news_monitor.instrument_analysis import InstrumentAnalysis, _model_analysis, _public_evidence, _technical_evidence
from quant_news_monitor.instrument_fundamentals import company_evidence, fund_evidence
from quant_news_monitor.research_ledger import ResearchLedger


SECOND = 'b' * 32
TARGET = 'CN:601169.SS'
NOW = datetime(2026, 11, 9, 8, tzinfo=timezone.utc)
ANALYSIS = {'summary': '公开行情摘要 [Q1]', 'drivers': '待核实消息', 'risks': '未取得财报',
            'watch': '关注下一次公开披露', 'model': 'gpt-5-mini', 'generated_at': NOW.isoformat(),
            'evidence': [], 'rating': '观察', 'rating_reason': '行情是单点报价',
            'rating_condition': '待下一份财报确认'}
MODEL_FIELDS = ('summary', 'risks', 'rating', 'rating_reason', 'rating_condition')


class InstrumentAnalysisTests(unittest.TestCase):
    def setUp(self):
        self.root = TemporaryDirectory()
        self.addCleanup(self.root.cleanup)
        self.raw = {'portfolio': {'positions': [{'market': 'CN', 'symbol': '601169.SS',
                                                 'name': '私有备注', 'quantity': 991, 'average_cost': 123456,
                                                 'plan': {'entry_analysis': '私有研究理由'}}]},
                    'portfolios': [{'id': SECOND, 'positions': [{'market': 'US', 'symbol': 'MSFT'}]}]}
        self.app = SimpleNamespace(config_store=SimpleNamespace(read=lambda: self.raw),
                                   config_path=Path(self.root.name) / 'config.json',
                                   research_ledger=ResearchLedger(Path(self.root.name) / 'research.db'),
                                   portfolio_chart=lambda *args: {},
                                   portfolio_monitor=SimpleNamespace(snapshot=lambda: {'quotes': [{
                                       'market': 'CN', 'symbol': '601169.SS', 'price': 6.32, 'currency': 'CNY',
                                       'quote_time': (NOW - timedelta(minutes=2)).isoformat(), 'status': 'delayed',
                                       'previous_close': 6.20, 'change_pct': 1.94, 'source': '公开报价源',
                                       'source_url': 'https://example.org/quote/601169', 'quantity': 991}]}))
        self.config = SimpleNamespace(analysis=AnalysisConfig(mode='openai', model='gpt-5-mini', api_key='test-token'),
                                      sources=SimpleNamespace(google_news_rss=False, bing_news_rss=False, yahoo_finance_rss=False))
        self.worker = InstrumentAnalysis(self.app)
        self.addCleanup(self.worker.shutdown)

    def test_dsa_uses_verified_completed_closes_and_consistent_adjustment(self):
        days = [NOW.date() - timedelta(days=offset) for offset in range(32, -1, -1)
                if (NOW.date() - timedelta(days=offset)).weekday() < 5][-21:]
        bars = [{'date': day.isoformat(), 'close': 100 + i, 'adjusted_close': 50 + i}
                for i, day in enumerate(days)]
        chart = {'source': '公开行情', 'source_quote_at': NOW.isoformat(), 'candles': bars}
        self.app.portfolio_chart = lambda *args: chart
        technical = _technical_evidence(self.app, 'CN', '601169.SS', NOW)
        self.assertEqual(technical['id'], 'T1')
        self.assertEqual(technical['as_of'], '2026-11-09')
        self.assertIn('MA5 68.0000 / MA10 65.5000 / MA20 60.5000', technical['label'])
        self.assertIn('多头结构成立', technical['label'])
        chart['candles'][-1]['partial'] = True
        self.assertIsNone(_technical_evidence(self.app, 'CN', '601169.SS', NOW))

    def test_export_titles_and_filenames_follow_security_market_names(self):
        rows = [
            ('CN', '601169.SS', 'Bank of Beijing', '北京银行', 'stock', '个股分析'),
            ('HK', '0700.HK', 'Tencent Holdings', '腾讯控股', 'stock', '个股分析'),
            ('US', 'AAPL', '苹果', 'Apple Inc.', 'stock', '个股分析'),
            ('CN', '512480.SS', 'Semiconductor ETF', '半导体ETF国联安', 'etf', 'ETF分析'),
        ]
        with patch.object(self.worker, '_saved', return_value={'status': 'ready', 'analysis': ANALYSIS}):
            for market, symbol, old_name, expected, asset, kind in rows:
                with self.subTest(target=f'{market}:{symbol}'), \
                     patch('quant_news_monitor.security_master.cached_identity', return_value={'name': expected}):
                    position = {'market': market, 'symbol': symbol, 'name': old_name, 'asset_type': asset}
                    self.assertEqual(self.worker._export_entry(f'{market}:{symbol}', position)[0], expected)
                    self.assertEqual(self.worker._instrument_filename({}, position), f'{kind}-{expected.rstrip(" .")}-{symbol}.pdf')
                    self.assertEqual(position['name'], old_name)

    def test_fresh_export_reads_new_daily_closes_instead_of_chart_cache(self):
        days = [NOW.date() - timedelta(days=offset) for offset in range(32, -1, -1)
                if (NOW.date() - timedelta(days=offset)).weekday() < 5][-21:]
        cached = {'source': '缓存日线', 'source_quote_at': NOW.isoformat(),
                  'candles': [{'date': day.isoformat(), 'close': 10 + i} for i, day in enumerate(days)]}
        latest = {'source': '本轮日线', 'source_quote_at': NOW.isoformat(),
                  'source_url': 'https://example.org/daily/601169',
                  'candles': [{'date': day.isoformat(), 'close': 50 + i} for i, day in enumerate(days)]}
        self.app.portfolio_chart = lambda *args: cached
        with patch('quant_news_monitor.instrument_analysis.cached_identity', return_value={}), \
             patch('quant_news_monitor.instrument_analysis.utc_now', return_value=NOW), \
             patch('quant_news_monitor.portfolio_monitor._fetch_position_quote', return_value={}), \
             patch('quant_news_monitor.instrument_fundamentals.company_evidence', return_value=None), \
             patch('quant_news_monitor.instrument_fundamentals.company_profile_evidence', return_value=None), \
             patch('quant_news_monitor.portfolio_chart.fetch_portfolio_chart', return_value=latest):
            _, normal = _public_evidence(self.app, self.config, 'CN', '601169.SS', NOW)
            _, fresh = _public_evidence(self.app, self.config, 'CN', '601169.SS', NOW, fresh=True)
        normal_technical = next(row for row in normal if row['kind'] == 'technical')
        fresh_technical = next(row for row in fresh if row['kind'] == 'technical')
        self.assertEqual(normal_technical['source'], '缓存日线')
        self.assertIn('MA5 28.0000 / MA10 25.5000 / MA20 20.5000', normal_technical['label'])
        self.assertEqual(fresh_technical['source'], '本轮日线')
        self.assertEqual(fresh_technical['as_of'], '2026-11-09')
        self.assertEqual(fresh_technical['url'], 'https://example.org/daily/601169')
        self.assertIn('MA5 68.0000 / MA10 65.5000 / MA20 60.5000', fresh_technical['label'])

    def test_financial_report_uses_latest_disclosed_period_for_matching_security(self):
        valid = {'SECUCODE': '601169.SH', 'REPORTDATE': '2026-09-30 00:00:00',
                 'NOTICE_DATE': '2026-10-31 00:00:00', 'TOTAL_OPERATE_INCOME': 54_815_000_000,
                 'PARENT_NETPROFIT': 22_349_000_000, 'SJLTZ': 6.1}
        rows = [{**valid, 'REPORTDATE': '2026-10-31', 'NOTICE_DATE': '2026-11-10'},
                {**valid, 'SECUCODE': '601169.SZ'}, valid]
        with patch('quant_news_monitor.instrument_fundamentals._rows', return_value=rows):
            result = company_evidence('CN', '601169.SS', '2026-11-09')
        self.assertEqual(result['as_of'], '2026-09-30')
        self.assertIn('披露 2026-10-31', result['label'])
        self.assertIn('548.15 亿 CNY', result['label'])
        self.assertIn('+6.10%', result['label'])

    def test_fund_profile_and_holdings_keep_their_disclosure_date(self):
        profile = ('<th>基金代码</th><td>515000（主代码）<th>跟踪标的</th><td>科技龙头指数</td>'
                   '<th>管理费率</th><td>0.50%（每年）</td>'
                   '净资产规模：<span>39.52亿元（截止至：2026-09-30）</span>')
        holdings = ('截止至：<font>2026-09-30</font><table><tbody><tr><td>1</td><td>300308</td>'
                    '<td>中际旭创</td><td></td><td></td><td></td><td>7.55%</td></tr></tbody></table>')
        with patch('quant_news_monitor.instrument_fundamentals._read', side_effect=[profile, holdings]):
            rows = fund_evidence('515000.SS', '2026-11-09')
        self.assertEqual([row['as_of'] for row in rows], ['2026-09-30', '2026-09-30'])
        self.assertIn('跟踪标的 科技龙头指数', rows[0]['label'])
        self.assertIn('39.52亿元', rows[0]['label'])
        self.assertIn('中际旭创 7.55%', rows[1]['label'])
        self.assertEqual(rows[0]['investment_focus'], '科技龙头指数')
        self.assertEqual(rows[1]['holdings'], [{'symbol': '300308', 'name': '中际旭创', 'weight': 7.55}])

    @unittest.skipUnless(find_spec("pypdf"), "PDF extraction check requires pypdf")
    def test_fresh_portfolio_pdf_reruns_each_click_and_excludes_old_results_on_failure(self):
        from io import BytesIO
        from pypdf import PdfReader

        self.raw['portfolio']['name'] = '成都持仓'
        self.app.research_ledger.observe(f'instrument_analysis:{TARGET}', TARGET, {
            'status': 'ready', 'attempted_at': NOW.isoformat(),
            'analysis': {**ANALYSIS, 'summary': '上一次的已保存正文'},
        })
        public = {'name': '北京银行', 'asset_type': 'stock'}
        facts = [{'id': 'F1', 'kind': 'fundamental', 'label': '本轮披露的归母净利',
                  'source': '公司财报', 'as_of': '2026-09-30'}]
        with patch('quant_news_monitor.instrument_analysis.load_config', return_value=self.config), \
             patch('quant_news_monitor.instrument_analysis._public_evidence', return_value=(public, facts)), \
             patch('quant_news_monitor.instrument_analysis._model_analysis',
                   side_effect=[{**ANALYSIS, 'summary': '本轮新分析正文'}, ValueError('bad output')]) as model:
            first, first_pdf = self.worker.export_fresh_portfolio_pdf('default')
            second, second_pdf = self.worker.export_fresh_portfolio_pdf('default')
        self.assertEqual(model.call_count, 2)
        self.assertNotEqual(first, second)
        first_text = ''.join(page.extract_text() for page in PdfReader(BytesIO(first_pdf)).pages)
        second_text = ''.join(page.extract_text() for page in PdfReader(BytesIO(second_pdf)).pages)
        self.assertIn('本轮新分析正文', first_text)
        self.assertIn('分析失败', second_text)
        self.assertIn('已收录 0 / 1', second_text)
        self.assertIn('本轮 AI 判断暂未生成', second_text)
        self.assertIn('本轮披露的归母净利', second_text)
        self.assertNotIn('本轮新分析正文', second_text)
        self.assertNotIn('上一次的已保存正文', first_text + second_text)

    @unittest.skipUnless(find_spec("pypdf"), "PDF extraction check requires pypdf")
    def test_portfolio_pdf_contains_all_selected_holdings_and_marks_missing_analysis(self):
        from io import BytesIO
        from pypdf import PdfReader

        self.raw['portfolio']['name'] = '成都持仓'
        self.raw['portfolio']['positions'].append({'market': 'CN', 'symbol': '000543.SZ', 'name': '皖能电力'})
        self.app.research_ledger.observe(f'instrument_analysis:{TARGET}', TARGET, {
            'status': 'ready', 'analysis': ANALYSIS,
        })
        filename, content = self.worker.export_portfolio_pdf('default')
        self.assertIn('成都持仓', filename)
        pages = [page.extract_text() for page in PdfReader(BytesIO(content)).pages]
        for word in ('成都持仓', '已收录 1 / 2', '皖能电力', '尚无分析'):
            self.assertIn(word, pages[0])
        self.assertIn('综合判断', pages[1])
        self.assertNotIn('MSFT', ''.join(pages))

    @unittest.skipUnless(find_spec("pypdf"), "PDF extraction check requires pypdf")
    def test_pdf_exports_saved_analysis_for_the_selected_holding_only(self):
        from io import BytesIO
        from pypdf import PdfReader

        with self.assertRaisesRegex(ValueError, '尚未生成'):
            self.worker.export_pdf('default', TARGET)
        self.app.research_ledger.observe(f'instrument_analysis:{TARGET}', TARGET, {
            'status': 'insufficient', 'rating': '观察',
            'analysis': {**ANALYSIS, 'rating': '买入', 'evidence': [
                {'id': 'Q1', 'label': '公开报价', 'source': '公开行情',
                 'as_of': NOW.isoformat(), 'url': 'https://example.org/quote'},
            ]},
        })
        with self.assertRaisesRegex(ValueError, '不在当前组合'):
            self.worker.export_pdf(SECOND, TARGET)
        # Use a new monitor so the check also covers reports saved in an earlier session.
        worker = InstrumentAnalysis(self.app)
        self.addCleanup(worker.shutdown)
        with self.assertRaisesRegex(ValueError, '分析已更新'):
            worker.export_pdf('default', TARGET, 'older-revision')
        filename, content = worker.export_pdf('default', TARGET)
        self.assertTrue(filename.endswith('.pdf'))
        pages = PdfReader(BytesIO(content)).pages
        text = ''.join(page.extract_text() for page in pages)
        for word in ('买入', '上次已生成', '综合判断', '风险与反证', '[Q1]', '公开行情'):
            self.assertIn(word, text)
        links = [annotation.get_object()['/A']['/URI'] for page in pages for annotation in page.get('/Annots', [])]
        self.assertIn('https://example.org/quote', links)
        self.assertNotIn('123456', text)

    def test_model_payload_excludes_portfolio_notes_and_preserves_evidence_as_of(self):
        with patch('quant_news_monitor.instrument_analysis.cached_identity', return_value={
            'name': '北京银行', 'industry': '银行', 'source': '公开证券目录', 'as_of': '2026-11-01',
            'source_url': 'https://example.org/catalog', 'entry_analysis': 'private-content',
        }):
            public, evidence = _public_evidence(self.app, self.config, 'CN', '601169.SS', NOW)
        fake_client = Mock()
        fake_client.responses.create.return_value.output_text = json.dumps({
            **{key: ANALYSIS[key] for key in MODEL_FIELDS}, 'summary': '公开行情摘要【Q1】',
            'risks': '仅重复报价 (Q1)', 'refs': ['Q1']
        })
        with patch.dict('sys.modules', {'openai': SimpleNamespace(OpenAI=lambda **_: fake_client)}):
            result = _model_analysis(self.config.analysis, public, evidence)
        request = fake_client.responses.create.call_args.kwargs
        self.assertFalse(request['store'])
        prompt = request['input'][1]['content']
        for secret in ('私有备注', '私有研究理由', 'private-content', '991', '123456', 'test-token', 'example.org'):
            self.assertNotIn(secret, prompt)
        self.assertIn('延迟行情', prompt)
        self.assertEqual(result['risks'], '')
        self.assertEqual(result['summary'], '公开行情摘要[Q1]')
        self.assertNotIn('drivers', result)
        self.assertNotIn('watch', result)
        self.assertEqual([row['id'] for row in result['evidence']], ['Q1'])
        self.assertEqual(result['evidence'][0]['as_of'], (NOW - timedelta(minutes=2)).isoformat())
        self.assertEqual(result['evidence'][0]['url'], 'https://example.org/quote/601169')
        fake_client.responses.create.return_value.output_text = json.dumps({
            **{key: ANALYSIS[key] for key in MODEL_FIELDS}, 'refs': ['Q9']
        })
        with patch.dict('sys.modules', {'openai': SimpleNamespace(OpenAI=lambda **_: fake_client)}), self.assertRaises(ValueError):
            _model_analysis(self.config.analysis, public, evidence)

    def test_directional_rating_needs_a_usable_quote_and_substantive_citation(self):
        quote = {'id': 'Q1', 'kind': 'quote', 'status': 'delayed', 'label': '公开报价',
                 'source': '公开报价源', 'as_of': NOW.isoformat(), 'url': ''}
        news = {'id': 'N1', 'kind': 'news', 'label': '正式公布经营数据',
                'source': '公开披露', 'as_of': NOW.isoformat(), 'url': ''}
        fake_client = Mock()
        for rating, evidence, citation, expected in (
                ('买入', [quote], 'Q1', '观察'),
                ('卖出', [{**quote, 'status': 'stale'}, news], 'N1', '观察'),
                ('买入', [quote, news], 'Q1', '观察'),
                ('买入', [quote, news], 'N1', '买入'),
                ('卖出', [quote, news], 'N1', '卖出')):
            with self.subTest(rating=rating, evidence=evidence, citation=citation):
                payload = {key: ANALYSIS[key] for key in MODEL_FIELDS}
                payload.update(rating=rating, rating_reason=f'依据 [{citation}]', refs=[citation])
                fake_client.responses.create.return_value.output_text = json.dumps(payload)
                with patch.dict('sys.modules', {'openai': SimpleNamespace(OpenAI=lambda **_: fake_client)}):
                    result = _model_analysis(self.config.analysis, {}, evidence)
                self.assertEqual(result['rating'], expected)
                if expected == '观察':
                    self.assertIn('缺少', result['rating_reason'])

    def test_restored_snapshot_quote_is_historical_even_if_its_row_is_delayed(self):
        snapshot = self.app.portfolio_monitor.snapshot()
        snapshot['restored_from_cache'] = True
        self.app.portfolio_monitor.snapshot = lambda: snapshot
        with patch('quant_news_monitor.instrument_analysis.cached_identity', return_value=None):
            _, evidence = _public_evidence(self.app, self.config, 'CN', '601169.SS', NOW)
        quote = next(row for row in evidence if row['kind'] == 'quote')
        self.assertEqual(quote['status'], 'stale')
        self.assertIn('历史参考行情', quote['label'])

    def test_only_explicit_request_schedules_deduplicated_jobs_and_cache_survives_restart(self):
        started, release = Event(), Event()

        def complete(*args):
            started.set()
            self.assertTrue(release.wait(5))
            return ANALYSIS

        with patch('quant_news_monitor.instrument_analysis.load_config', return_value=self.config), \
             patch('quant_news_monitor.instrument_analysis._public_evidence', return_value=({}, [{'kind': 'quote'}])), \
             patch('quant_news_monitor.instrument_analysis._model_analysis', side_effect=complete) as generate:
            self.assertEqual(self.worker.snapshot('default')['items'][TARGET]['status'], 'waiting')
            generate.assert_not_called()
            try:
                self.assertEqual(self.worker.request('default', {'action': 'ensure'})['items'][TARGET]['status'], 'pending')
                self.assertTrue(started.wait(5))
                self.worker.request('default', {'action': 'ensure'})
                self.assertEqual(list(self.worker.snapshot(SECOND)['items']), ['US:MSFT'])
                with self.assertRaisesRegex(ValueError, '不在当前组合'):
                    self.worker.request(SECOND, {'action': 'refresh', 'market': 'CN', 'symbol': '601169'})
            finally:
                release.set()
                self.worker.executor.shutdown(wait=True)
            generate.assert_called_once()
            reopened = InstrumentAnalysis(self.app)
            self.addCleanup(reopened.shutdown)
            ready = reopened.request('default', {'action': 'ensure'})['items'][TARGET]
            self.assertEqual(ready['status'], 'ready')
            self.assertEqual(ready['analysis']['summary'], ANALYSIS['summary'])
            self.assertEqual(ready['rating'], '观察')
            generate.assert_called_once()

    def test_recent_unrated_analysis_is_upgraded_once_and_preserved_if_upgrade_fails(self):
        previous = {key: value for key, value in ANALYSIS.items() if not key.startswith('rating')}
        self.app.research_ledger.observe(f'instrument_analysis:{TARGET}', TARGET, {
            'status': 'ready', 'analysis': previous, 'attempted_at': NOW.isoformat()})
        with patch('quant_news_monitor.instrument_analysis.utc_now', return_value=NOW), \
             patch('quant_news_monitor.instrument_analysis.load_config', return_value=self.config), \
             patch('quant_news_monitor.instrument_analysis._public_evidence', return_value=({}, [{'kind': 'quote'}])), \
             patch('quant_news_monitor.instrument_analysis._model_analysis', side_effect=ValueError('bad output')) as generate:
            self.worker.request('default', {'action': 'ensure'})
            self.worker.executor.shutdown(wait=True)
            # The same old prose remains, but the failed attempt now honors retry cooldown.
            reopened = InstrumentAnalysis(self.app)
            self.addCleanup(reopened.shutdown)
            result = reopened.request('default', {'action': 'ensure'})['items'][TARGET]
            self.assertEqual(result['status'], 'error')
            self.assertEqual(result['analysis'], previous)
            self.assertNotIn('rating', result)
            generate.assert_called_once()

    def test_provider_denial_pauses_queue_and_stays_out_of_shared_history(self):
        exc = RuntimeError('denied')
        exc.status_code = 403
        with patch('quant_news_monitor.instrument_analysis._public_evidence',
                   return_value=({}, [{'kind':'quote'}])) as collect, patch(
                'quant_news_monitor.instrument_analysis._model_analysis', side_effect=exc) as generate:
            for _ in range(2):
                result = self.worker._run(TARGET, ('CN','601169.SS'), self.config)
                self.assertTrue(result['credential_error'])
                self.assertIn('403', result['error'])
            generate.assert_called_once()
            collect.assert_called_once()
            self.assertFalse(self.app.research_ledger.inputs(f'instrument_analysis:{TARGET}')['items'])

    def test_insufficient_evidence_never_calls_model(self):
        with patch('quant_news_monitor.instrument_analysis.load_config', return_value=self.config), \
             patch('quant_news_monitor.instrument_analysis._public_evidence', return_value=({}, [{'kind': 'profile'}])), \
             patch('quant_news_monitor.instrument_analysis._model_analysis') as generate:
            self.worker.request('default', {'action': 'ensure'})
            self.worker.executor.shutdown(wait=True)
            generate.assert_not_called()
            result = self.worker.snapshot('default')['items'][TARGET]
            self.assertEqual(result['status'], 'insufficient')
            self.assertEqual(result['rating'], '观察')
            self.assertTrue(result['rating_reason'] and result['rating_condition'])
