import copy
import json
import os
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import DEFAULT, patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from test_webapp import make_config
from quant_news_monitor.config_store import ConfigStore
from quant_news_monitor.portfolio_book import get_portfolio, portfolios
from quant_news_monitor.portfolio_monitor import PortfolioMonitor
from quant_news_monitor.webapp import AppState, DashboardServer


class PortfolioBookTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = make_config(Path(self.tmp.name))
        self.store = ConfigStore(self.path)

    def position(self, portfolio_id="default", quantity=2):
        return self.store.add_position(dict(portfolio_id=portfolio_id, market="US", symbol="AAPL",
                                            quantity=quantity, average_cost=100, currency="USD"))

    def test_legacy_account_is_not_moved_or_copied(self):
        self.position()
        self.store.set_portfolio_account(dict(principal=1000, base_currency="USD", cash=10))
        old = copy.deepcopy(self.store.read()["portfolio"])
        new = self.store.save_portfolio("团队成长")
        self.assertEqual(self.store.read()["portfolio"], old)
        self.assertEqual(get_portfolio(self.store.read(), new["id"])["positions"], [])
        self.assertEqual(len(portfolios(self.store.read())), 2)
        self.assertEqual(ConfigStore(self.path).read(), self.store.read())

    def test_positions_cost_account_and_clear_are_scoped(self):
        self.position()
        book = self.store.save_portfolio("长期投资")["id"]
        self.position(book, 5)
        self.store.set_portfolio_account(dict(portfolio_id=book, principal=200, base_currency="USD"))
        self.store.adjust_position(dict(portfolio_id=book, market="US", symbol="AAPL", action="buy", quantity=5, execution_price=200))
        other = get_portfolio(self.store.read(), book)
        self.assertEqual(other["positions"][0]["average_cost"], 150)
        self.assertEqual(self.store.read()["portfolio"]["positions"][0]["quantity"], 2)
        with self.assertRaises(ValueError):
            self.position(book)
        self.assertEqual(self.store.clear_positions(book), 1)
        self.assertEqual(len(self.store.read()["portfolio"]["positions"]), 1)
        self.assertEqual(get_portfolio(self.store.read(), book)["principal"], 200)
        backup = next((self.path.parent / "data/backups/portfolio").glob("*.json"))
        self.assertEqual(json.loads(backup.read_text(encoding="utf-8"))["portfolio_id"], book)

    def test_display_currency_update_persists_without_changing_original_amounts_or_other_books(self):
        self.position()
        self.store.set_portfolio_account(dict(principal=1000, principal_currency="USD", cash=10, cash_currency="USD"))
        book = self.store.save_portfolio("港币计价组合")["id"]
        self.position(book, 5)
        self.store.set_portfolio_account(dict(portfolio_id=book, base_currency="CNY", principal=1400,
                                            principal_currency="CNY", cash=80, cash_currency="HKD"))
        expected = copy.deepcopy(self.store.read())
        for currency in ("HKD", "CNY"):
            with self.subTest(currency=currency):
                self.store.set_portfolio_account(dict(portfolio_id=book, base_currency=currency))
                get_portfolio(expected, book)["base_currency"] = currency
                self.assertEqual(ConfigStore(self.path).read(), expected)

    def test_names_invalid_ids_and_deletion_protect_existing_data(self):
        book = self.store.save_portfolio("团队一")["id"]
        self.store.save_portfolio("长期组合", book)
        for name in ("", " ", "x" * 61, "a\nb", "长期组合", None, 3):
            before = self.store.read()
            with self.assertRaises(ValueError):
                self.store.save_portfolio(name)
            self.assertEqual(before, self.store.read())
        for identifier in ("missing", "a" * 32, "", None, "../config"):
            with self.assertRaises(ValueError):
                self.store.set_portfolio_account(dict(portfolio_id=identifier, cash=3))
        self.position()
        with self.assertRaises(ValueError):
            self.store.delete_portfolio("default")
        self.position(book)
        with self.assertRaises(ValueError):
            self.store.delete_portfolio(book)
        self.store.remove_position("US", "AAPL", book)
        self.store.delete_portfolio(book)
        self.assertEqual(len(portfolios(self.store.read())), 1)

    def test_deleted_default_stays_removed_and_other_account_is_unchanged(self):
        with self.assertRaisesRegex(ValueError, "至少保留"):
            self.store.delete_portfolio("default")
        book = self.store.save_portfolio("成都持仓")["id"]
        self.position(book, 5)
        before = copy.deepcopy(get_portfolio(self.store.read(), book))
        self.store.delete_portfolio("default")
        raw = ConfigStore(self.path).read()
        self.assertEqual(portfolios(raw), [before])
        with self.assertRaisesRegex(ValueError, "已删除"):
            self.position()
        self.assertEqual(get_portfolio(self.store.read(), book), before)
        monitor = PortfolioMonitor(str(self.path))
        monitor._save(monitor.snapshot())
        self.assertIsNone(monitor.snapshot(book)["risk"].get("storage_error"))
        self.assertIn(book, monitor._risk["portfolios"])
        self.store.clear_positions(book)
        with self.assertRaisesRegex(ValueError, "至少保留"):
            self.store.delete_portfolio(book)

    def test_concurrent_portfolio_creation_does_not_lose_accounts(self):
        with ThreadPoolExecutor(max_workers=4) as pool:
            rows = list(pool.map(lambda i: ConfigStore(self.path).save_portfolio("团队" + str(i)), range(12)))
        self.assertEqual(len({r["id"] for r in rows}), 12)
        self.assertEqual(len(portfolios(self.store.read())), 13)

    def test_transient_windows_file_lock_retries_atomic_replace(self):
        busy = PermissionError('File temporarily in use'); busy.winerror = 32
        replace = os.replace
        with patch('quant_news_monitor.config_store.os.replace', side_effect=[busy, DEFAULT], wraps=replace) as mocked, \
                patch('quant_news_monitor.config_store.time.sleep') as sleep:
            self.store.save_portfolio('重试组合')
        self.assertEqual(mocked.call_count, 2)
        sleep.assert_called_once_with(0.05)
        self.assertEqual(len(portfolios(self.store.read())), 2)

    def test_permanent_file_lock_keeps_old_account_and_reports_failure(self):
        before = self.path.read_bytes()
        busy = PermissionError('File remains in use'); busy.winerror = 5
        with patch('quant_news_monitor.config_store.os.replace', side_effect=busy) as mocked, \
                patch('quant_news_monitor.config_store.time.sleep'), self.assertRaises(PermissionError):
            self.store.save_portfolio('不能假装保存成功')
        self.assertEqual(mocked.call_count, 5)
        self.assertEqual(self.path.read_bytes(), before)

    def test_quote_fetch_is_shared_but_risk_crossings_are_not(self):
        self.position()
        book = self.store.save_portfolio("风险组合")["id"]
        self.position(book, 5)
        for identifier, stop in (("default", 50), (book, 100)):
            self.store.set_position_risk(dict(portfolio_id=identifier, market="US", symbol="AAPL", risk_settings={"stop_price":stop, "desktop_notify":False}))
        now = datetime.now(timezone.utc)
        monitor = PortfolioMonitor(str(self.path), now=lambda:now)
        quote = dict(symbol="AAPL", price=90, currency="USD", quote_time=now.isoformat(), status="live")
        with patch("quant_news_monitor.portfolio_monitor._fetch_position_quote", return_value=quote) as fetch, patch("quant_news_monitor.portfolio_monitor._fetch_yahoo_quote", return_value={**quote,"price":7}):
            monitor.refresh()
        self.assertEqual(fetch.call_count, 1)
        self.assertEqual(monitor.snapshot()["risk"]["events"], [])
        events = monitor.snapshot(book)["risk"]["events"]
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["portfolio_id"], book)
        monitor._save(monitor.snapshot())
        self.assertEqual(len(monitor.snapshot(book)["risk"]["events"]), 1)

    def test_http_account_selection_and_research_are_client_local(self):
        self.enterContext(patch("quant_news_monitor.portfolio_research.PortfolioResearch.ensure_analysis", return_value=False))
        self.enterContext(patch("quant_news_monitor.portfolio_research.PortfolioResearch.ensure_company", return_value=False))
        app = AppState(self.path, start_asset_monitor=False)
        server = DashboardServer(("127.0.0.1", 0), app)
        thread = threading.Thread(target=server.serve_forever, daemon=True); thread.start()
        try:
            def request(path, body=None, method=None):
                req = Request(f"http://127.0.0.1:{server.server_port}" + path,
                              data=json.dumps(body).encode() if body is not None else None,
                              method=method, headers={"Content-Type":"application/json"})
                with urlopen(req, timeout=10) as response:
                    return json.load(response)
            self.position()
            self.assertGreaterEqual(server.request_queue_size, 64)
            with ThreadPoolExecutor(max_workers=16) as pool:
                health = list(pool.map(lambda _: request('/api/health'), range(24)))
            self.assertTrue(all(row['status'] == 'ok' for row in health))
            book = request('/api/portfolios', {"name":"团队Alpha"})["id"]
            with patch.object(app, 'dashboard', side_effect=AssertionError('List must not load news analysis')):
                directory = request('/api/portfolios')
            self.assertEqual(len(directory['portfolios']), 2)
            request('/api/portfolio/positions?portfolio_id=' + book,
                    dict(market="US", symbol="AAPL", quantity=7, average_cost=200, currency="USD"))
            first = request('/api/dashboard')
            other = request('/api/dashboard?portfolio_id=' + book)
            self.assertEqual(first["portfolio"]["positions"][0]["quantity"], 2)
            self.assertEqual(other["portfolio"]["positions"][0]["quantity"], 7)
            self.assertEqual(other["portfolio"]["id"], book)
            self.assertEqual(len(other["portfolios"]), 2)
            request('/api/portfolio/account?portfolio_id=' + book, {"cash":15,"base_currency":"USD"})
            self.assertNotIn("cash", self.store.read()["portfolio"])
            request('/api/portfolio/research?portfolio_id=' + book, {"action":"import","data":{"events":[]}})
            self.assertEqual(len(request('/api/portfolio/research?portfolio_id=' + book)["imports"]), 1)
            self.assertEqual(request('/api/portfolio/research')["imports"], [])
            request('/api/portfolio/positions/US/AAPL?portfolio_id=' + book, method='DELETE')
            self.assertEqual(len(request('/api/dashboard')["portfolio"]["positions"]), 1)
            with self.assertRaises(HTTPError) as error:
                request('/api/dashboard?portfolio_id=missing')
            self.assertEqual(error.exception.code, 400)
            request('/api/portfolio/positions', {"confirmed": True}, method='DELETE')
            request('/api/portfolios/default', {"confirmed": True}, method='DELETE')
            self.assertEqual([b['id'] for b in request('/api/portfolios')['portfolios']], [book])
            self.assertEqual(request('/api/dashboard?portfolio_id=' + book)['portfolio']['id'], book)
            with self.assertRaises(HTTPError) as error:
                request('/api/dashboard')
            self.assertEqual(error.exception.code, 400)
        finally:
            server.shutdown(); server.server_close(); thread.join(); app.shutdown()


if __name__ == '__main__':
    unittest.main()
