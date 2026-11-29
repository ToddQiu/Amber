from datetime import datetime, timedelta, timezone
import math
import threading
from unittest.mock import patch

import unittest

from quant_news_monitor import market_mood as mood
from quant_news_monitor.market_sessions import Session
from quant_news_monitor.public_quotes import parse_tencent, tencent_code


NOW = datetime(2026, 11, 20, 2, 30, tzinfo=timezone.utc)


class Calendar:
    def session(self, market, day):
        return Session(market, NOW.date(), NOW - timedelta(hours=1), NOW + timedelta(hours=4), "test")

    def last_completed(self, market, now):
        return Session(market, NOW.date(), NOW - timedelta(hours=6), NOW - timedelta(hours=1), "test")


def quote(change=0, **values):
    return {"price": 100 + change, "previous_close": 100, "quote_time": NOW.isoformat(),
            "delay_seconds": 0, **values}


def test_equal_weights_and_formula():
    result = mood.calculate({m: quote(2) for m, _, _ in mood.BENCHMARKS}, NOW, Calendar())
    assert result["score"] == round(50 + 50 * math.tanh(1), 1)
    assert result["coverage"] == 4
    assert all(c["weight"] == 25 for c in result["components"])
    assert mood.calculate({m: quote(0) for m, _, _ in mood.BENCHMARKS}, NOW, Calendar())["score"] == 50


def test_intraday_range_and_invalid_range_fallback():
    rows = {"CN": quote(0, day_high=100, day_low=98), "HK": quote()}
    result = mood.calculate(rows, NOW, Calendar())
    assert result["score"] == 57.5
    assert result["components"][0]["score"] == 65
    rows["CN"]["day_high"] = 99
    assert mood.calculate(rows, NOW, Calendar())["score"] == 50


def test_missing_delayed_and_stale_never_count_as_neutral():
    for invalid in [quote(1, price=float('nan')), quote(1, previous_close=0),
        quote(1, quote_time=(NOW + timedelta(minutes=2)).isoformat()),
        quote(1, quote_time=(NOW - timedelta(minutes=3)).isoformat()),
        quote(1, delay_seconds=600), quote(1, error=True)]:
        result = mood.calculate({"CN": invalid, "HK": quote(2), "KR": quote(2)}, NOW, Calendar())
        assert result["coverage"] == 2
        assert result["score"] == round(50 + 50 * math.tanh(1), 1)
        assert [c["weight"] for c in result["components"]] == [0, 50, 0, 50]
    assert mood.calculate({"HK": quote()}, NOW, Calendar())["score"] is None


def test_closed_quotes_must_belong_to_last_session():
    with patch.object(Calendar, "session", return_value=None):
        row = quote(1, quote_time=(NOW - timedelta(hours=1)).isoformat())
        result = mood.calculate({"CN": row, "HK": row}, NOW, Calendar())
        assert result["basis"] == "收盘参考" and result["coverage"] == 2
        row["quote_time"] = (NOW - timedelta(days=1)).isoformat()
        assert mood.calculate({"CN": row}, NOW, Calendar())["coverage"] == 0


def test_proxy_expires_and_keeps_its_identity():
    row = quote(2, symbol="NQ.CFD", proxy=True)
    with patch.object(mood, "evaluate_reference", return_value={"active": True}):
        result = mood.calculate({"CN": quote(), "US": row}, NOW, Calendar())
        assert result["components"][2]["name"] == "纳指CFD"
        assert result["components"][2]["status"] == "实时参考"
    with patch.object(mood, "evaluate_reference", return_value={"active": False}):
        assert mood.calculate({"US": row}, NOW, Calendar())["coverage"] == 0


def test_one_refresh_shared_across_concurrent_readers():
    monitor = mood.MarketMood()
    started, release = threading.Event(), threading.Event()
    def fetch(*_):
        started.set()
        assert release.wait(3)
        return quote()
    with patch.object(mood, "_quote", side_effect=fetch) as provider, patch.object(mood, "closed_since", return_value=None):
        monitor.snapshot()
        assert started.wait(2)
        for _ in range(20):
            assert monitor.snapshot()["refreshing"]
        assert provider.call_count <= 4
        release.set()
        # Join only this test's refresh via the lock-protected pending state.
        import time
        end = time.monotonic() + 3
        while monitor.pending and time.monotonic() < end:
            time.sleep(.01)
        assert not monitor.pending and provider.call_count == 4
        monitor.snapshot()
        assert provider.call_count == 4


def test_hsi_parser_validates_exact_provider_identity():
    assert tencent_code("HK", "^HSI") == "hkHSI"
    parts = [""] * 47
    for key, value in {1:"恒生指数",2:"HSI",3:"20000",4:"19900",30:"2026/11/20 16:10:00"}.items():
        parts[key] = value
    raw = 'v_r_hkHSI="' + '~'.join(parts) + '";'
    result = parse_tencent(raw, "HK", "^HSI", realtime=True)
    assert result["symbol"] == "^HSI" and result["price"] == 20000
    with unittest.TestCase().assertRaisesRegex(ValueError, "主体"):
        parse_tencent(raw.replace('~HSI~', '~HSTECH~'), "HK", "^HSI", realtime=True)


def load_tests(loader, tests, pattern):
    return unittest.TestSuite(unittest.FunctionTestCase(value) for name, value in globals().items() if name.startswith("test_"))
