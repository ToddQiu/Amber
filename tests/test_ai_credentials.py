import json
import os
from pathlib import Path
import sys
import threading
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from quant_news_monitor.ai_credentials import OpenAICredentials
from quant_news_monitor.analyzers import OpenAIAnalyzer, select_analyzer
from quant_news_monitor.config import load_config, analysis_config_from_raw
from quant_news_monitor.config_store import ConfigStore
from quant_news_monitor.webapp import AppState, DashboardServer

KEY = 'sk-synthetic-credential-for-tests-only'


class CredentialsTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / 'config.json'
        self.path.write_text('{"analysis":{"mode":"auto","model":"gpt-5-mini"},"watchlist":[{"market":"US","symbol":"AAPL","name":"Apple"}]}')
        self.store = OpenAICredentials(self.path)
        self.env = patch.dict(os.environ, {'OPENAI_API_KEY': ''})
        self.env.start(); self.addCleanup(self.env.stop)

    def test_encrypted_save_load_clear_and_no_config_or_repr_leak(self):
        before = self.path.read_bytes()
        with patch('quant_news_monitor.windows_dpapi._protect_windows', return_value=b'encrypted') as protect, \
             patch('quant_news_monitor.windows_dpapi._unprotect_windows', return_value=KEY.encode()):
            self.store.save(KEY)
            protect.assert_called_once_with(KEY.encode())
            self.assertEqual(self.store.path.read_bytes(), b'encrypted')
            self.assertEqual(self.store.load(), KEY)
            analysis = load_config(self.path).analysis
            self.assertEqual(analysis.api_key, KEY)
            self.assertNotIn(KEY, repr(analysis))
            self.assertEqual(self.store.status(), {'configured': True, 'source': 'windows_dpapi', 'error': None})
            self.store.clear()
            self.assertIsNone(load_config(self.path).analysis.api_key)
        self.assertEqual(self.path.read_bytes(), before)

    def test_environment_is_authoritative_and_does_not_write_local_files(self):
        with patch.dict(os.environ, {'OPENAI_API_KEY': KEY}):
            self.assertEqual(self.store.load(), KEY)
            self.assertEqual(self.store.source(), 'environment')
            for operation in (lambda: self.store.save(KEY), self.store.clear):
                with self.assertRaisesRegex(ValueError, '环境变量'):
                    operation()
            self.assertFalse(self.store.path.exists())

    def test_corrupt_or_another_user_secret_does_not_break_config_and_error_is_safe(self):
        self.store.path.parent.mkdir()
        self.store.path.write_bytes(b'broken')
        with patch('quant_news_monitor.windows_dpapi._unprotect_windows', side_effect=OSError(KEY)):
            self.assertIsNone(load_config(self.path).analysis.api_key)
            status = self.store.status()
            self.assertFalse(status['configured'])
            self.assertIn('重新配置', status['error'])
            self.assertNotIn(KEY, json.dumps(status))

    def test_invalid_input_never_calls_protector(self):
        with patch('quant_news_monitor.windows_dpapi._protect_windows') as protect:
            for value in (None, 4, '', 'short', KEY + '\nextra', 'x' * 4097):
                with self.subTest(value=type(value).__name__), self.assertRaises(ValueError):
                    self.store.save(value)
            protect.assert_not_called()

    def test_analysis_only_helper_accepts_no_watchlist_and_does_not_read_config_again(self):
        self.path.unlink()
        with patch.dict(os.environ, {'OPENAI_API_KEY': KEY}):
            analysis = analysis_config_from_raw({'analysis': {'mode': 'auto'}}, self.path)
        self.assertEqual(analysis.api_key, KEY)
        self.assertEqual(analysis.model, 'gpt-5-mini')

    @unittest.skipUnless(sys.platform == 'win32', 'Windows DPAPI roundtrip')
    def test_real_windows_dpapi_roundtrip_uses_only_synthetic_secret(self):
        self.store.save(KEY)
        self.assertNotIn(KEY.encode(), self.store.path.read_bytes())
        self.assertEqual(self.store.load(), KEY)
        self.store.clear()

    def test_local_key_reaches_news_client_and_remote_error_does_not_echo_it(self):
        fake_client = Mock()
        fake_client.responses.create.side_effect = RuntimeError('bad API key: ' + KEY)
        factory = Mock(return_value=fake_client)
        with patch.dict(sys.modules, {'openai': SimpleNamespace(OpenAI=factory)}):
            analyzer, _ = select_analyzer('auto', 'gpt-5-mini', api_key=KEY)
            self.assertIsInstance(analyzer, OpenAIAnalyzer)
            factory.assert_called_once_with(api_key=KEY, base_url="https://api.openai.com/v1", timeout=45, max_retries=0)
            with self.assertRaisesRegex(RuntimeError, '远程模型调用失败') as error:
                analyzer._request(model='gpt-5-mini')
            self.assertNotIn(KEY, str(error.exception))
            factory.reset_mock()
            select_analyzer('rules', 'gpt-5-mini', api_key=KEY)
            factory.assert_not_called()

    def test_http_response_and_errors_never_return_secret(self):
        state = AppState.__new__(AppState)
        state.config_path = self.path
        state.config_store = ConfigStore(self.path)
        state.invalidate_read_snapshots = lambda: None
        server = DashboardServer(('127.0.0.1', 0), state)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        def request(payload, route='credential'):
            req = Request(f'http://127.0.0.1:{server.server_port}/api/analysis/{route}',
                data=json.dumps(payload).encode(), headers={'Content-Type': 'application/json'})
            try: response = urlopen(req, timeout=5)
            except HTTPError as error: response = error
            with response: return response.status, json.load(response)
        try:
            with patch('quant_news_monitor.windows_dpapi._protect_windows', return_value=b'encrypted'), \
                 patch('quant_news_monitor.windows_dpapi._unprotect_windows', return_value=KEY.encode()):
                status, body = request({'api_key': KEY})
                self.assertEqual(status, 200)
                self.assertTrue(body['configured'])
                self.assertNotIn(KEY, json.dumps(body))
                status, body = request({'clear': True})
                self.assertEqual(status, 200)
                self.assertFalse(body['configured'])
                status, _ = request({'api_key': KEY, 'clear': True})
                self.assertEqual(status, 400)
            with patch('quant_news_monitor.windows_dpapi._protect_windows', side_effect=OSError(KEY)):
                status, body = request({'api_key': KEY})
                self.assertEqual(status, 400)
                self.assertNotIn(KEY, json.dumps(body))
            with patch.dict(os.environ, {'DEEPSEEK_API_KEY': KEY}), patch('httpx.post') as send:
                response = send.return_value
                response.is_success = True
                response.json.return_value = {'choices':[{'finish_reason':'stop','message':{'content':'{"ok":true}'}}]}
                status, body = request({'provider':'deepseek', 'model':'account-model'})
                self.assertEqual(status, 200)
                self.assertTrue(body['configured'])
                self.assertNotIn(KEY, json.dumps(body))
                settings = {key:body[key] for key in ('model', 'provider', 'base_url')}
                self.assertEqual(request(settings, 'test'), (200, {'ok': True}))
                self.assertEqual(send.call_args.args[0], 'https://api.deepseek.com/chat/completions')
                self.assertEqual(request({**settings, 'model':'unsaved'}, 'test')[0], 400)
                self.assertEqual(send.call_count, 1)
        finally:
            server.shutdown(); server.server_close(); thread.join(2)


if __name__ == '__main__': unittest.main()
