import json
import unittest
import test_hosted
from http.client import HTTPConnection
from unittest.mock import patch
from quant_news_monitor.hosted_mini import APP_ID, SESSION_PATH


class MiniCloudTests(unittest.TestCase):
    def setUp(self):
        # Cold market-calendar initialization can exceed the web fixture's 10s timeout.
        client = patch.object(test_hosted, 'HTTPConnection',
            lambda *args, **kwargs: HTTPConnection(*args, **{**kwargs, 'timeout': 40}))
        client.start()
        self.addCleanup(client.stop)
        self.fixture = test_hosted.HostedRoutesTests()
        self.fixture.setUp()
        self.accounts = self.fixture.server.accounts

    def tearDown(self):
        self.fixture.tearDown()

    def request(self, path, method="GET", payload=None, token="", **headers):
        return self.fixture.request(path, method, payload, {
            "Authorization": "Bearer " + token if token else None, "Origin": None,
            "Referer": f"https://servicewechat.com/{APP_ID}/devtools/page-frame.html", **headers})

    def login(self, name, password):
        status, _, data = self.request(SESSION_PATH, "POST", {"name": name, "password": password})
        self.assertEqual(status, 200, data)
        return json.loads(data)

    def member(self, name, group=None):
        return self.accounts.activate(name, "password-for-test", ticket=self.accounts.invite(name, group))

    def test_login_keeps_web_session_separate_and_logout_revokes_token(self):
        user = self.member("Todd")
        web = self.accounts.session(user)
        info = self.login("Todd", "password-for-test")
        self.assertEqual(info["user"], user)
        self.assertEqual(info["group"], "personal")
        self.assertTrue(info["token"].startswith("mini_"))
        self.assertEqual(self.request('/api/portfolios', token=info['token'])[0], 200)
        self.assertEqual(self.request(SESSION_PATH, "POST", {"action": "logout"}, info['token'])[0], 200)
        self.assertEqual(self.request('/api/portfolios', token=info['token'])[0], 401)
        self.assertEqual(self.accounts.identify(web), user)

    def test_failed_mini_logins_are_rate_limited(self):
        self.member("Todd")
        for _ in range(8):
            status, _, _ = self.request(SESSION_PATH, "POST",
                                        {"name": "Todd", "password": "wrong-password"})
            self.assertEqual(status, 401)
        status, _, _ = self.request(SESSION_PATH, "POST",
                                    {"name": "Todd", "password": "password-for-test"})
        self.assertEqual(status, 429)

    def test_native_session_does_not_relax_browser_csrf(self):
        token = self.login("admin", self.fixture.key)["token"]
        for headers in ({"Origin": "https://evil.example"}, {"Origin": "https://stock.example.com"},
                        {"Referer": "https://servicewechat.com/wxwrong/0/page-frame.html"},
                        {"Referer": None}, {"Sec-Fetch-Site": "cross-site"}, {"Cookie": "anything=1"}):
            self.assertEqual(self.request('/api/portfolios', 'POST', {'name': 'blocked'}, token, **headers)[0], 403)
        status = self.fixture.request('/api/portfolios', overrides={
            'Authorization': None, 'Cookie': '__Host-stock_session=' + token})[0]
        self.assertEqual(status, 401)
        web = self.accounts.session('stock')
        self.assertNotEqual(self.request('/api/portfolios', token=web)[0], 200)

    def test_mh_cloud_write_is_visible_to_other_member_and_browser(self):
        group = self.accounts.create_group("MH")
        first, second = self.member("Harry", group), self.member("Winnie", group)
        one, two = self.login("Harry", "password-for-test"), self.login("Winnie", "password-for-test")
        self.assertEqual(one['group'], two['group'])
        status, _, data = self.request('/api/portfolios', 'POST', {'name': '温州同步验证'}, one['token'])
        self.assertEqual(status, 200, data)
        identifier = json.loads(data)['id']
        rows = json.loads(self.request('/api/portfolios', token=two['token'])[2])['portfolios']
        self.assertIn(identifier, [row['id'] for row in rows])
        browser = self.fixture.request('/api/portfolios', overrides={'Authorization': None,
            'Cookie': '__Host-stock_session=' + self.accounts.session(second)})
        self.assertIn(identifier, [row['id'] for row in json.loads(browser[2])['portfolios']])
        opening = {'portfolio_id': identifier, 'market': 'US', 'symbol': 'MU', 'quantity': 10,
                   'average_cost': 100, 'plan': {'buy_reason': '同步验证'},
                   'opening_trade': {'trade_date': '2026-11-28', 'fee': 1, 'request_id': 'mini-opening-test'}}
        for _ in range(2):
            status, _, data = self.request('/api/portfolio/positions', 'POST', opening, one['token'])
            self.assertEqual(status, 201, data)
        sell = {'portfolio_id': identifier, 'market': 'US', 'symbol': 'MU', 'action': 'sell',
                'quantity': 2, 'execution_price': 110, 'fee': 1, 'trade_date': '2026-11-28',
                'cost_fees_confirmed': True, 'sell_reason': '调整配置', 'request_id': 'mini-sale-test'}
        for _ in range(2):
            status, _, data = self.request('/api/portfolio/adjust', 'POST', sell, two['token'])
            self.assertEqual(status, 200, data)
        path = '/api/portfolio/details?portfolio_id=' + identifier
        mini_ledger = json.loads(self.request(path, token=one['token'])[2])['trades']
        web_ledger = json.loads(self.fixture.request(path, overrides={'Authorization': None,
            'Cookie': '__Host-stock_session=' + self.accounts.session(second)})[2])['trades']
        self.assertEqual(mini_ledger, web_ledger)
        self.assertEqual(len(mini_ledger['records']), 2)
        self.assertEqual([row['trade_type'] for row in mini_ledger['records']], ['建仓', '减仓'])
        account = {'portfolio_id': identifier, 'principal': 1000, 'principal_currency': 'USD',
                   'cash_balances': {'CNY': 10, 'USD': 20}}
        status, _, data = self.request('/api/portfolio/account', 'POST', account, two['token'])
        self.assertEqual(status, 200, data)
        self.member('Guest05')
        guest = self.login('Guest05', 'password-for-test')
        own = json.loads(self.request('/api/portfolios', token=guest['token'])[2])['portfolios']
        self.assertNotIn(identifier, [row['id'] for row in own])
        self.assertNotEqual(self.request('/api/portfolio/snapshot?portfolio_id=' + identifier, token=guest['token'])[0], 200)
        self.assertEqual(self.request('/api/portfolios', token=two['token'], **{'X-STock-Workspace': first})[0], 401)

    def test_password_change_revokes_other_sessions_and_disabled_account_is_rejected(self):
        user = self.member('Todd')
        a, b = self.login('Todd', 'password-for-test'), self.login('Todd', 'password-for-test')
        status, _, data = self.request(SESSION_PATH, 'POST', {'action': 'password',
            'current': 'password-for-test', 'new': 'updated-password-for-test'}, a['token'])
        self.assertEqual(status, 200, data)
        self.assertEqual(self.request(SESSION_PATH, token=b['token'])[0], 401)
        token = json.loads(data)['token']
        self.accounts.enable(user, False)
        self.assertEqual(self.request(SESSION_PATH, token=token)[0], 401)
