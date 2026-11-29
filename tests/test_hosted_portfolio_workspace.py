import json
import re
import unittest
from io import BytesIO
from urllib.parse import unquote, urlencode
from unittest.mock import patch

from openpyxl import load_workbook
import test_hosted
from test_investment import example as investment_plan

from quant_news_monitor.instrument_analysis import InstrumentAnalysis


class SharedPortfolioWorkspaceTests(unittest.TestCase):
    request = test_hosted.HostedRoutesTests.request
    tearDown = test_hosted.HostedRoutesTests.tearDown

    def test_dividend_prefill_and_receipt_are_shared_only_with_granted_members(self):
        import uuid
        with patch('quant_news_monitor.dividend_announcements.lookup',return_value={'items':[]}) as lookup:
            self.api('/api/portfolio/dividend-announcements?market=US&symbol=MU',self.winnie)
            self.api('/api/portfolio/dividend-announcements?market=US&symbol=AAPL',self.winnie,status=400)
            self.api('/api/portfolio/dividend-announcements?market=US&symbol=MU',self.guest,status=403)
            lookup.assert_called_once_with('US','MU')
        payload=dict(id=str(uuid.uuid4()),market='US',symbol='MU',currency='USD',status='expected',payment_date='',
                     gross_amount=10,tax='',fee=0,cash_action='record_only')
        self.api('/api/portfolio/dividends',self.winnie,body=payload)
        result=self.api('/api/portfolio/details',self.harry)
        self.assertEqual(result['trades']['records'][-1]['status'],'expected')
        self.api('/api/portfolio/dividends',self.guest,body=payload,status=403)
        self.api('/api/portfolio/dividends',self.harry,body=payload|{'status':'received','payment_date':'2026-01-05','tax':2})
        result=self.api('/api/portfolio/snapshot',self.winnie)
        self.assertEqual(result['portfolio']['positions'][0]['average_cost'],96)

    def test_etf_disclosure_uses_granted_book_ledger_and_rejects_other_targets(self):
        self.state.config_store.add_position({'portfolio_id': self.book, 'market': 'US',
                                             'symbol': 'BUG', 'quantity': 2, 'average_cost': 20})
        with patch('quant_news_monitor.webapp.cached_etf', return_value={'symbol': 'BUG'}) as load:
            self.assertEqual(self.api('/api/research/etf?symbol=BUG', self.winnie)['symbol'], 'BUG')
            self.assertEqual(load.call_args.args[0].path, self.state.research_ledger.path)
            self.api('/api/research/etf?symbol=SPY', self.winnie, status=400)
            self.api('/api/research/etf?symbol=BUG', self.guest, status=403)
            self.assertEqual(load.call_count, 1)

    def test_new_shared_position_auto_analysis_uses_only_the_saving_members_key(self):
        from quant_news_monitor.portfolio_research import PortfolioResearch
        from quant_news_monitor.portfolio_monitor import PortfolioMonitor
        self.state.config_path.with_name('.stock-hosted-workspace').touch()
        self.state.update_analysis_credential({'provider': 'deepseek', 'api_key': 'owner-only-unit-key'})
        key = 'winnie-only-unit-key'
        self.assertEqual(self.request('/api/analysis/credential', 'POST',
                                     {'provider': 'deepseek', 'api_key': key}, self.winnie)[0], 200)
        for headers in (self.winnie, self.harry):
            user = self.accounts.identify(headers['Cookie'].split('=', 1)[1])
            self.server.member_state(user)._analysis_auto_enabled = True
            from quant_news_monitor.config_store import ConfigStore
            personal = ConfigStore(self.state.config_path.parent / 'members' / user / 'config.json')
            personal.set_value('analysis', personal.read()['analysis'] | {'mode': 'auto'})
        with patch.object(PortfolioResearch, 'ensure_analysis', return_value=False), \
             patch.object(PortfolioResearch, 'ensure_company', return_value=False), \
             patch.object(PortfolioMonitor, 'trigger_refresh'), \
             patch('quant_news_monitor.security_master.resolve', side_effect=lambda market, symbol: {
                 'market': market, 'symbol': symbol, 'name': symbol, 'currency': 'USD', 'asset_type': 'stock'}), \
             patch.object(InstrumentAnalysis, '_submit') as submit:
            self.api('/api/portfolio/positions', self.winnie, body={
                'market': 'US', 'symbol': 'SPY', 'quantity': 1, 'average_cost': 100}, status=201)
            self.assertTrue(submit.called)
            self.assertTrue(all(call.args[2].analysis.api_key == key for call in submit.call_args_list))
            submit.reset_mock()
            self.api('/api/portfolio/positions', self.harry, body={
                'market': 'US', 'symbol': 'MS', 'quantity': 1, 'average_cost': 100}, status=201)
            submit.assert_not_called()

    def test_shared_company_research_forwards_target_and_keeps_book_scoping(self):
        target = 'CN:600177.SS'
        for symbol in ('600177.SS', '518850.SS'):
            self.state.config_store.add_position({'portfolio_id': self.book, 'market': 'CN',
                                                 'symbol': symbol, 'quantity': 1, 'average_cost': 10})
        research = self.state.get_portfolio_research(self.book)
        research.data.update(target=target, funds={
            '518850': {'name': '本组合黄金基金'}, 'SPY': {'name': '其他组合ETF资料'},
        }, posts=[
            {'id': 'visible', 'targets': [target], 'title': '本组合消息'},
            {'id': 'private', 'targets': ['US:MSFT'], 'title': '其他组合消息'},
            {'id': 'mixed', 'targets': [target, 'US:MSFT'], 'assessments': [
                {'target': target, 'score': 1}, {'target': 'US:MSFT', 'score': -1},
            ]},
        ])
        def assert_scoped(data):
            self.assertEqual(data['requested_target'], target)
            self.assertEqual(set(data['funds']), {'518850'})
            self.assertEqual([post['id'] for post in data['posts']], ['visible', 'mixed'])
            self.assertEqual(data['posts'][1]['targets'], [target])
            self.assertEqual(data['posts'][1]['assessments'], [{'target': target, 'score': 1}])

        with patch.object(research, 'ensure_analysis', return_value=False) as ensure_analysis, \
             patch.object(research, 'ensure_company', return_value=False) as ensure_company, \
             patch.object(research, 'snapshot', wraps=research.snapshot) as snapshot:
            # Exercise the authenticated MH route and its actual _BookResearch proxy.
            data = self.api('/api/portfolio/research?' + urlencode({'year': 2026, 'target': target}), self.winnie)
            assert_scoped(data)
            ensure_analysis.assert_called_once_with(2026)
            ensure_company.assert_called_once_with(target)
            snapshot.assert_called_once_with(2026, target=target)
            user = self.accounts.identify(self.winnie['Cookie'].split('=', 1)[1])
            shared = self.server.shared_state(user, self.server.member_state(user), self.book)
            wrapper = shared.get_portfolio_research(self.book)
            snapshot.reset_mock()
            assert_scoped(wrapper.snapshot(2026))
            snapshot.assert_called_once_with(2026)
            snapshot.reset_mock()
            assert_scoped(wrapper.snapshot())
            snapshot.assert_called_once_with(None)
        self.assertEqual(set(research.data['funds']), {'518850', 'SPY'})
        self.assertEqual(len(research.data['posts']), 3)
        self.api('/api/portfolio/research?' + urlencode({'target': target}), self.guest, status=403)

    def setUp(self):
        test_hosted.HostedRoutesTests.setUp(self)
        self.accounts = self.server.accounts
        self.group = self.accounts.create_group("MH")
        self.book = self.state.config_store.save_portfolio("成都持仓")["id"]
        self.accounts.share_book(self.group, self.book, True, "edit")
        self.winnie = self.member("Winnie", self.group)
        self.harry = self.member("Harry", self.group)
        self.guest = self.member("Guest01", None)
        self.state.config_store.add_position({
            "portfolio_id": self.book, "market": "US", "symbol": "MU",
            "quantity": 2, "average_cost": 100,
        })

    def member(self, name, group):
        password = self.accounts.invite(name, group)
        code, headers, _ = self.request("/account/login", "POST", {"name": name, "password": password}, {
            "Authorization": None, "Content-Type": "application/x-www-form-urlencoded",
        })
        self.assertEqual(code, 303)
        return {"Authorization": None, "Cookie": headers["Set-Cookie"].split(";")[0]}

    def api(self, route, session, *, book=None, body=None, status=200):
        book = book or self.book
        path = route + ("&" if "?" in route else "?") + urlencode({"portfolio_id": book})
        code, _, raw = self.request(path, "POST" if body is not None else "GET", body,
                                    session | {"X-STock-Shared-Book": book})
        self.assertEqual(code, status, raw[:400])
        return json.loads(raw) if 200 <= code < 300 else None

    def test_shared_link_serves_desktop_tabs_and_live_scoped_snapshot(self):
        self.state.config_store.save_portfolio("Owner private portfolio")
        path = "/account/shared?book=" + self.book
        status, _, page = self.request(path, overrides=self.winnie)
        self.assertEqual(status, 200)
        desktop = (test_hosted.ROOT / "src/quant_news_monitor/ui/index.html").read_bytes()
        for script in re.findall(rb'<script src="([^"]+)"', desktop):
            self.assertIn(script, page)
        for marker in (f'data-shared-book="{self.book}"', 'data-book-permission="edit"',
                       'id="portfolio-position-list"', 'id="pw-skills"', '/portfolio_workspace.js',
                       '/portfolio_research.js', '/portfolio_records.js', '/investment.js'):
            self.assertIn(marker.encode(), page)
        self.assertEqual(self.request(path, overrides=self.guest)[0], 403)
        for route in ("/api/dashboard?details=0", "/api/portfolio/snapshot"):
            data = self.api(route, self.harry)
            self.assertNotIn("Owner private portfolio", json.dumps(data, ensure_ascii=False))
            self.assertEqual(data["portfolio"]["id"], self.book)
            self.assertEqual([r["symbol"] for r in data["portfolio"]["positions"]], ["MU"])
        note = {"portfolio_id": self.book, "action": "meeting_save", "name": "共享例会"}
        self.api("/api/portfolio/records", self.winnie, body=note)
        self.assertEqual(self.api("/api/portfolio/records", self.harry)["meetings"][0]["name"], "共享例会")
        plan = investment_plan()
        self.api("/api/investment/save", self.winnie, body={"plan": plan, "base_version": 0})
        self.assertEqual(self.api("/api/investment", self.harry)["items"][0]["plan"]["name"], plan["name"])
        url = "/api/investment/export?" + urlencode({"id": plan["id"], "portfolio_id": self.book, "shared_book": self.book})
        code, _, file = self.request(url, overrides=self.harry)
        self.assertEqual(code, 200)
        self.assertEqual(json.loads(file)["plan"]["id"], plan["id"])
        self.assertEqual(self.request(url, overrides=self.guest)[0], 403)
        self.accounts.share_book(self.group, self.book, True, "view")
        self.api("/api/portfolio/records", self.winnie, body=note, status=403)
        self.api("/api/portfolio/instrument-analysis", self.winnie, body={"action":"refresh"}, status=403)
        self.assertEqual(len(self.api("/api/portfolio/records", self.winnie)["meetings"]), 1)
        self.accounts.share_book(self.group, self.book, False)
        self.api("/api/portfolio/snapshot", self.harry, status=403)

    def test_admin_can_reduce_a_native_todd_position_without_a_shared_grant(self):
        book = self.state.config_store.save_portfolio("Todd")["id"]
        self.state.config_store.add_position({"portfolio_id":book, "market":"US", "symbol":"MSFT",
                                              "quantity":7, "average_cost":99})
        sale = {"portfolio_id":book, "action":"sell", "market":"US", "symbol":"MSFT",
                "quantity":2, "execution_price":100, "cost_fees_confirmed":True, "fee":0,
                "sell_reason":"测试减仓"}
        with patch.object(self.state.portfolio_monitor, "trigger_refresh"):
            code, _, raw = self.request("/api/portfolio/adjust", "POST", sale)
        self.assertEqual(code, 200, raw[:400])
        self.assertEqual(json.loads(raw)["item"]["quantity"], 5)
        for session in (self.harry, self.guest):
            status, _, raw = self.request("/api/portfolios", overrides=session)
            self.assertEqual(status, 200)
            directory = json.loads(raw)
            self.assertNotIn(book, [r["id"] for r in directory["portfolios"] + directory["shared_portfolios"]])

    def test_mh_workspace_shares_whitelist_and_research_and_preserves_personal_archive(self):
        whitelist = "/api/watchlist/whitelist"
        def read(path, session):
            status, _, raw = self.request(path, overrides=session)
            self.assertEqual(status, 200)
            return json.loads(raw)["items"]

        self.accounts.set_group("Harry", None)
        notes = {"reason": "观察后续财报", "analysis": "跟踪营收增速"}
        identity = {"market": "US", "symbol": "MU", "name": "Micron"}
        with patch("quant_news_monitor.security_master.resolve", return_value=identity):
            self.assertEqual(self.request(whitelist, "POST", identity | notes, self.harry)[0], 200)
        self.accounts.set_group("Harry", self.group)
        self.assertEqual(read(whitelist, self.harry), [])
        shared = {"market": "US", "symbol": "MSFT", "name": "Microsoft"}
        with patch("quant_news_monitor.security_master.resolve", return_value=shared):
            self.assertEqual(self.request(whitelist, "POST", shared | notes, self.winnie)[0], 200)
        self.assertEqual([item["symbol"] for item in read(whitelist, self.harry)], ["MSFT"])
        self.assertEqual(read(whitelist, self.guest), [])
        card = {"name":"MH 研究", "kind":"stock", "stance":"neutral", "target":"US:MSFT"}
        self.assertEqual(self.request("/api/research/cards", "POST", card, self.harry)[0], 201)
        self.assertEqual(read("/api/research/cards", self.winnie)[0]["name"], card["name"])
        self.assertEqual(read("/api/research/cards", self.guest), [])
        group = self.server._group_states[self.group]
        self.assertEqual([b["id"] for b in group.briefing_monitor.report_config()["portfolios"]], [self.book])
        self.assertEqual(self.request(whitelist + "/US/MSFT", "DELETE", overrides=self.harry)[0], 200)
        self.assertEqual(read(whitelist, self.winnie), [])
        self.accounts.set_group("Harry", None)
        self.assertEqual([item["symbol"] for item in read(whitelist, self.harry)], ["MU"])
        status, _, _ = self.request(whitelist, "POST", shared | notes, self.harry | {"X-STock-Group": str(self.group)})
        self.assertEqual(status, 409)
        self.assertEqual(read("/api/research/cards", self.harry), [])

    def test_briefings_start_fresh_and_new_editions_are_shared(self):
        route = "/api/briefings"
        def reports(session):
            status, _, body = self.request(route, overrides=session)
            self.assertEqual(status, 200)
            return {r["id"] for r in json.loads(body)["reports"]}
        def edition(state, identifier):
            with state.briefing_monitor._db() as db:
                db.execute("""INSERT INTO briefing_reports(id,market,kind,session_date,status,created_at,payload)
                    VALUES(?,'GLOBAL','morning','2026-11-18','ready','2026-11-18','{}')""", (identifier,))

        harry = self.accounts.identify(self.harry["Cookie"].split("=", 1)[1])
        self.accounts.set_group("Harry", None)
        edition(self.server.member_state(harry), "old-harry-edition")
        self.accounts.set_group("Harry", self.group)
        self.assertEqual(reports(self.harry), set())
        edition(self.server.member_state(harry), "new-MH-edition")
        self.assertEqual(reports(self.winnie), {"new-MH-edition"})
        self.assertEqual(reports(self.harry), reports(self.winnie))
        self.assertEqual(reports(self.guest), set())
        self.accounts.set_group("Harry", None)
        self.assertEqual(reports(self.harry), {"old-harry-edition"})

    def test_saved_options_practice_and_lessons_are_shared_without_overwriting_later_edits(self):
        route = "/api/options/workspace"
        exercise = {"version":1, "capital":10000, "case":"standard", "actions":[]}
        self.assertEqual(self.request(route, "POST", {"lesson":"pricing"}, self.winnie)[0], 200)
        self.assertEqual(self.request(route, "POST", {"exercise":exercise, "revision":0}, self.harry)[0], 200)
        status, _, body = self.request(route, overrides=self.winnie)
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body), {"revision":1, "completed":["pricing"], "exercise":exercise})
        self.assertEqual(self.request(route, "POST", {"exercise":exercise, "revision":0}, self.winnie)[0], 400)
        status, _, body = self.request(route, overrides=self.guest)
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body), {"revision":0, "completed":[], "exercise":None})
        private = dict(exercise, capital=23000)
        self.assertEqual(self.request(route, "POST", {"exercise":private, "revision":0}, self.guest)[0], 200)
        self.assertEqual(self.request(route, "POST", {"lesson":"cash"}, self.guest)[0], 200)
        guest_id = self.accounts.identify(self.guest['Cookie'].split('=', 1)[1])
        another_device = {"Authorization":None, "Cookie":"__Host-stock_session="+self.accounts.session(guest_id)}
        self.assertEqual(json.loads(self.request(route, overrides=another_device)[2]),
                         {"revision":1, "completed":["cash"], "exercise":private})
        self.assertEqual(json.loads(self.request(route, overrides=self.harry)[2])["exercise"], exercise)

    def test_default_identity_and_workbook_use_only_the_selected_shared_book(self):
        self.accounts.share_book(self.group, "default", True, "edit")
        self.api("/api/portfolio/principal", self.harry, book="default", body={"principal_cny": 101})
        self.assertEqual(self.state.config_store.read()["portfolio"]["principal_cny"], 101)
        _, _, raw = self.request("/api/portfolio/snapshot?portfolio_id=default", overrides=self.harry)
        self.assertNotEqual(json.loads(raw)["portfolio"]["summary"]["principal_base"], 101)
        self.state.config_store.set_value("stock_whitelist", [{"market": "US", "symbol": "ZZOWNER", "name": "Owner Only"}])
        url = "/api/portfolio/export.xlsx?" + urlencode({"portfolio_id": self.book, "shared_book": self.book})
        code, headers, file = self.request(url, overrides=self.harry)
        self.assertEqual(code, 200, file[:200])
        self.assertIn("spreadsheet", headers["Content-Type"])
        workbook = load_workbook(BytesIO(file), read_only=True)
        try:
            values = {str(value) for sheet in workbook for row in sheet.values for value in row}
            self.assertIn("MU", values)
            self.assertNotIn("ZZOWNER", values)
        finally:
            workbook.close()
        report = {"portfolio_id": self.book, "year": 2025, "risk": {},
                  "performance": {"year": 2025, "targets": [{"target":"US:MU"}], "matrix": [[1]]}}
        self.accounts.share_book(self.group, self.book, True, "view")
        status, headers, file = self.request("/api/portfolio/analysis.pdf", "POST", report,
                                             self.harry | {"X-STock-Shared-Book": self.book})
        self.assertEqual(status, 200, file[:200])
        self.assertTrue(file.startswith(b"%PDF-"))
        self.assertIn("成都持仓", unquote(headers["Content-Disposition"]))

    def test_research_cards_share_by_book_even_when_the_same_security_and_card_id_exist_elsewhere(self):
        route = "/api/research/cards"
        detail = "/api/portfolio/details?market=US&symbol=MU"
        owner_card = self.state.research_ledger.save_card(
            {"name": "管理员私人研究", "kind":"stock", "stance":"neutral", "target":"US:MU"})
        other_book = self.state.config_store.save_portfolio("温州持仓")["id"]
        self.accounts.share_book(self.group, other_book, True, "edit")
        self.state.config_store.add_position({"portfolio_id": other_book, "market": "US", "symbol": "MU",
                                              "quantity": 1, "average_cost": 90})
        self.assertEqual(self.api(detail, self.winnie)["cards"], [])
        card = {"id": owner_card["id"], "name": "成都研究", "kind":"stock", "stance":"neutral", "target":"US:MU"}
        created = self.api(route, self.winnie, body=card, status=201)
        self.assertEqual(created["version"], 1)
        changed = self.api(route, self.harry, body=card | {"base_version":1, "facts":"共同核对后更新"}, status=201)
        self.assertEqual(changed["version"], 2)
        self.assertEqual(self.api(detail, self.winnie)["cards"][0]["facts"], "共同核对后更新")
        self.assertEqual([c["name"] for c in self.api(route, self.harry)["items"]], ["成都研究"])
        self.assertEqual(self.api(detail, self.harry, book=other_book)["cards"], [])
        self.assertEqual(self.api(route, self.harry, book=other_book)["items"], [])
        for session in (self.winnie, self.harry, self.guest):
            status, _, raw = self.request(route, overrides=session)
            self.assertEqual(status, 200)
            self.assertEqual(json.loads(raw)["items"], [])
        private = self.state.research_ledger.position_cards({"US:MU"})
        self.assertEqual([(c["name"], c["version"]) for c in private], [("管理员私人研究", 1)])
        self.api(route, self.guest, status=403)
        self.api(route, self.harry, body=card | {"id":None, "target":"US:AAPL"}, status=400)
        self.accounts.share_book(self.group, self.book, True, "view")
        self.api(route, self.harry, body=card | {"base_version":2}, status=403)

    def test_member_ai_reads_the_shared_positions_with_the_members_skill_and_key(self):
        def skills(label):
            return {"instrument": label, "portfolio": label}
        self.state.config_store.set_value("analysis_skills", skills("管理员专用"))
        owner_key = {"provider":"deepseek", "api_key":"owner-only-unit-key"}
        self.state.config_path.with_name(".stock-hosted-workspace").touch()
        self.state.update_analysis_credential(owner_key)
        code, _, result = self.request("/api/analysis-skills", "POST", skills("Winnie 规则"), self.winnie)
        self.assertEqual(code, 200, result[:200])
        self.assertEqual(self.state.config_store.read()["analysis_skills"], skills("管理员专用"))
        action = {"portfolio_id": self.book, "action":"refresh", "market":"US", "symbol":"MU"}
        with patch.object(InstrumentAnalysis, "_submit") as submit:
            data = self.api("/api/portfolio/instrument-analysis", self.harry, body=action)
            self.assertIn("API Key", data["items"]["US:MU"]["error"])
            submit.assert_not_called()
            key = {"provider":"deepseek", "api_key":"winnie-only-unit-key"}
            self.assertEqual(self.request("/api/analysis/credential", "POST", key, self.winnie)[0], 200)
            self.api("/api/portfolio/instrument-analysis", self.winnie, body=action)
            submit.assert_called_once()
            self.assertEqual(submit.call_args.args[2].analysis.api_key, key["api_key"])
            self.assertEqual(submit.call_args.kwargs["skill"], "Winnie 规则")
            submit.reset_mock()
            data = self.api("/api/portfolio/instrument-analysis", self.harry, body=action)
            self.assertIn("API Key", data["items"]["US:MU"]["error"])
            submit.assert_not_called()
