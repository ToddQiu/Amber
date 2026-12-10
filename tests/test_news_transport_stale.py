from __future__ import annotations

import sys
import unittest
import urllib.error
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from quant_news_monitor.news_transport import NewsHttpClient  # noqa: E402


class FakeResponse:
    def __init__(self, payload: bytes, headers=None):
        self._payload = payload
        self.headers = headers or {}

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self, size=-1):
        return self._payload if size in (-1, None) else self._payload[:size]


class FakeClock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


class NewsTransportStaleTests(unittest.TestCase):
    def _client(self, opener, clock):
        return NewsHttpClient(clock=clock, opener=opener, min_host_interval_seconds=0)

    def test_first_failure_without_cache_raises_then_backoff_raises(self):
        clock = FakeClock()

        def failing(request, timeout):
            raise urllib.error.HTTPError(request.full_url, 429, "Too Many Requests", {}, None)

        client = self._client(failing, clock)
        with self.assertRaisesRegex(OSError, "暂不可用"):
            client.fetch("https://news.google.com/rss/search?q=x", timeout=5, ttl=900)
        # Still inside the backoff window and nothing cached: still an error.
        with self.assertRaisesRegex(OSError, "退避中"):
            client.fetch("https://news.google.com/rss/search?q=x", timeout=5, ttl=900)

    def test_cached_payload_is_served_stale_during_backoff(self):
        clock = FakeClock()
        calls = []

        def opener(request, timeout):
            calls.append(request.full_url)
            if len(calls) == 1:
                return FakeResponse(b"<rss>first</rss>")
            raise urllib.error.HTTPError(request.full_url, 429, "Too Many Requests", {}, None)

        client = self._client(opener, clock)
        url = "https://news.google.com/rss/search?q=MP"
        self.assertEqual(client.fetch(url, timeout=5, ttl=900), b"<rss>first</rss>")
        # TTL expired, upstream now 429s: the stale payload is returned.
        clock.now += 901
        self.assertEqual(client.fetch(url, timeout=5, ttl=900), b"<rss>first</rss>")
        self.assertEqual(len(calls), 2)

    def test_cache_hit_within_ttl_makes_no_request(self):
        clock = FakeClock()
        calls = []

        def opener(request, timeout):
            calls.append(request.full_url)
            return FakeResponse(b"<rss>cached</rss>")

        client = self._client(opener, clock)
        url = "https://news.google.com/rss/search?q=MP"
        client.fetch(url, timeout=5, ttl=900)
        clock.now += 60
        self.assertEqual(client.fetch(url, timeout=5, ttl=900), b"<rss>cached</rss>")
        self.assertEqual(len(calls), 1)

    def test_pacing_spaces_request_starts_to_one_host(self):
        import time

        clock = FakeClock()
        calls = []

        def opener(request, timeout):
            calls.append(time.monotonic())
            return FakeResponse(b"<rss>x</rss>")

        client = NewsHttpClient(clock=clock, opener=opener, min_host_interval_seconds=0.05)
        client.fetch("https://news.google.com/rss/search?q=a", timeout=5, ttl=0)
        client.fetch("https://news.google.com/rss/search?q=b", timeout=5, ttl=0)
        self.assertEqual(len(calls), 2)
        self.assertGreaterEqual(calls[1] - calls[0], 0.04)


if __name__ == "__main__":
    unittest.main()
