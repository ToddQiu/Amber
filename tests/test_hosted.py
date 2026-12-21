import base64
from contextlib import closing
import json
import re
from urllib.parse import urlencode
import os
import secrets
import threading
import unittest
from http.client import HTTPConnection
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import importlib.util

from quant_news_monitor.hosted import (
    HostedServer, HostedState, create_access_key, initialize_workspace, read_access_key, validate_origin,
)
from quant_news_monitor.hosted_accounts import digest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("hosted_deploy_checks", ROOT / "deploy/manage.py")
checks = importlib.util.module_from_spec(spec)
spec.loader.exec_module(checks)


class HostedInitializationTests(unittest.TestCase):
    def test_origin_is_explicit_https_without_credentials_or_paths(self):
        self.assertEqual(validate_origin("https://stock.example.com"), "https://stock.example.com")
        for value in ("", "http://stock.example.com", "https://localhost", "https://127.0.0.1",
                      "https://u:p@stock.example.com", "https://stock.example.com/",
                      "https://stock.example.com/a", "https://stock.example.com?x=1",
                      "https://stock.example.com:8080", "https://bad_host.example"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                validate_origin(value)

    def test_workspace_never_reuses_personal_data_and_preserves_hosted_data(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            template = ROOT / "desktop/default-config.json"
            if not template.exists():
                template = ROOT / "config.example.json"
            personal = root / "personal"
            personal.mkdir()
            (personal / "config.json").write_text('{"private":"do not publish"}')
            with self.assertRaises(ValueError):
                initialize_workspace(personal, template)
            hosted = root / "hosted"
            config = initialize_workspace(hosted, template)
            raw = json.loads(config.read_text(encoding="utf-8"))
            self.assertEqual(raw["portfolio"], {"positions": [], "principal_cny": 0})
            raw["portfolio"]["principal_cny"] = 123
            config.write_text(json.dumps(raw), encoding="utf-8")
            self.assertEqual(initialize_workspace(hosted, template), config)
            self.assertEqual(json.loads(config.read_text())["portfolio"]["principal_cny"], 123)
            config.unlink()
            with self.assertRaisesRegex(ValueError, "incomplete"):
                initialize_workspace(hosted, template)

    def test_access_key_is_random_and_never_replaced(self):
        with TemporaryDirectory() as temporary:
            path = Path(temporary) / "access-key.txt"
            create_access_key(path)
            first = read_access_key(path)
            self.assertEqual(len(first), 43)
            with self.assertRaises(FileExistsError):
                create_access_key(path)
            self.assertEqual(read_access_key(path), first)
            path.write_text("password")
            with self.assertRaises(ValueError):
                read_access_key(path)


class HostedRoutesTests(unittest.TestCase):
    def invite_fields(self, body, name):
        self.assertIn(f"<output>{name}</output>".encode(), body)
        initial = re.search(rb'readonly value="([\w-]+)"', body).group(1).decode()
        return {"code": name, "ticket": initial}

    def setUp(self):
        self.temporary = TemporaryDirectory()
        root = Path(self.temporary.name)
        config = {
            "auto_monitor_enabled": False, "news_translation_enabled": False,
            "fundamentals_enabled": False,
            "analysis": {"mode": "rules"},
            "storage": {"database": "data/monitor.db", "alerts": "data/alerts.jsonl"},
            "sources": {"google_news_rss": False, "yahoo_finance_rss": False,
                        "bing_news_rss": False, "inbox": "data/inbox.jsonl", "rss_feeds": []},
            "portfolio": {"positions": [], "principal_cny": 0},
            "watchlist": [{"market": "US", "symbol": "MU", "name": "Micron", "query": "Micron"}],
        }
        path = root / "config.json"
        path.write_text(json.dumps(config), encoding="utf-8")
        self.state = HostedState(path, start_asset_monitor=False)
        self.key = secrets.token_urlsafe(32)
        self.auth = "Basic " + base64.b64encode(("admin:" + self.key).encode()).decode()
        template = root / "clean-template.json"
        template.write_text(json.dumps(config), encoding="utf-8")
        self.server = HostedServer(("127.0.0.1", 0), self.state, "https://stock.example.com", self.key, template=template)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(3)
        self.state.shutdown()
        self.temporary.cleanup()

    def request(self, path, method="GET", payload=None, overrides=None):
        headers = {"Host": "stock.example.com", "Authorization": self.auth}
        if method != "GET":
            headers.update({"Origin": "https://stock.example.com", "Content-Type": "application/json"})
        headers.update(overrides or {})
        headers = {key: value for key, value in headers.items() if value is not None}
        connection = HTTPConnection("127.0.0.1", self.server.server_port, timeout=10)
        try:
            body = urlencode(payload) if headers.get("Content-Type") == "application/x-www-form-urlencoded" else json.dumps(payload)
            connection.request(method, path, body if payload is not None else None, headers)
            response = connection.getresponse()
            return response.status, dict(response.getheaders()), response.read()
        finally:
            connection.close()

    def test_failed_logins_are_rate_limited_and_success_clears(self):
        def form(fields):
            return self.request("/account/login", "POST", fields,
                                {"Content-Type": "application/x-www-form-urlencoded",
                                 "Authorization": None})
        wrong = {"name": "admin", "password": "wrong-password"}
        for _ in range(7):
            self.assertEqual(form(wrong)[0], 400)
        status, headers, _ = form({"name": "admin", "password": self.key})
        self.assertEqual(status, 303)
        cookie = headers["Set-Cookie"].split(";")[0]
        # Success cleared the bucket: eight fresh failures are needed.
        for _ in range(8):
            self.assertEqual(form(wrong)[0], 400)
        self.assertEqual(form({"name": "admin", "password": self.key})[0], 429)
        # Basic Auth shares the admin bucket, but the live session still works.
        self.assertEqual(self.request("/api/health")[0], 429)
        self.assertEqual(self.request("/", overrides={"Authorization": None, "Cookie": cookie})[0], 200)
        # Unknown accounts are limited identically, revealing no existence.
        for _ in range(8):
            self.assertEqual(form({"name": "Nobody", "password": "wrong-password"})[0], 400)
        self.assertEqual(form({"name": "Nobody", "password": "wrong-password"})[0], 429)

    def test_stock_can_read_all_workspace_holdings(self):
        accounts = self.server.accounts
        for name in ("Guest01", "Guest02"):
            user = accounts.activate(name, "password-for-test", ticket=accounts.invite(name))
            cfg = self.state.config_path.parent / "members" / user / "config.json"
            cfg.parent.mkdir(parents=True)
            cfg.write_text(json.dumps({"portfolio": {"name": "same-book-name", "positions": [
                {"symbol": name + "-symbol", "quantity": 2, "average_cost": 3}]},
                "secret": "hidden-private-setting"}), encoding="utf-8")
        status, headers, body = self.request("/account/holdings")
        self.assertEqual(status, 200)
        self.assertEqual(headers["Cache-Control"], "no-store")
        for name in (b"Guest01-symbol", b"Guest02-symbol"):
            self.assertIn(name, body)
        self.assertNotIn(b"hidden-private-setting", body)
        status, _, body = self.request("/account/holdings", overrides={
            "Authorization": None, "Cookie": "__Host-stock_session=" + accounts.session(user)})
        self.assertEqual(status, 403)
        self.assertNotIn(b"Guest01-symbol", body)
        self.assertEqual(self.request("/account/holdings", overrides={"Authorization": None})[0], 401)

    def test_release_notice_read_state_is_per_account_and_persistent(self):
        from quant_news_monitor.hosted_accounts import HostedAccounts
        accounts = self.server.accounts
        group = accounts.create_group("MH")
        members = [accounts.activate(name, "password-for-test", ticket=accounts.invite(name, group))
                   for name in ("Harry", "Winnie")]
        headers = [{"Authorization": None, "Cookie": "__Host-stock_session=" + accounts.session(user)}
                   for user in members]
        status, response_headers, body = self.request("/api/release-notice", overrides=headers[0])
        self.assertEqual(status, 200)
        self.assertEqual(response_headers["Cache-Control"], "no-store")
        notice = json.loads(body)["notice"]
        self.assertEqual(len(notice["items"]), 3)
        for _ in range(2):
            self.assertEqual(self.request("/api/release-notice", "POST", {"id": notice["id"]}, headers[0])[0], 200)
        self.assertIsNone(json.loads(self.request("/api/release-notice", overrides=headers[0])[2])["notice"])
        self.assertEqual(json.loads(self.request("/api/release-notice", overrides=headers[1])[2])["notice"], notice)
        self.assertEqual(json.loads(self.request("/api/release-notice")[2])["notice"], notice)
        reopened = HostedAccounts(accounts.path)
        self.assertTrue(reopened.release_read(members[0], notice["id"]))
        self.assertFalse(reopened.release_read(members[1], notice["id"]))
        self.assertFalse(reopened.release_read(members[0], "a-future-release"))
        fresh_session = {**headers[0], "Cookie": "__Host-stock_session=" + accounts.session(members[0])}
        self.assertIsNone(json.loads(self.request("/api/release-notice", overrides=fresh_session)[2])["notice"])

    def test_release_notice_authentication_and_acknowledgement_validation(self):
        from quant_news_monitor.hosted import RELEASE_NOTICE
        payload = {"id": RELEASE_NOTICE["id"]}
        for method in ("GET", "POST"):
            self.assertEqual(self.request("/api/release-notice", method, payload,
                                          {"Authorization": None})[0], 401)
        for invalid in ({"id": "unknown"}, {**payload, "member": "someone-else"}, {}):
            self.assertEqual(self.request("/api/release-notice", "POST", invalid)[0], 400)
        for headers in ({"Origin": "https://evil.example"}, {"Origin": None},
                        {"X-STock-Workspace": "someone-else"}):
            self.assertIn(self.request("/api/release-notice", "POST", payload, headers)[0], (401, 403))
        self.assertIsNotNone(json.loads(self.request("/api/release-notice")[2])["notice"])
        self.assertEqual(self.request("/api/release-notice", "POST", payload)[0], 200)
        self.assertIsNone(json.loads(self.request("/api/release-notice")[2])["notice"])

    def test_every_page_api_and_export_requires_authentication(self):
        for path in ("/", "/app.js", "/market_mood.js", "/api/market-mood", "/api/dashboard", "/api/health", "/api/assets",
                     "/api/research/export", "/api/research/earnings/export", "/config.json"):
            with self.subTest(path=path):
                status, headers, body = self.request(path, overrides={"Authorization": None})
                self.assertEqual(status, 401)
                self.assertNotIn("WWW-Authenticate", headers)
                if path == "/":
                    self.assertIn(b"/account/login", body)
        for auth in ("Bearer token", "Basic !!!", "Basic c3RvY2s6d3Jvbmc="):
            self.assertEqual(self.request("/api/dashboard", overrides={"Authorization": auth})[0], 401)

    def test_market_mood_uses_public_shared_calculation(self):
        daily = {"cnn": None}
        with patch.object(self.server.daily_sentiment, 'snapshot', return_value=daily), \
                patch("quant_news_monitor.market_mood.MONITOR.snapshot", return_value={"score": 55, "coverage": 4}) as snapshot:
            status, _, body = self.request("/api/market-mood")
            self.assertEqual(status, 200)
            self.assertEqual(json.loads(body), {"score":55, "coverage":4, "daily_sentiment":daily})
            snapshot.assert_called_once_with(self.state.config_path.parent / "data" / "market_mood.db", daily_sentiment=daily)
        self.assertEqual(self.request("/market_mood.js")[0], 200)

    def test_account_forms_keep_the_origin_for_same_site_submissions(self):
        for path in ("/", "/account/login", "/account/activate", "/account"):
            with self.subTest(path=path):
                auth = self.auth if path == "/account" else None
                status, headers, body = self.request(path, overrides={"Authorization": auth})
                self.assertEqual(status, 401 if path == "/" else 200)
                self.assertIn(b'<form method="post"', body)
                self.assertEqual(headers["Referrer-Policy"], "same-origin")

    def test_invitation_isolation_sharing_and_revocation(self):
        def form(route, fields, cookie=None, admin=False):
            return self.request("/account/"+route, "POST", fields, {"Content-Type":"application/x-www-form-urlencoded",
                "Authorization":self.auth if admin else None, "Cookie":cookie})
        def invited(name):
            status, _, body = form("invite", {"name":name}, admin=True)
            self.assertEqual(status,200)
            fields = self.invite_fields(body, name) | {"password":"Strong-passphrase-55"}
            status, headers, _ = form("activate",fields)
            self.assertEqual(status,303)
            self.assertIn("HttpOnly",headers["Set-Cookie"])
            self.assertEqual(form("activate",fields)[0],400)
            return headers["Set-Cookie"].split(";")[0]
        alice,bob = invited("Alice"),invited("Bob")
        member = self.server.accounts.identify(alice.split("=")[1])
        alice_auth = {"Authorization":None,"Cookie":alice}
        bob_auth = {"Authorization":None,"Cookie":bob}
        admin_book = self.state.config_store.save_portfolio("仅管理员")
        path = "/account/shared?book="+admin_book["id"]
        self.assertEqual(self.request(path,overrides=alice_auth)[0],403)
        self.assertEqual(form("invite",{"name":"Mallory"},alice)[0],403)
        self.assertEqual(self.request("/",overrides=alice_auth)[0],200)
        self.assertEqual(self.request("/",overrides=bob_auth)[0],200)
        self.assertEqual(self.request("/api/portfolio/principal","POST",{"principal_cny":333},alice_auth)[0],200)
        self.assertEqual(self.server._member_states[member].config_store.read()["portfolio"]["principal_cny"],333)
        self.assertEqual(self.state.config_store.read()["portfolio"]["principal_cny"],0)
        self.assertNotIn("仅管理员",self.request("/api/portfolio",overrides=alice_auth)[2].decode())
        self.assertNotIn("仅管理员",self.request("/api/portfolio",overrides=bob_auth)[2].decode())
        report_id = "a"*32
        briefing = self.state.briefing_monitor
        report = {"id":report_id,"market":"GLOBAL","kind":"morning","session_date":"2026-11-18"}
        pdf = briefing._pdf_path(report)
        pdf.parent.mkdir(parents=True,exist_ok=True)
        pdf.write_bytes(b"%PDF-1.4 private test fixture")
        with briefing._db() as db:
            db.execute("""INSERT INTO briefing_reports(id,market,kind,session_date,status,created_at,payload)
                VALUES(?, 'GLOBAL','morning','2026-11-18','ready','2026-11-18','{}')""",(report_id,))
            db.execute("INSERT INTO briefing_pdf_exports(report_id,status,filename) VALUES(?,'ready',?)",(report_id,pdf.name))
        self.assertEqual(self.request("/api/briefings/pdf?id="+report_id)[2],pdf.read_bytes())
        self.assertIn(self.request("/api/briefings/pdf?id="+report_id,overrides=alice_auth)[0],(400,404))
        self.assertEqual(self.request("/api/portfolio/principal","POST",{"principal_cny":123},
                                      alice_auth|{"X-STock-Workspace":"stock"})[0],401)
        grant = {"member":member,"book":admin_book["id"],"role":"view"}
        self.assertEqual(form("grant",grant,admin=True)[0],303)
        self.assertEqual(self.request(path,overrides=alice_auth)[0],200)
        self.assertEqual(self.request(path,overrides=bob_auth)[0],403)
        position = {"book":grant["book"],"name":"Micron","symbol":"MU","quantity":"2","average_cost":"100","market":"US"}
        self.assertEqual(form("position",position,alice)[0],403)
        self.assertEqual(form("grant",grant|{"role":"edit"},admin=True)[0],303)
        with patch.object(self.state.portfolio_monitor,"trigger_refresh"):
            self.assertEqual(form("position",position,alice)[0],303)
        snapshot = "/api/portfolio/snapshot?" + urlencode({"portfolio_id":grant["book"],"shared_book":grant["book"]})
        status, _, raw = self.request(snapshot,overrides=alice_auth)
        self.assertEqual(status,200)
        self.assertEqual([p["symbol"] for p in json.loads(raw)["portfolio"]["positions"]],["MU"])
        self.assertEqual(form("grant",grant|{"role":"remove"},admin=True)[0],303)
        self.assertEqual(self.request(path,overrides=alice_auth)[0],403)
        self.assertEqual(form("enable",{"member":member,"enabled":"0"},admin=True)[0],303)
        self.assertEqual(self.request("/api/health",overrides=alice_auth)[0],401)
        self.assertEqual(form("login",{"name":"Alice","password":"Strong-passphrase-55"})[0],400)
        self.assertEqual(form("logout",{"submit":"1"},bob)[0],303)
        self.assertEqual(self.request("/api/health",overrides=bob_auth)[0],401)

    def test_group_invitations_and_live_read_only_access(self):
        def post(route, fields, cookie=None):
            return self.request("/account/"+route, "POST", fields, {
                "Content-Type":"application/x-www-form-urlencoded",
                "Authorization":None if cookie else self.auth,"Cookie":cookie})

        accounts = self.server.accounts
        self.assertEqual(post("group/create", {"name":"MH"})[0],303)
        self.assertEqual(post("group/create", {"name":"公用群组"})[0],303)
        groups = {g["name"]:g["id"] for g in accounts.groups()}
        mh, public = groups["MH"], groups["公用群组"]
        book = self.state.config_store.save_portfolio("成都持仓")["id"]
        self.assertEqual(post("group/share", {"group":mh,"book":book})[0],303)

        def invite(name, group):
            status, _, body = post("invite", {"name":name,"group":group})
            self.assertEqual(status,200)
            return self.invite_fields(body, name)

        def activate(invite_fields):
            status, headers, _ = post("activate", invite_fields | {"password":"new-member-pass"})
            self.assertEqual(status,303)
            return headers["Set-Cookie"].split(";")[0]

        old = invite("Winnie", mh)
        invitation = invite("Winnie", mh)
        for invalid in (old, {"code":"Winnie"}, invitation | {"code":"Guest01"},
                        {"code":invitation["ticket"]}):
            self.assertEqual(post("activate", invalid | {"password":"new-member-pass"})[0],400)
        guest = activate(invite("Guest01",public))
        member = activate(invitation)
        self.assertEqual(post("login", {"name":invitation["ticket"],"password":"new-member-pass"})[0],400)
        self.assertEqual(post("login", {"name":"WINNIE","password":"new-member-pass"})[0],303)
        self.assertEqual(post("login", {"name":"Winnie","password":"wrong-password"})[0],400)
        path = "/account/shared?book="+book
        def view(cookie):
            return self.request(path, overrides={"Authorization":None,"Cookie":cookie})[0]
        self.assertEqual(view(member),200)
        self.assertEqual(view(guest),403)
        self.assertEqual(post("position",{"book":book},member)[0],403)
        self.assertEqual(post("group/share",{"book":book,"group":public},guest)[0],403)
        wenzhou = self.state.config_store.save_portfolio("温州持仓")["id"]
        for key in (book,wenzhou):
            self.assertEqual(post("group/share",{"book":key,"group":mh,"role":"edit"})[0],303)
        harry = activate(invite("Harry",mh))
        def get(cookie, route):
            status, _, body = self.request(route, overrides={"Authorization":None,"Cookie":cookie})
            self.assertEqual(status,200)
            return body
        def shared(cookie, route="/api/portfolios"):
            data = json.loads(get(cookie, route))
            self.assertEqual([row["id"] for row in data["portfolios"]], ["default"])
            return {row["id"]:row for row in data["shared_portfolios"]}
        for session,route in ((member,"/api/dashboard?details=0"),(harry,"/api/portfolio/snapshot")):
            self.assertEqual({k:v["role"] for k,v in shared(session,route).items()}, {book:"edit",wenzhou:"edit"})
        self.assertEqual(shared(guest),{})
        position = {"book":book,"name":"Micron","market":"US","symbol":"MU","average_cost":"100","quantity":"2"}
        snapshot = "/api/portfolio/snapshot?" + urlencode({"portfolio_id":book,"shared_book":book})
        with patch.object(self.state.portfolio_monitor,"trigger_refresh"):
            self.assertEqual(post("position",position,member)[0],303)
            self.assertEqual(shared(harry)[book]["summary"]["position_count"],1)
            self.assertEqual(json.loads(get(harry,snapshot))["portfolio"]["positions"][0]["quantity"],2)
            trade = {"book":book,"target":"US:MU","action":"buy","quantity":"3","execution_price":"100",
                     "request_id":"shared-trade-0001"}
            self.assertEqual(post("trade",trade,harry)[0],303)
            self.assertEqual(json.loads(get(member,snapshot))["portfolio"]["positions"][0]["quantity"],5)
            self.assertEqual(shared(member)[wenzhou]["summary"]["position_count"],0)
            self.assertEqual(post("position",position,guest)[0],403)
        self.assertEqual(post("group/member",{"name":"Winnie","group":""})[0],303)
        self.assertEqual(view(member),403)
        self.assertEqual(shared(member),{})
        self.assertEqual(post("trade",trade,member)[0],403)
        self.assertEqual(view(harry),200)
        self.assertEqual(post("group/member",{"name":"Winnie","group":mh})[0],303)
        self.assertEqual(view(member),200)
        self.assertEqual(post("group/remove",{"group":mh})[0],303)
        self.assertEqual(view(member),403)

    def test_previously_issued_invites_work_on_old_form_and_in_personal_links(self):
        accounts = self.server.accounts
        for name, use_link in (("Original", False), ("Converted", True)):
            token = secrets.token_urlsafe(32)
            with closing(accounts.connect()) as db, db:
                db.execute("INSERT INTO invitations VALUES(?,?,unixepoch()+3600)", (digest(token), name.lower()))
            if use_link:
                member = accounts.activate(name, "test-member-password", ticket=token)
            else:
                member = accounts.activate(token, "test-member-password")
            self.assertEqual(accounts.authenticate(name, "test-member-password"), member)
            self.assertEqual(accounts.authenticate(token, "test-member-password"), member)

    def test_invited_member_logs_in_directly_and_can_choose_a_password(self):
        accounts = self.server.accounts
        initial = accounts.invite("Harry")
        headers = {"Authorization": None, "Content-Type": "application/x-www-form-urlencoded"}
        def login(password):
            return self.request("/account/login", "POST", {"name":"Harry","password":password}, headers)
        self.assertEqual(login("unknown-password")[0], 400)
        self.assertFalse(accounts.members())
        status, result, _ = login(initial)
        self.assertEqual(status, 303)
        cookie = result["Set-Cookie"].split(";")[0]
        auth = headers | {"Cookie": cookie}
        self.assertEqual(self.request("/account/password", "POST", {"current":"wrong","new":"new-passphrase"}, auth)[0],400)
        self.assertEqual(self.request("/account/password", "POST", {"current":initial,"new":"new-passphrase"}, auth)[0],303)
        self.assertEqual(self.request("/", overrides={"Authorization":None,"Cookie":cookie})[0],401)
        self.assertEqual(login(initial)[0],400)
        self.assertEqual(login("new-passphrase")[0],303)

    def test_model_credentials_are_private_to_each_hosted_account(self):
        from quant_news_monitor.ai_credentials import ModelCredentials
        from quant_news_monitor.config import load_config
        from quant_news_monitor.analyzers import RuleAnalyzer, select_analyzer
        from quant_news_monitor.model_providers import model_client, configured_key
        self.state.config_path.with_name(".stock-hosted-workspace").touch()
        group = self.server.accounts.create_group("公用群组")
        with patch.dict(os.environ, {"DEEPSEEK_API_KEY":"shared-test-env-key"}):
            stores = []
            for name in ("Guest01", "Guest02"):
                initial = self.server.accounts.invite(name, group)
                user = self.server.accounts.authenticate(name, initial)
                auth = {"Authorization":None, "Cookie":"__Host-stock_session=" + self.server.accounts.session(user)}
                state = self.server.member_state(user)
                def save(payload, headers=auth):
                    status, _, data = self.request("/api/analysis/credential","POST",{"provider":"deepseek"} | payload,headers)
                    self.assertEqual(status, 200)
                    return json.loads(data)
                self.assertFalse(save({})["configured"])
                key = "private-unit-key-" + name
                result = save({"api_key":key})
                self.assertEqual(result["source"], "account")
                self.assertNotIn(key, json.dumps(result))
                config = load_config(state.config_path).analysis
                self.assertEqual(model_client(config, 10).responses.key, key)
                settings = {k:result[k] for k in ("provider", "model", "base_url")}
                with patch("httpx.post") as send:
                    send.return_value.json.return_value = {"choices":[{"finish_reason":"stop",
                        "message":{"content":'{"ok":true}'}}]}
                    self.assertEqual(self.request("/api/analysis/test", "POST", settings, auth)[0],200)
                    self.assertEqual(send.call_args.kwargs["headers"]["Authorization"], "Bearer " + key)
                store = ModelCredentials(state.config_path, config.provider, config.base_url)
                self.assertNotIn(key.encode(), store.path.read_bytes())
                stores.append((store, key))
            self.assertTrue(self.state.update_analysis_credential({"provider":"deepseek","api_key":"owner-unit-key"})["configured"])
            self.assertFalse(save({"clear":True})["configured"])
            empty = load_config(state.config_path).analysis
            self.assertFalse(configured_key(empty))
            with self.assertRaises(ValueError):
                model_client(empty, 10)
            rules, _ = select_analyzer("auto",empty.model,api_key=empty.api_key,provider=empty.provider)
            self.assertIsInstance(rules, RuleAnalyzer)
            self.assertEqual(stores[0][0].load(), stores[0][1])
            self.assertFalse(stores[1][0].load())
            self.assertEqual(load_config(self.state.config_path).analysis.api_key, "owner-unit-key")

    def test_guests_in_one_group_manage_separate_portfolios(self):
        accounts = self.server.accounts
        group = accounts.create_group("公用群组")
        guests = []
        for name, quantity in (("Guest01", 2), ("Guest02", 5)):
            member = accounts.activate(name, "test-guest-password", ticket=accounts.invite(name, group))
            auth = {"Authorization": None, "Cookie": "__Host-stock_session=" + accounts.session(member)}
            state = self.server.member_state(member)
            status, _, body = self.request("/api/portfolios", "POST", {"name": "个人组合"}, auth)
            self.assertEqual(status, 200)
            book = json.loads(body)["id"]
            with patch.object(state.portfolio_monitor, "trigger_refresh"):
                status, _, _ = self.request("/api/portfolio/positions", "POST", {
                    "market": "US", "symbol": "MU", "name": "Micron", "quantity": quantity,
                    "average_cost": 100, "portfolio_id": book}, auth)
            self.assertEqual(status, 201)
            guests.append((auth, book, quantity))

        for index, (auth, book, quantity) in enumerate(guests):
            other_book = guests[1 - index][1]
            for path in ("/api/portfolios", "/api/dashboard?details=0"):
                status, _, body = self.request(path, overrides=auth)
                self.assertEqual(status, 200)
                self.assertEqual({row["id"] for row in json.loads(body)["portfolios"]}, {"default", book})
            detail = "/api/portfolio/snapshot?portfolio_id="
            status, _, body = self.request(detail + book, overrides=auth)
            self.assertEqual(status, 200)
            self.assertEqual([p["quantity"] for p in json.loads(body)["portfolio"]["positions"]], [quantity])
            self.assertEqual(self.request(detail + other_book, overrides=auth)[0], 400)
            self.assertEqual(self.request("/api/portfolios", "POST", {"id": other_book, "name": "改名"}, auth)[0], 400)

    def test_cross_origin_and_missing_origin_writes_are_rejected_before_mutation(self):
        for headers in ({"Host": "evil.example"}, {"Origin": "https://evil.example"},
                        {"Origin": "null"}, {"Origin": None}, {"Sec-Fetch-Site": "cross-site"}):
            with self.subTest(headers=headers):
                status, _, _ = self.request("/api/portfolio/principal", "POST", {"principal_cny": 999}, headers)
                self.assertEqual(status, 403)
        self.assertEqual(self.state.config_store.read()["portfolio"]["principal_cny"], 0)

    def test_all_original_modules_and_scripts_are_served(self):
        status, headers, body = self.request("/")
        self.assertEqual(status, 200)
        for marker in (b'data-view-target="portfolio"', b'data-view-target="signals"',
                       b'data-view-target="social"', b'data-view-target="assets"',
                       b'data-view-target="indices"', b'data-view-target="settings"',
                       b'data-tab="etf"', b'data-tab="earnings"', b'id="research-fundamentals-panel"'):
            self.assertIn(marker, body)
        self.assertEqual(headers["X-Frame-Options"], "DENY")
        for path in (*checks.UI_PATHS, "/icons.svg"):
            with self.subTest(path=path):
                self.assertEqual(self.request(path, overrides={"Authorization": None})[0], 401)
                self.assertEqual(self.request(path)[0], 200)
        for path in checks.API_PATHS:
            with self.subTest(path=path):
                self.assertEqual(self.request(path, overrides={"Authorization": None})[0], 401)
                status, _, data = self.request(path)
                self.assertEqual(status, 200, data.decode())
                self.assertIsInstance(json.loads(data), dict)

    def test_hosted_assistant_disabled(self):
        self.assertIsNone(self.state.assistant)
        self.assertNotIn(b'/assistant.js', self.request("/")[2])
        self.assertEqual(self.request("/api/assistant/status")[0], 403)
        self.assertEqual(self.request("/api/assistant/ask", "POST", {"question":"test"})[0], 403)

    def test_writes_reach_real_portfolio_and_research_not_a_static_mock(self):
        with patch.object(self.state.portfolio_monitor, "trigger_refresh"):
            status, _, data = self.request("/api/portfolio/positions", "POST", {
                "market": "US", "symbol": "MU", "name": "Micron", "quantity": 2, "average_cost": 100})
            self.assertEqual(status, 201, data.decode())
            status, _, data = self.request("/api/portfolio/principal", "POST", {"principal_cny": 1000})
            self.assertEqual(status, 200, data.decode())
            saved = self.state.config_store.read()["portfolio"]
            self.assertEqual(saved["positions"][0]["quantity"], 2)
            self.assertEqual(saved["principal_cny"], 1000)
            status, _, data = self.request("/api/portfolio/risk", "POST", {
                "market": "US", "symbol": "MU", "risk_settings": {"stop_price": 80, "weight_max_pct": 40}})
            self.assertEqual(status, 200, data.decode())
            self.assertEqual(json.loads(data)["item"]["risk_settings"]["stop_price"], 80)
            self.assertFalse(self.state.portfolio_monitor.snapshot()["risk"]["system_notifications_available"])
            self.assertEqual(self.request("/api/portfolio/risk", "POST", {}, {"Authorization": None})[0], 401)
            self.assertEqual(self.request("/api/portfolio/risk", "POST", {}, {"Origin": "https://evil.example"})[0], 403)
            self.assertEqual(self.request("/api/portfolio/positions/US/MU", "DELETE", {})[0], 200)
            self.assertEqual(self.state.config_store.read()["portfolio"]["positions"], [])
        self.assertEqual(self.request("/api/research/export")[0], 200)
        self.assertTrue(self.state.research_ledger.path.exists())

    def test_private_files_and_traversal_are_never_served(self):
        for path in ("/config.json", "/../config.json", "/data/monitor.db", "/secrets/access-key.txt"):
            self.assertEqual(self.request(path)[0], 404)


if __name__ == "__main__":
    unittest.main()
