import base64
import json
import threading
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import MagicMock, patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from quant_news_monitor import sentimentrader as st
from quant_news_monitor.config import member_credentials


CATALOG = [{'chart_name': 'Smart Money Confidence', 'url': 'model_smart'},
           {'chart_name': 'SPY Optix', 'url': 'etf_spy'}]
HISTORY = {f'2026-10-{day:02}T00:00:00.000': {'close': day} for day in range(1, 31)}


def hosted(path):
    path.mkdir(parents=True, exist_ok=True)
    (path / '.stock-hosted-workspace').touch()
    config = path / 'config.json'
    config.write_text('{}')
    return config


class DataTests(TestCase):
    def setUp(self):
        self.folder = TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.path = hosted(Path(self.folder.name))
        self.source = st.Client(self.path)

    def configure(self):
        self.source.update({'email': 'example@test.invalid', 'password': 'secret-value', 'enabled': True})
        with patch.object(st, '_fetch', return_value=CATALOG):
            self.source.catalog()
        self.source.update({'selected': ['model_smart']})

    def test_unconfigured_never_fetches_and_exposes_recommended_coverage(self):
        with patch.object(st, '_fetch') as fetch:
            self.assertEqual(self.source.snapshot()['status'], 'unconfigured')
            fetch.assert_not_called()
        self.assertEqual(len(self.source.settings()['recommended']), 10)

    def test_secret_encrypted_no_ai_or_config_changes_and_can_clear(self):
        self.configure()
        raw = self.source.credentials.path.read_bytes()
        self.assertNotIn(b'secret-value', raw)
        self.assertNotIn('password', json.dumps(self.source.settings()))
        self.assertEqual(self.path.read_text(), '{}')
        self.assertEqual(st.Client(self.path).settings()['selected'], ['model_smart'])
        self.source.update({'clear': True})
        self.assertFalse(self.source.settings()['configured'])

    def test_invalid_selection_email_and_flags_do_not_destroy_saved_settings(self):
        self.configure()
        for payload in ({'selected':['../escape']}, {'selected':['not_subscribed']}, {'enabled':'true'},
                        {'email':'someone@else.invalid'}, {'clear': True, 'enabled':False}, {'base_url':'https://evil.invalid'}):
            with self.assertRaises(ValueError): self.source.update(payload)
        self.assertEqual(self.source.settings()['selected'], ['model_smart'])

    def test_identity_change_discards_catalog_and_cached_readings(self):
        self.configure()
        with patch.object(st, '_fetch', return_value=HISTORY): self.source._refresh()
        self.source.update({'email':'other@test.invalid','password':'other-pass'})
        self.assertEqual(self.source.settings()['catalog'], [])
        self.assertEqual(self.source.snapshot()['rows'], [])

    def test_account_scope_keeps_mh_users_and_owner_separate(self):
        group = hosted(self.path.parent / 'groups' / 'mh')
        harry = hosted(self.path.parent / 'members' / 'harry')
        winnie = hosted(self.path.parent / 'members' / 'winnie')
        token = member_credentials.set((group, harry))
        try:
            first = st.client(group)
            first.update({'email':'harry@test.invalid','password':'private-harry'})
            member_credentials.set((group, winnie))
            self.assertFalse(st.client(group).settings()['configured'])
            self.assertFalse(st.client(self.path).settings()['configured'])
            member_credentials.set((group, harry))
            self.assertIs(st.client(group), first)
        finally: member_credentials.reset(token)

    def test_history_dates_delta_sample_percentile_and_missing_are_not_fabricated(self):
        now = datetime(2026, 11, 22, tzinfo=timezone.utc)
        history = st._history(HISTORY, now)
        row = st._row({'id':'model_smart','name':'Smart'}, history, now.isoformat())
        self.assertEqual((row['date'], row['value'], row['change'], row['samples']), ('2026-10-30',30,1,30))
        self.assertEqual(row['percentile'], 98.3)
        self.assertNotEqual(row['date'], row['captured_at'][:10])
        self.assertIsNone(st._row({}, history[:2], now.isoformat())['percentile'])
        self.assertIsNone(st._row({}, [], None)['value'])
        for value in (float('nan'), float('inf'), '1.0', True):
            with self.assertRaises(st.DataError): st._history({'2026-11-20': {'close':value}}, now)
        with self.assertRaises(st.DataError): st._history({'2026-11-23': {'close':1}}, now)
        self.assertEqual(st._history({'2026-11-20': {'close':0}}, now)[0]['value'], 0)

    def test_failure_keeps_prior_dates_and_marks_stale_then_throttles(self):
        self.configure()
        with patch.object(st, '_fetch', return_value=HISTORY): self.source._refresh()
        before = self.source.rows[0]
        with patch.object(st, '_fetch', side_effect=st.DataError('blocked')): self.source._refresh()
        after = self.source.rows[0]
        self.assertEqual(after['status'], 'error')
        self.assertEqual(after['date'], before['date'])
        self.assertEqual(after['captured_at'], before['captured_at'])
        with patch.object(st.threading, 'Thread') as thread:
            self.source.snapshot(refresh=True)
            self.source.snapshot(refresh=True)
            self.assertEqual(thread.call_count, 1)

    def test_inflight_old_credentials_cannot_repopulate_after_clear(self):
        self.configure()
        started, release = threading.Event(), threading.Event()
        def fetch(*args): started.set(); release.wait(3); return HISTORY
        with patch.object(st, '_fetch', side_effect=fetch):
            worker = threading.Thread(target=self.source._refresh)
            worker.start(); self.assertTrue(started.wait(2))
            self.source.update({'clear':True}); release.set(); worker.join(3)
        self.assertEqual(self.source.rows, [])

    def test_legacy_double_json_and_redirection_keep_credentials_at_fixed_vendor(self):
        mock = MagicMock()
        mock.open.return_value.__enter__.return_value.read.return_value = json.dumps(json.dumps(CATALOG)).encode()
        with patch.object(st, 'build_opener', return_value=mock):
            data = st._fetch('/getAllUserSelectedSymbols', {'email':'test@x.invalid','password':'test-secret'})
        self.assertEqual(data, CATALOG)
        request = mock.open.call_args.args[0]
        self.assertEqual(request.full_url, st.BASE_URL + '/getAllUserSelectedSymbols')
        self.assertEqual(base64.b64decode(request.get_header('Authorization').split()[1]), b'test@x.invalid:test-secret')
        self.assertIsNone(st._NoRedirect().redirect_request(request, None, 302, '', {}, 'https://other.invalid'))
        mock.open.return_value.__enter__.return_value.read.return_value = b'{"error":"private-server-details"}'
        with patch.object(st, 'build_opener', return_value=mock), self.assertRaises(st.DataError) as error:
            st._fetch('/getAllUserSelectedSymbols', {'email':'test@x.invalid','password':'test-secret'})
        self.assertNotIn('private-server-details', str(error.exception))

    def test_catalog_uses_real_ids_and_discards_paths(self):
        self.assertEqual(st._catalog(CATALOG)[1]['id'], 'etf_spy')
        self.assertEqual(st._catalog([*CATALOG, {'chart_name':'bad','url':'../../secret'}]), st._catalog(CATALOG))

    def test_http_settings_catalog_and_snapshot_routes(self):
        from quant_news_monitor.webapp import DashboardServer
        server = DashboardServer(('127.0.0.1',0), SimpleNamespace(config_path=self.path))
        worker = threading.Thread(target=server.serve_forever, daemon=True); worker.start()
        base = f'http://127.0.0.1:{server.server_port}'
        def request(path, payload=None, origin=None):
            data = None if payload is None else json.dumps(payload).encode()
            headers = {'Content-Type':'application/json'}
            if origin: headers['Origin']=origin
            with urlopen(Request(base+path,data=data,headers=headers),timeout=3) as response: return json.load(response)
        try:
            self.assertFalse(request('/api/sentimentrader/settings')['configured'])
            saved = request('/api/sentimentrader/settings', {'email':'test@x.invalid','password':'test-secret'})
            self.assertTrue(saved['configured']); self.assertNotIn('password', saved)
            with patch.object(st, '_fetch', return_value=CATALOG):
                self.assertEqual(len(request('/api/sentimentrader/catalog', {})['catalog']),2)
            self.assertEqual(request('/api/sentimentrader')['status'],'disabled')
            with self.assertRaises(HTTPError) as error:
                request('/api/sentimentrader/settings', {'clear':True}, 'https://wrong.invalid')
            self.assertEqual(error.exception.code,403); error.exception.close()
            for asset in ('sentimentrader.js','sentimentrader.css'):
                with urlopen(base+'/'+asset) as response: self.assertEqual(response.status,200)
        finally:
            server.shutdown(); server.server_close(); worker.join()


class HostedDataTests(TestCase):
    def test_hosted_endpoints_require_login_and_never_share_member_credentials(self):
        from test_hosted import HostedRoutesTests
        fixture = HostedRoutesTests()
        fixture.setUp()
        try:
            for path in ('/api/sentimentrader', '/api/sentimentrader/settings', '/sentimentrader.js'):
                self.assertEqual(fixture.request(path, overrides={'Authorization':None})[0], 401)
            self.assertEqual(fixture.request('/api/sentimentrader/catalog', 'POST', {}, {'Authorization':None})[0], 401)
            accounts = fixture.server.accounts
            group = accounts.create_group('MH')
            sessions = []
            for name in ('Harry', 'Winnie'):
                password = accounts.invite(name, group)
                user = accounts.authenticate(name, password)
                sessions.append({'Authorization':None, 'Cookie':'__Host-stock_session=' + accounts.session(user)})
            status, _, body = fixture.request('/api/sentimentrader/settings', 'POST',
                                              {'email':'harry@test.invalid','password':'private-test'}, sessions[0])
            self.assertEqual(status,200)
            self.assertTrue(json.loads(body)['configured'])
            self.assertNotIn(b'private-test', body)
            for session in (sessions[1], None):
                status, _, body = fixture.request('/api/sentimentrader/settings', overrides=session)
                self.assertEqual(status,200)
                self.assertFalse(json.loads(body)['configured'])
        finally: fixture.tearDown()
