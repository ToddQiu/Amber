import base64
import json
import threading
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from quant_news_monitor.research_ledger import ResearchLedger
from quant_news_monitor.config_store import ConfigStore
from quant_news_monitor.webapp import DashboardServer
from test_investment import example


class InvestmentHTTPTests(unittest.TestCase):
    def setUp(self):
        self.folder = TemporaryDirectory()
        ledger = ResearchLedger(Path(self.folder.name) / 'research.db')
        config = ConfigStore(Path(self.folder.name) / 'config.json')
        config.write({})
        self.server = DashboardServer(('127.0.0.1', 0), SimpleNamespace(portfolio_ledger=ledger, config_store=config))
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = f'http://127.0.0.1:{self.server.server_port}'

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()
        self.folder.cleanup()

    def request(self, path, data=None, headers=None):
        req = Request(self.base + path, data=json.dumps(data).encode() if data is not None else None,
                      headers={'Content-Type':'application/json', **(headers or {})})
        try:
            response = urlopen(req, timeout=5)
        except HTTPError as error:
            response = error
        with response:
            return response.status, dict(response.headers), json.load(response)

    def test_save_read_export_and_version_conflict(self):
        payload={'plan':example(), 'base_version':0}
        self.assertEqual(self.request('/api/investment/save', payload)[0], 200)
        self.assertEqual(self.request('/api/investment')[2]['items'][0]['version'], 1)
        status, headers, body = self.request('/api/investment/export?id=test-plan')
        self.assertEqual(status, 200)
        self.assertIn('attachment', headers['Content-Disposition'])
        self.assertEqual(body['format'], 'stock-investment-plan')
        self.assertEqual(body['plan']['trades'], [])
        self.assertEqual(self.request('/api/investment/save', payload)[0], 400)
        self.assertEqual(self.request('/api/investment/export?id=missing')[0], 404)

    def test_external_origin_cannot_read_or_mutate_private_plan(self):
        headers={'Origin':'https://untrusted.example'}
        self.assertEqual(self.request('/api/investment', headers=headers)[0], 403)
        self.assertEqual(self.request('/api/investment/save', {'plan':example(),'base_version':0}, headers)[0], 403)
        self.assertEqual(self.request('/api/investment')[2]['items'], [])

    def test_failed_validation_does_not_write(self):
        p=example();p['targets'][0]['amount']=10001
        self.assertEqual(self.request('/api/investment/save', {'plan':p,'base_version':0})[0], 400)
        self.assertEqual(self.request('/api/investment')[2]['items'], [])

    def test_import_into_selected_book_preserves_other_plans_and_actual_holdings(self):
        book = self.request('/api/portfolios', {'name': 'Import test'})[2]['id']
        plan = example()
        self.request('/api/investment/save', {'plan': plan, 'base_version': 0})
        rules = {**example(), 'id': 'existing-rules', 'targets': [], 'budget': 5000}
        self.request('/api/investment/save', {'plan': rules, 'base_version': 0, 'portfolio_id': book})
        before_config = self.server.app_state.config_store.read()
        before_default = self.request('/api/investment')[2]
        before_rules = self.request('/api/investment?portfolio_id=' + book)[2]['items'][0]
        data = base64.b64encode(json.dumps({'format': 'stock-investment-plan', 'plan': plan}).encode()).decode()
        payload = {'filename': 'plan.json', 'data': data, 'portfolio_id': book}
        status, _, first = self.request('/api/investment/import', payload)
        self.assertEqual(status, 200)
        self.assertFalse(first['already_imported'])
        second = self.request('/api/investment/import', payload)[2]
        self.assertTrue(second['already_imported'])
        self.assertEqual(second['version'], first['version'])
        rows = self.request('/api/investment?portfolio_id=' + book)[2]['items']
        self.assertEqual(len(rows), 2)
        self.assertIn(before_rules, rows)
        self.assertEqual(first['plan']['targets'], second['plan']['targets'])
        self.assertEqual(first['plan']['trades'], [])
        self.assertEqual(self.request('/api/investment')[2], before_default)
        self.assertEqual(self.server.app_state.config_store.read(), before_config)


if __name__ == '__main__':
    unittest.main()
