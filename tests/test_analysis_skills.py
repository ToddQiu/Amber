import json
import threading
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch
from urllib.request import Request, urlopen
from urllib.error import HTTPError

from pypdf import PdfReader
from quant_news_monitor.analysis_skills import read_skills, save_skills, portfolio_skill_analysis, skill_hash
from quant_news_monitor.config_store import ConfigStore
from quant_news_monitor.instrument_analysis import _model_analysis, InstrumentAnalysis
from quant_news_monitor.briefing_pdf import render_portfolio_analysis_pdf


class SkillTests(TestCase):
    def test_local_http_save_read_and_invalid_save(self):
        from quant_news_monitor.webapp import DashboardServer
        with TemporaryDirectory() as folder:
            path = Path(folder) / 'config.json'
            path.write_text('{}')
            server = DashboardServer(('127.0.0.1', 0), SimpleNamespace(config_store=ConfigStore(path)))
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            url = f'http://127.0.0.1:{server.server_port}/api/analysis-skills'
            def request(value=None):
                data = None if value is None else json.dumps(value).encode()
                with urlopen(Request(url, data=data, headers={'Content-Type': 'application/json'}), timeout=3) as response:
                    return json.load(response)
            try:
                self.assertEqual(request(), {'instrument': '', 'portfolio': ''})
                saved = {'instrument': '# 个股', 'portfolio': '# 组合'}
                self.assertEqual(request(saved), saved)
                self.assertEqual(request(), saved)
                with self.assertRaises(HTTPError) as caught:
                    request({'instrument': None, 'portfolio': ''})
                self.assertEqual(caught.exception.code, 400)
                caught.exception.close()
                self.assertEqual(request(), saved)
            finally:
                server.shutdown()
                server.server_close()
                thread.join()

    def test_briefing_http_defaults_save_reset_and_isolation(self):
        from quant_news_monitor.webapp import DashboardServer
        from quant_news_monitor.briefing_skills import DEFAULTS
        with TemporaryDirectory() as folder:
            path = Path(folder) / 'config.json'
            path.write_text('{}')
            store = ConfigStore(path)
            analysis = save_skills(store, {'instrument': '# 个股', 'portfolio': '# 组合'})
            server = DashboardServer(('127.0.0.1', 0), SimpleNamespace(config_store=store))
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            base = f'http://127.0.0.1:{server.server_port}'
            def request(value=None):
                data = None if value is None else json.dumps(value).encode()
                with urlopen(Request(base + '/api/briefing-skills', data=data,
                                     headers={'Content-Type': 'application/json'}), timeout=3) as response:
                    return json.load(response)
            try:
                self.assertEqual(request(), DEFAULTS)
                for text in DEFAULTS.values():
                    self.assertLessEqual(len(text), 8000)
                    self.assertIn('三层验证', text)
                saved = {'morning': '# 早报宏观', 'close': '# 晚报量价'}
                self.assertEqual(request(saved), saved)
                self.assertEqual(request(), saved)
                for value in (None, 'x' * 8001, '\x00'):
                    with self.assertRaises(HTTPError) as caught:
                        request({'morning': value, 'close': ''})
                    self.assertEqual(caught.exception.code, 400)
                    caught.exception.close()
                self.assertEqual(request(), saved)
                self.assertEqual(request({'morning': '', 'close': ' '}), DEFAULTS)
                self.assertEqual(read_skills(store), analysis)
                for asset in ('analysis_skills.js', 'analysis_skills.css'):
                    with urlopen(base + '/' + asset, timeout=3) as response:
                        self.assertEqual(response.status, 200)
                        self.assertIn(b'pw-skills', response.read())
            finally:
                server.shutdown()
                server.server_close()
                thread.join()

    def test_persistence_validation_and_clear_preserve_other_config(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / 'config.json'
            path.write_text(json.dumps({'portfolio': {'name': '成都'}, 'analysis': {'model': 'test'}}))
            store = ConfigStore(path)
            self.assertEqual(read_skills(store), {'instrument': '', 'portfolio': ''})
            self.assertEqual(save_skills(store, {'instrument': '# 主营业务', 'portfolio': '# 行业重叠'})['portfolio'], '# 行业重叠')
            self.assertEqual(read_skills(ConfigStore(path))['instrument'], '# 主营业务')
            for value in (None, 123, 'x' * 8001, '\x00'):
                with self.assertRaises(ValueError):
                    save_skills(store, {'instrument': value, 'portfolio': ''})
            self.assertEqual(read_skills(store)['portfolio'], '# 行业重叠')
            save_skills(store, {'instrument': '', 'portfolio': ''})
            self.assertEqual(store.read()['portfolio']['name'], '成都')

    def test_stock_skill_is_in_request_and_custom_text_is_validated(self):
        client = Mock()
        base = {'summary': '现价参考[Q1]', 'risks': '', 'rating': '观察',
                'rating_reason': '等待基本面[Q1]', 'rating_condition': '等待财报', 'refs': ['Q1'],
                'custom_analysis': '按 Skill 检查现金流：资料缺失[Q1]'}
        client.responses.create.return_value.output_text = json.dumps(base)
        config = SimpleNamespace(api_key='test', model='test')
        evidence = [{'id': 'Q1', 'kind': 'quote', 'label': '价格10', 'source': 'test', 'url': '', 'as_of': '2026-11-14'}]
        with patch.dict('sys.modules', {'openai': SimpleNamespace(OpenAI=lambda **_: client)}):
            result = _model_analysis(config, {}, evidence, skill='# 检查现金流')
            self.assertEqual(client.responses.create.call_args.kwargs['input'][1]['role'], 'user')
            self.assertIn('# 检查现金流', client.responses.create.call_args.kwargs['input'][1]['content'])
            self.assertEqual(result['custom_analysis'], base['custom_analysis'])
            client.responses.create.return_value.output_text = json.dumps({**base, 'custom_analysis': '虚构引用[Q99]'})
            with self.assertRaises(ValueError):
                _model_analysis(config, {}, evidence, skill='# 检查现金流')
            client.responses.create.return_value.output_text = json.dumps({**base, 'custom_analysis': '虚构引用[Q1,Q99]'})
            with self.assertRaises(ValueError):
                _model_analysis(config, {}, evidence, skill='# 检查现金流')

    def test_portfolio_skill_uses_current_entries_and_is_rendered_in_pdf(self):
        client = Mock()
        client.responses.create.return_value.output_text = json.dumps({'analysis': '行业重叠需核实。'})
        entries = [('北京银行', 'CN:601169.SS', {'summary': '本轮分析', 'custom_analysis': '个股专项结论',
                    'rating': '观察', 'generated_at': '2026-11-14', 'evidence': [], 'secret_note': 'do-not-send'}, False)]
        with patch.dict('sys.modules', {'openai': SimpleNamespace(OpenAI=lambda **_: client)}):
            result = portfolio_skill_analysis(SimpleNamespace(api_key='test', model='test'), '# 行业重叠', entries, {})
        request = client.responses.create.call_args.kwargs
        self.assertIn('# 行业重叠', request['input'][1]['content'])
        self.assertIn('本轮分析', request['input'][2]['content'])
        self.assertIn('个股专项结论', request['input'][2]['content'])
        self.assertNotIn('do-not-send', request['input'][2]['content'])
        self.assertFalse(request['store'])
        pdf = render_portfolio_analysis_pdf('成都', entries, portfolio_analysis=result)
        text = ''.join(page.extract_text() for page in PdfReader(BytesIO(pdf)).pages)
        self.assertIn('行业重叠需核实', text)
        self.assertIn('个股专项结论', text)

    def test_export_routes_each_skill_to_its_own_analysis(self):
        app = SimpleNamespace(config_store=SimpleNamespace(read=lambda: {
            'analysis_skills': {'instrument': '个股要求', 'portfolio': '组合要求'},
            'portfolio': {'name': '成都', 'positions': [{'market': 'US', 'symbol': 'AAPL'}]}}),
            config_path=Path('unused'))
        worker = InstrumentAnalysis(app)
        entries = [('Apple', 'US:AAPL', {'summary': '本轮结果'}, False)]
        try:
            with patch.object(worker, '_fresh_export_entries', return_value=(entries, {})) as fresh, \
                 patch('quant_news_monitor.instrument_analysis.load_config', return_value=SimpleNamespace(analysis='config')), \
                 patch('quant_news_monitor.analysis_skills.portfolio_skill_analysis', return_value='组合结论') as synthesize, \
                 patch('quant_news_monitor.briefing_pdf.render_portfolio_analysis_pdf', return_value=b'pdf') as render:
                _, content = worker.export_fresh_portfolio_pdf('default')
                self.assertEqual(fresh.call_args.kwargs['skill'], '个股要求')
                synthesize.assert_called_once_with('config', '组合要求', entries, {})
                self.assertEqual(render.call_args.kwargs['portfolio_analysis'], '组合结论')
                self.assertEqual(content, b'pdf')
                synthesize.side_effect = ValueError('test failure')
                with self.assertRaisesRegex(ValueError, '组合 Skill 分析失败'):
                    worker.export_fresh_portfolio_pdf('default')
                self.assertEqual(render.call_count, 1)
                self.assertFalse(worker.exports)
        finally:
            worker.executor.shutdown(wait=True)

    def test_changed_skill_marks_cached_analysis_stale_and_is_passed_to_job(self):
        saved = {'status': 'ready', 'rating': '观察', 'attempted_at': '2099-01-01', 'skill_hash': skill_hash('old')}
        app = SimpleNamespace(config_store=SimpleNamespace(read=lambda: {'analysis_skills': {'instrument': 'new'},
            'portfolio': {'positions': [{'market': 'US', 'symbol': 'AAPL'}]}}), config_path=Path('unused'))
        worker = InstrumentAnalysis(app)
        worker.cache['US:AAPL'] = saved
        try:
            self.assertEqual(worker.snapshot('default')['items']['US:AAPL']['status'], 'stale')
            with patch('quant_news_monitor.instrument_analysis.load_config', return_value=SimpleNamespace(analysis=SimpleNamespace(api_key='test'))), patch.object(worker, '_submit') as submit:
                worker.request('default', {'action': 'ensure'})
                self.assertEqual(submit.call_args.kwargs['skill'], 'new')
        finally:
            worker.executor.shutdown(wait=True)
