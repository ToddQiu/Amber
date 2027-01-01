import json
import os
import tempfile
import threading
import unittest
from http.client import HTTPConnection
from pathlib import Path
from unittest.mock import patch

from quant_news_monitor.desktop_release import desktop_release_metadata
from quant_news_monitor.hosted import HostedServer, HostedState


class DesktopReleaseApiTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        config = {
            "auto_monitor_enabled": False,
            "news_translation_enabled": False,
            "fundamentals_enabled": False,
            "analysis": {"mode": "rules"},
            "storage": {"database": "data/monitor.db", "alerts": "data/alerts.jsonl"},
            "sources": {"google_news_rss": False, "yahoo_finance_rss": False, "bing_news_rss": False, "inbox": "data/inbox.jsonl", "rss_feeds": []},
            "portfolio": {"positions": [], "principal_cny": 0},
            "watchlist": [],
        }
        template = root / "template.json"
        template.write_text(json.dumps(config), encoding="utf-8")
        cfg = root / "owner" / "config.json"
        cfg.parent.mkdir(parents=True)
        cfg.write_text(json.dumps(config), encoding="utf-8")
        self.state = HostedState(cfg, start_asset_monitor=False)
        self.server = HostedServer(("127.0.0.1", 0), self.state, "https://stock.example.com", "secret-host-key-1234", template=template)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.state.shutdown)
        self.addCleanup(self.thread.join, 3)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def _get(self, path: str):
        conn = HTTPConnection("127.0.0.1", self.server.server_port, timeout=10)
        try:
            conn.request("GET", path, headers={"Host": "stock.example.com"})
            resp = conn.getresponse()
            return resp.status, dict(resp.getheaders()), resp.read()
        finally:
            conn.close()

    def test_release_endpoint_and_login_download_link(self):
        status, headers, body = self._get("/api/desktop/release")
        self.assertEqual(status, 200)
        self.assertEqual(headers.get("Cache-Control"), "no-store")
        payload = json.loads(body)
        self.assertEqual(payload["version"], "1.2.0")
        self.assertEqual(payload["filename"], "Amber-Setup-1.2.0-x64.exe")
        self.assertEqual(payload["download_url"], "https://stock.example.com/downloads/Amber-Setup-1.2.0-x64.exe")
        self.assertFalse(payload["signed"])

        conn = HTTPConnection("127.0.0.1", self.server.server_port, timeout=10)
        try:
            conn.request("POST", "/api/desktop/release", body=b"{}", headers={"Host": "stock.example.com", "Origin": "https://stock.example.com"})
            post_status = conn.getresponse().status
        finally:
            conn.close()
        self.assertNotEqual(post_status, 200)

        login_status, _, login_body = self._get("/account/login")
        self.assertEqual(login_status, 200)
        self.assertIn(b"/downloads/Amber-Setup-1.2.0-x64.exe", login_body)
        self.assertIn(b"v1.2.0", login_body)

    def test_release_file_env_override_applies_to_api_and_views(self):
        override = Path(self.tmp.name) / "release.json"
        digest = "a" * 64
        override.write_text(json.dumps({
            "version": "1.2.9",
            "filename": "STock-Setup-1.2.9-x64.exe",
            "download_path": "/downloads/STock-Setup-1.2.9-x64.exe",
            "sha256": digest,
            "bytes": 123456,
            "signed": True,
        }), encoding="utf-8")
        with patch.dict(os.environ, {"STOCK_DESKTOP_RELEASE_FILE": str(override)}):
            meta = desktop_release_metadata("https://stock.example.com")
            self.assertEqual(meta["version"], "1.2.9")
            self.assertEqual(meta["sha256"], digest)
            self.assertTrue(meta["signed"])
            status, _, body = self._get("/api/desktop/release")
            self.assertEqual(status, 200)
            self.assertEqual(json.loads(body)["version"], "1.2.9")
            _, _, login_body = self._get("/account/login")
            self.assertIn(b"/downloads/STock-Setup-1.2.9-x64.exe", login_body)
