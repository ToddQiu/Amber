import json
import threading
import unittest
from http.server import ThreadingHTTPServer
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from quant_news_monitor.mini_gateway import Gateway, GatewayError, GatewayHandler, project


class GatewayTests(unittest.TestCase):
    def setUp(self):
        self.now = 100.0
        self.calls = []
        self.owner = "owner_openid_only"
        self.identity = {"openid": self.owner, "session_key": "must_not_escape"}
        self.raw = {"generated_at": "2026-10-08T03:00:00Z", "settings": {"token": "secret"},
                    "stats": {"news_count": 0}, "news": [], "portfolio": {"positions": []}}

        def reader(url, **kwargs):
            self.calls.append((url, kwargs))
            return self.identity if url.startswith("https://api.weixin.qq.com/") else self.raw

        self.gateway = Gateway(appid="wx0123456789abcdef", secret="server_only_secret", owner=self.owner,
                               reader=reader, clock=lambda: self.now)

    def login(self):
        return "Bearer " + self.gateway.login("temporary_code_123")["token"]

    def test_closed_until_configured_and_owner_only(self):
        with self.assertRaises(GatewayError) as error:
            Gateway().login("temporary_code_123")
        self.assertEqual(error.exception.status, 503)
        self.identity = {"openid": "stranger_openid"}
        with self.assertRaises(GatewayError) as error:
            self.login()
        self.assertEqual(error.exception.status, 403)
        self.assertFalse(self.gateway.sessions)

    def test_token_hashed_expiry_and_logout(self):
        header = self.login()
        self.assertNotIn(header[7:], self.gateway.sessions)
        self.gateway.authorize(header)
        self.now += 3600
        with self.assertRaises(GatewayError):
            self.gateway.authorize(header)
        header = self.login()
        self.gateway.logout(header)
        with self.assertRaises(GatewayError):
            self.gateway.authorize(header)

    def test_login_rate_limit_and_safe_provider_error(self):
        for _ in range(20):
            self.login()
        with self.assertRaises(GatewayError) as error:
            self.login()
        self.assertEqual(error.exception.status, 429)
        self.now += 61
        self.gateway.reader = lambda *args, **kwargs: (_ for _ in ()).throw(OSError("AppSecret=leak"))
        with self.assertRaises(GatewayError) as error:
            self.login()
        self.assertNotIn("leak", str(error.exception))

    def test_source_cache_and_no_fake_freshness_on_error(self):
        first = self.gateway.snapshot("overview")
        self.gateway.snapshot("portfolio")
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(first["data_as_of"], self.raw["generated_at"])
        self.assertNotIn("secret", json.dumps(first))
        self.now += 16
        self.gateway.reader = lambda *args, **kwargs: (_ for _ in ()).throw(OSError("private-path"))
        with self.assertRaises(GatewayError) as error:
            self.gateway.snapshot("overview")
        self.assertEqual(error.exception.status, 502)
        self.assertNotIn("private-path", str(error.exception))

    def test_nested_allowlists_finite_zero_and_links(self):
        raw = {"portfolio": {"summary": {"total_market_value_cny": 0, "principal_cny": float("nan"), "secret": "leak"},
                 "positions": [{"symbol": "MS", "price": 0, "quantity": True, "secret": "leak"}]} }
        result = project("portfolio", raw)
        self.assertEqual(result["summary"]["total_market_value_cny"], 0)
        self.assertIsNone(result["summary"]["principal_cny"])
        self.assertIsNone(result["positions"][0]["quantity"])
        self.assertNotIn("leak", json.dumps(result))
        raw = {"news": [{"title": "original", "title_zh": "中文标题", "url": "javascript:alert(1)", "score": 0.84}]}
        result = project("overview", raw)["news"][0]
        self.assertEqual(result["title"], "中文标题")
        self.assertEqual(result["url"], "")
        self.assertNotIn("score", result)

    def test_research_preserves_conditions_evidence_and_data_time(self):
        raw = {"items": [{"name": "研究", "data_as_of": "2026-10-07", "scenarios": {
                "bullish": {"conditions": "利润率改善", "invalidation": "利润率恶化", "secret": "leak"}},
                "evidence": [{"url": "https://example.com/article", "role": "counter", "excerpt": "反证"}]}], "total": 51, "offset": 0}
        result = project("research", raw)
        self.assertEqual(result["total"], 51)
        self.assertEqual(result["items"][0]["scenarios"]["bullish"]["conditions"], "利润率改善")
        self.assertEqual(result["items"][0]["evidence"][0]["role"], "counter")
        self.assertNotIn("secret", json.dumps(result))

    def test_upstream_must_be_loopback_and_fixed(self):
        for url in ("https://example.com", "http://localhost:8765", "http://127.0.0.1:8765/api", "http://u:p@127.0.0.1:8765", "http://127.0.0.1:8765?url=x"):
            with self.subTest(url=url), self.assertRaises(ValueError):
                Gateway(upstream=url)
        with self.assertRaises(GatewayError):
            self.gateway.snapshot("settings")

    def test_long_research_conditions_are_preserved_not_silently_shortened(self):
        condition = "成立条件" * 1000
        raw = {"items": [{"scenarios": {"bullish": {"conditions": condition}}, "facts": condition}]}
        result = project("research", raw)["items"][0]
        self.assertEqual(result["facts"], condition)
        self.assertEqual(result["scenarios"]["bullish"]["conditions"], condition)

    def test_oversized_mobile_payload_fails_closed(self):
        self.raw = {"items": [{"facts": "长" * 10000, "scenarios": {}}] * 50}
        with self.assertRaises(GatewayError) as error:
            self.gateway.snapshot("research")
        self.assertEqual(error.exception.status, 503)
        self.assertIn("完整记录", str(error.exception))

    def test_http_auth_no_mutation_and_no_store(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), GatewayHandler)
        server.gateway = self.gateway
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        base = f"http://127.0.0.1:{server.server_port}/mini/v1/"
        try:
            with self.assertRaises(HTTPError) as error:
                urlopen(base + "portfolio", timeout=3)
            self.assertEqual(error.exception.code, 401)
            error.exception.close()
            header = self.login()
            with urlopen(Request(base + "overview", headers={"Authorization": header}), timeout=3) as response:
                self.assertEqual(response.headers["Cache-Control"], "no-store")
                self.assertNotIn("Access-Control-Allow-Origin", response.headers)
                self.assertTrue(json.load(response)["read_only"])
            with self.assertRaises(HTTPError) as error:
                urlopen(Request(base + "portfolio", method="POST", data=b"{}", headers={"Authorization": header}), timeout=3)
            self.assertEqual(error.exception.code, 405)
            error.exception.close()
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=3)


if __name__ == "__main__":
    unittest.main()
