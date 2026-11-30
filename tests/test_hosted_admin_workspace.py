import json
import base64
import unittest
from urllib.parse import urlencode

import test_hosted


class AdminWorkspaceTests(unittest.TestCase):
    setUp = test_hosted.HostedRoutesTests.setUp
    tearDown = test_hosted.HostedRoutesTests.tearDown
    request = test_hosted.HostedRoutesTests.request

    def test_successful_login_enters_the_authenticated_workspace_for_every_account_type(self):
        accounts = self.server.accounts
        mh = accounts.create_group('MH')
        public = accounts.create_group('公用群组')
        cases = [('admin', self.key, 'stock', 'personal')]
        for name, group in [('Harry', mh), ('Todd', public), ('Guest05', public)]:
            password = 'test-login-password'
            user = accounts.activate(name, password, ticket=accounts.invite(name, group))
            cases.append((name, password, user, str(mh) if group == mh else 'personal'))
        form_headers = {'Authorization': None, 'Content-Type': 'application/x-www-form-urlencoded'}
        for name, password, user, group in cases:
            with self.subTest(account=name):
                code, headers, _ = self.request('/account/login', 'POST', {'name': name, 'password': password}, form_headers)
                self.assertEqual(code, 303)
                self.assertEqual(headers['Location'], '/')
                session = {'Authorization': None, 'Cookie': headers['Set-Cookie'].split(';')[0]}
                code, _, page = self.request(headers['Location'], overrides=session)
                self.assertEqual(code, 200)
                self.assertIn(f'data-hosted-user="{user}"'.encode(), page)
                self.assertIn(f'data-workspace-group="{group}"'.encode(), page)
                self.assertIn(b'href="/account"', page)
                self.assertEqual(self.request('/account', overrides=session)[0], 200)

    def test_first_activation_enters_workspace_but_failed_login_stays_on_form(self):
        ticket = self.server.accounts.invite('NewGuest')
        headers = {'Authorization': None, 'Content-Type': 'application/x-www-form-urlencoded'}
        code, response, _ = self.request('/account/activate', 'POST',
            {'code': 'NewGuest', 'password': 'new-guest-password', 'ticket': ticket}, headers)
        self.assertEqual(code, 303)
        self.assertEqual(response['Location'], '/')
        code, response, page = self.request('/account/login', 'POST',
            {'name': 'NewGuest', 'password': 'wrong-password'}, headers)
        self.assertEqual(code, 400)
        self.assertNotIn('Location', response)
        self.assertIn(b'action="/account/login"', page)

    def test_admin_login_name_replaces_stock_and_is_reserved(self):
        headers = {'Authorization': None, 'Content-Type': 'application/x-www-form-urlencoded'}
        self.assertEqual(self.request('/account/login', 'POST', {'name': 'admin', 'password': self.key}, headers)[0], 303)
        self.assertEqual(self.request('/account/login', 'POST', {'name': 'stock', 'password': self.key}, headers)[0], 400)
        old = 'Basic ' + base64.b64encode(('stock:' + self.key).encode()).decode()
        self.assertEqual(self.request('/api/portfolios', overrides={'Authorization': old})[0], 401)
        with self.assertRaises(ValueError):
            self.server.accounts.invite('Admin')

    def member(self, name):
        accounts = self.server.accounts
        user = accounts.activate(name, 'password-for-test', ticket=accounts.invite(name))
        state = self.server.member_state(user)
        return user, state, {'Authorization': None, 'Cookie': '__Host-stock_session=' + accounts.session(user)}

    def test_admin_edits_actual_member_book_and_members_remain_isolated(self):
        todd, owner, session = self.member('Todd')
        guest, other, guest_session = self.member('Guest05')
        owner.config_store.add_position({'market': 'US', 'symbol': 'GS', 'quantity': 1, 'average_cost': 884})
        workspace = 'member:' + todd
        page = '/account/shared?' + urlencode({'book': 'default', 'workspace': workspace})
        code, _, html = self.request(page)
        self.assertEqual(code, 200, html[:300])
        self.assertIn(f'data-book-workspace="{workspace}"'.encode(), html)
        headers = {'X-STock-Shared-Book': 'default', 'X-STock-Book-Workspace': workspace}
        code, _, raw = self.request('/api/portfolio/snapshot', overrides=headers)
        self.assertEqual(code, 200, raw[:300])
        self.assertEqual(json.loads(raw)['portfolio']['positions'][0]['symbol'], 'GS')
        update = {'action': 'meeting_save', 'name': 'Admin updated Todd'}
        self.assertEqual(self.request('/api/portfolio/records', 'POST', update, headers)[0], 200)
        code, _, raw = self.request('/api/portfolio/records', overrides=session)
        self.assertEqual(json.loads(raw)['meetings'][0]['name'], update['name'])
        self.assertEqual(json.loads(self.request('/api/portfolio/records', overrides=guest_session)[2])['meetings'], [])
        for member_session in (session, guest_session):
            self.assertEqual(self.request(page, overrides=member_session)[0], 403)
            self.assertEqual(self.request('/api/portfolio/records', 'POST', update, member_session | headers)[0], 403)
        self.assertEqual(self.request('/api/portfolio/records', 'POST', {'portfolio_id': 'wrong', **update}, headers)[0], 400)

    def test_admin_directory_distinguishes_identical_default_book_ids(self):
        for name, symbol in [('Todd', 'GS'), ('Guest05', 'MU')]:
            user, state, _ = self.member(name)
            state.config_store.add_position({'market': 'US', 'symbol': symbol, 'quantity': 1, 'average_cost': 10})
        code, _, raw = self.request('/api/portfolios')
        self.assertEqual(code, 200)
        rows = json.loads(raw)['shared_portfolios']
        self.assertEqual({r['owner_name'] for r in rows}, {'Todd', 'Guest05'})
        self.assertEqual(len({r['owner_workspace'] for r in rows}), 2)
        self.assertTrue(all(r['id'] == 'default' and r['role'] == 'edit' for r in rows))
        for row in rows:
            headers = {'X-STock-Shared-Book': 'default', 'X-STock-Book-Workspace': row['owner_workspace']}
            data = json.loads(self.request('/api/portfolio/snapshot', overrides=headers)[2])
            self.assertEqual(data['portfolio']['positions'][0]['symbol'], 'GS' if row['owner_name'] == 'Todd' else 'MU')
        self.assertEqual(self.request('/account/shared?book=default&workspace=member:missing')[0], 403)

    def test_workspace_selector_cannot_be_used_without_book_or_with_conflicting_values(self):
        user, _, _ = self.member('Todd')
        headers = {'X-STock-Book-Workspace': 'member:' + user}
        self.assertEqual(self.request('/api/config', overrides=headers)[0], 400)
        headers['X-STock-Shared-Book'] = 'default'
        self.assertEqual(self.request('/api/portfolio/snapshot?book_workspace=member:someone-else', overrides=headers)[0], 400)

    def test_portfolio_whitelists_share_mh_records_only_with_the_allowed_book(self):
        accounts = self.server.accounts
        group = accounts.create_group('MH')
        member = accounts.activate('Harry', 'password-for-test', ticket=accounts.invite('Harry', group))
        chengdu = self.state.config_store.save_portfolio('成都持仓')['id']
        wenzhou = self.state.config_store.save_portfolio('温州实盘')['id']
        accounts.share_book(group, chengdu, True, 'edit')
        accounts.share_book(group, wenzhou, True, 'view')
        shared = self.server.member_state(member).config_store
        for symbol in ('AMZN', 'AAPL'):
            shared.save_stock_whitelist({'market': 'US', 'symbol': symbol, 'name': symbol,
                                         'analysis': '公司研究', 'reason': '备选标的'})
        shared.set_value('portfolio_whitelists', {
            chengdu: {'region': '成都', 'symbols': ['US:AMZN']},
            wenzhou: {'region': '温州', 'symbols': ['US:AAPL']},
        })
        _, _, private = self.member('Todd')
        # A personal member may hold an independent book grant without access to the MH list.
        todd = next(row['id'] for row in accounts.members() if row['name'].lower() == 'todd')
        accounts.grant(todd, wenzhou, 'edit')
        session = {'Authorization': None, 'Cookie': '__Host-stock_session=' + accounts.session(member)}
        for book, region, symbol, can_trade in ((chengdu, '成都', 'AMZN', True), (wenzhou, '温州', 'AAPL', False)):
            route = '/api/portfolio/whitelist?' + urlencode({'portfolio_id': book})
            status, _, raw = self.request(route)
            self.assertEqual(status, 200, raw)
            admin = json.loads(raw)
            self.assertEqual(admin['region'], region)
            self.assertEqual([row['symbol'] for row in admin['items']], [symbol])
            self.assertTrue(admin['can_trade'])
            status, _, raw = self.request(route, overrides=session | {'X-STock-Shared-Book': book})
            self.assertEqual(status, 200, raw)
            self.assertEqual(json.loads(raw), admin | {'can_trade': can_trade})
            self.assertEqual(json.loads(self.request(route, overrides=private)[2])['items'], [])
        route = '/api/portfolio/whitelist'
        self.assertEqual(json.loads(self.request(route, overrides=private | {'X-STock-Shared-Book': wenzhou})[2])['items'], [])
        self.assertEqual(json.loads(self.request(route)[2])['items'], [])

