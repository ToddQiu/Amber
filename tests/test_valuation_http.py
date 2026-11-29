import copy
import json
import sqlite3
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


def snapshot():
    return {'engine': 'stock-valuation-v1', 'model': 'multiples',
            'meta': {'name': 'Teaching example', 'target': 'US:DEMO', 'currency': 'USD', 'data_as_of': '2025-01-01'},
            'inputs': {'multiple_type': 'pe', 'measure': 5, 'multiple': 20, 'price': 100}}


class ValuationHTTPTests(unittest.TestCase):
    def setUp(self):
        self.folder = TemporaryDirectory()
        self.ledger = ResearchLedger(Path(self.folder.name) / 'research.db')
        config = ConfigStore(Path(self.folder.name) / 'config.json')
        config.write({})
        self.server = DashboardServer(('127.0.0.1', 0), SimpleNamespace(research_ledger=self.ledger, config_store=config))
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = f'http://127.0.0.1:{self.server.server_port}'

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()
        self.folder.cleanup()

    def request(self, payload=None, query='', origin=None):
        headers = {'Content-Type': 'application/json'}
        if origin:
            headers['Origin'] = origin
        req = Request(self.base + '/api/research/valuations' + query,
                      data=json.dumps(payload).encode() if payload is not None else None, headers=headers)
        try:
            response = urlopen(req, timeout=5)
        except HTTPError as error:
            response = error
        with response:
            return response.status, json.load(response)

    def test_versions_conflict_and_immutable_original(self):
        status, saved = self.request({'snapshot': snapshot(), 'base_version': 0})
        self.assertEqual(status, 201)
        self.assertEqual(saved['version'], 1)
        changed = copy.deepcopy(saved['snapshot'])
        changed['inputs']['multiple'] = 25
        payload = {'snapshot': changed, 'id': saved['id'], 'base_version': 1}
        self.assertEqual(self.request(payload)[1]['version'], 2)
        self.assertEqual(self.request(payload)[0], 400)
        latest = self.request()[1]
        self.assertEqual(latest['total'], 1)
        self.assertEqual(latest['items'][0]['snapshot']['inputs']['multiple'], 25)
        with self.ledger.session() as db:
            rows = db.execute('SELECT payload FROM input_versions ORDER BY id').fetchall()
            self.assertEqual(json.loads(rows[0]['payload'])['inputs']['multiple'], 20)
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute('UPDATE input_versions SET payload=?', ('{}',))

    def test_untrusted_results_are_not_stored(self):
        s = snapshot()
        s['result'] = {'value': 10000000}
        saved = self.request({'snapshot': s})[1]
        self.assertNotIn('result', saved['snapshot'])

    def test_invalid_shape_date_url_and_nonfinite_do_not_write(self):
        bad = []
        for change in ({'name': ''}, {'target': 'AAPL'}, {'currency': 'EUR'}, {'data_as_of': '2025-02-30'}, {'source_url': 'javascript:alert(1)'}):
            s = snapshot(); s['meta'].update(change); bad.append(s)
        for value in (float('nan'), float('inf'), True, {'nested': 'bad'}, list(range(31))):
            s = snapshot(); s['inputs']['measure'] = value; bad.append(s)
        for s in bad:
            with self.subTest(snapshot=s):
                self.assertEqual(self.request({'snapshot': s})[0], 400)
        self.assertEqual(self.request()[1]['total'], 0)

    def test_external_origin_cannot_access_or_save(self):
        self.assertEqual(self.request(origin='https://untrusted.example')[0], 403)
        self.assertEqual(self.request({'snapshot': snapshot()}, origin='https://untrusted.example')[0], 403)
        self.assertEqual(self.request()[1]['total'], 0)

    def test_valuation_scripts_and_styles_are_served(self):
        for path, mime in (('/valuation_core.js', 'text/javascript'), ('/valuation.js', 'text/javascript'), ('/valuation.css', 'text/css')):
            with self.subTest(path=path), urlopen(self.base + path, timeout=5) as response:
                self.assertEqual(response.status, 200)
                self.assertIn(mime, response.headers['Content-Type'])
                self.assertGreater(len(response.read()), 100)

    def test_pagination_and_latest_only(self):
        for i in range(32):
            s = snapshot(); s['meta']['name'] = str(i)
            self.ledger.save_valuation({'snapshot': s})
        first = self.request()[1]
        second = self.request(query='?offset=30')[1]
        self.assertEqual(first['total'], 32)
        self.assertEqual(len(first['items']), 30)
        self.assertEqual(len(second['items']), 2)
        self.assertEqual(first['items'][0]['snapshot']['meta']['name'], '31')


if __name__ == '__main__':
    unittest.main()
