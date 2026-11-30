import copy
import json
import threading
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from quant_news_monitor.config_store import ConfigStore
from quant_news_monitor.webapp import AppState, DashboardServer
from test_webapp import make_config


ITEM = {'market': 'US', 'symbol': 'AAPL', 'name': 'Apple',
        'analysis': '  盈利与估值分析\n关注下次财报  ', 'reason': '  等待符合估值条件  '}


class WhitelistTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = ConfigStore(make_config(Path(self.temp.name)))

    def test_add_and_edit_persist_notes_and_join_monitoring_without_changing_accounts(self):
        before = self.store.read()
        saved = self.store.save_stock_whitelist(ITEM)
        after = ConfigStore(self.store.path).read()
        self.assertEqual(after['stock_whitelist'][0], saved)
        self.assertEqual(saved['analysis'], ITEM['analysis'].strip())
        self.assertEqual(saved['reason'], ITEM['reason'].strip())
        self.assertEqual(after['watchlist'][-1]['symbol'], 'AAPL')
        self.assertEqual(after['watchlist'][:-1], before['watchlist'])
        self.assertEqual({k:v for k,v in after.items() if k not in {'stock_whitelist','watchlist'}},
                         {k:v for k,v in before.items() if k != 'watchlist'})
        edited = self.store.save_stock_whitelist({**ITEM, 'name':'forged', 'action':'update', 'reason':'补充理由'})
        self.assertEqual(edited['name'], saved['name'])
        self.assertEqual(edited['created_at'], saved['created_at'])
        self.assertEqual(len(self.store.read()['watchlist']), 2)
        self.assertEqual(len(self.store.read()['stock_whitelist']), 1)

    def test_existing_watch_settings_survive_and_whitelist_removal_keeps_monitoring(self):
        before = self.store.read()
        self.store.save_stock_whitelist({**ITEM, 'symbol':'MU', 'name':'Micron'})
        self.assertEqual(self.store.read()['watchlist'], before['watchlist'])
        self.assertTrue(self.store.remove_stock_whitelist('US', 'MU'))
        self.assertFalse(self.store.remove_stock_whitelist('US', 'MU'))
        after = self.store.read()
        self.assertEqual(after.pop('stock_whitelist'), [])
        self.assertEqual(after, before)

    def test_invalid_notes_and_duplicate_normalized_symbols_do_not_write(self):
        for change in ({'analysis':''}, {'reason':'  '}, {'analysis':None}, {'reason':False},
                       {'analysis':'x'*2001}, {'reason':'x'*2001}, {'action':'bad'}, {'market':'FUND'}):
            with self.subTest(change=change):
                before = self.store.path.read_bytes()
                with self.assertRaises(ValueError): self.store.save_stock_whitelist({**ITEM, **change})
                self.assertEqual(self.store.path.read_bytes(), before)
        self.store.save_stock_whitelist({**ITEM, 'market':'HK', 'symbol':'700', 'name':'Tencent'})
        before = self.store.path.read_bytes()
        with self.assertRaisesRegex(ValueError, '已在白名单'):
            self.store.save_stock_whitelist({**ITEM, 'market':'HK', 'symbol':'0700.HK'})
        self.assertEqual(self.store.path.read_bytes(), before)
        with self.assertRaisesRegex(ValueError, '已不存在'):
            self.store.save_stock_whitelist({**ITEM, 'action':'update'})

    def test_failed_atomic_write_does_not_add_either_list(self):
        before = self.store.path.read_bytes()
        with patch('quant_news_monitor.config_store.os.replace', side_effect=OSError('disk full')):
            with self.assertRaises(OSError): self.store.save_stock_whitelist(ITEM)
        self.assertEqual(self.store.path.read_bytes(), before)

    def test_http_add_resolves_identity_edit_works_offline_and_remove_preserves_monitor(self):
        server = DashboardServer(('127.0.0.1',0), SimpleNamespace(
            config_store=self.store, config_path=self.store.path, briefing_monitor=SimpleNamespace()))
        worker = threading.Thread(target=server.serve_forever,daemon=True); worker.start()
        def request(method='GET', body=None, suffix=''):
            url = f'http://127.0.0.1:{server.server_port}/api/watchlist/whitelist{suffix}'
            req = Request(url, method=method, data=json.dumps(body).encode() if body is not None else None,
                          headers={'Content-Type':'application/json'})
            with urlopen(req,timeout=5) as response: return json.load(response)
        try:
            self.assertEqual(request(), {'items':[]})
            identity = {'market':'US','symbol':'AAPL','name':'Apple'}
            with patch('quant_news_monitor.security_master.resolve',return_value=identity) as resolve:
                saved = request('POST', {**ITEM,'name':'forged'})['item']
                self.assertEqual(saved['name'],'Apple'); resolve.assert_called_once()
            with patch('quant_news_monitor.security_master.resolve',side_effect=AssertionError('editing queried network')):
                request('POST', {**ITEM,'action':'update','reason':'修改后的理由'})
            self.assertEqual(request()['items'][0]['reason'],'修改后的理由')
            with self.assertRaises(HTTPError) as error:
                request('POST',{**ITEM,'action':'update','analysis':''})
            self.assertEqual(error.exception.code,400); error.exception.close()
            self.assertTrue(request('DELETE',suffix='/US/AAPL')['ok'])
            self.assertEqual(request()['items'],[])
            self.assertTrue(any(row['symbol']=='AAPL' for row in self.store.read()['watchlist']))
        finally:
            server.shutdown(); server.server_close(); worker.join(2)

    def test_dashboard_carries_whitelist_on_the_existing_watchlist_page(self):
        self.store.save_stock_whitelist(ITEM)
        state = AppState(self.store.path,start_asset_monitor=False)
        try:
            data = state.dashboard(compact=True)
            self.assertEqual(data['stock_whitelist'][0]['reason'], ITEM['reason'].strip())
            self.assertTrue(any(row['symbol']=='AAPL' for row in data['watchlist']))
        finally: state.shutdown()
