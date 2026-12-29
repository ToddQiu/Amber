from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import pytest

from quant_news_monitor.portfolio_monitor import _fetch_position_quote, _prefer_newer_trade
from quant_news_monitor.public_quotes import cnbc_us_price


NOW = datetime(2026, 12, 28, 18, 55, tzinfo=timezone.utc)
ROW = dict(symbol="INTC", type="STOCK", currencyCode="USD", countryCode="US",
           last_time=NOW.isoformat(), last="57.42", previous_day_closing="57.07",
           high="57.56", low="55.91", exchange="NASDAQ")


def test_regular_trade_waits_for_small_clock_skew_and_preserves_source_time():
    with patch("quant_news_monitor.portfolio_monitor.utc_now", return_value=NOW), \
            patch("quant_news_monitor.public_quotes.cnbc_quote", return_value=ROW), \
            patch("quant_news_monitor.public_quotes.datetime", wraps=datetime) as clock, \
            patch("quant_news_monitor.public_quotes.time.sleep") as sleep, \
            patch("quant_news_monitor.us_sessions.utc_now", return_value=NOW), \
            patch("quant_news_monitor.portfolio_monitor._fetch_yahoo_quote") as yahoo:
        clock.now.side_effect = [NOW - timedelta(milliseconds=600), NOW]
        quote = _fetch_position_quote("INTC", 3)
    sleep.assert_called_once_with(0.6)
    yahoo.assert_not_called()
    assert quote["status"] == "live" and quote["source"] == "CNBC"
    assert datetime.fromisoformat(quote["quote_time"]) == NOW
    assert quote["day_high"] == 57.56 and quote["day_low"] == 55.91


def test_failed_primary_keeps_yahoo_delay():
    with patch("quant_news_monitor.portfolio_monitor.utc_now", return_value=NOW), \
            patch("quant_news_monitor.public_quotes.cnbc_quote", side_effect=TimeoutError), \
            patch("quant_news_monitor.portfolio_monitor._fetch_yahoo_quote",
                  return_value=dict(status="delayed", market_session="regular", source="Yahoo Finance")):
        assert _fetch_position_quote("INTC", 3)["status"] == "delayed"


def test_newer_trade_retained_only_within_session_and_original_age_limit():
    with patch("quant_news_monitor.public_quotes.cnbc_quote", return_value=ROW):
        old = cnbc_us_price("INTC", 3, now=NOW)
    older = dict(old, quote_time=(NOW - timedelta(seconds=2)).isoformat(), price=57.40)
    retained = _prefer_newer_trade(old, older, NOW + timedelta(seconds=20))
    assert retained["quote_time"] == old["quote_time"] and retained["quote_age_seconds"] == 20
    assert _prefer_newer_trade(old, older, NOW + timedelta(seconds=121)) == older
    changed = dict(older, market_session="post")
    assert _prefer_newer_trade(old, changed, NOW) == changed


@pytest.mark.parametrize("change", [{"symbol": "INTU"}, {"countryCode": "CA"},
                                    {"last_time": (NOW + timedelta(seconds=4)).isoformat()},
                                    {"last_time": (NOW - timedelta(seconds=121)).isoformat()}])
def test_wrong_or_expired_trade_rejected(change):
    with patch("quant_news_monitor.public_quotes.cnbc_quote", return_value={**ROW, **change}), pytest.raises(ValueError):
        cnbc_us_price("INTC", 3, now=NOW)


def test_index_requires_current_session_and_recent_tick():
    row = dict(ROW, symbol=".SOX", type="INDEX")
    with patch("quant_news_monitor.public_quotes.cnbc_quote", return_value=row):
        assert cnbc_us_price("^SOX", 3, now=NOW)["price"] == 57.42
        with pytest.raises(ValueError):
            cnbc_us_price("^SOX", 3, now=NOW + timedelta(seconds=31))
        opening = NOW.replace(hour=14, minute=30)
        row["last_time"] = (opening - timedelta(seconds=1)).isoformat()
        with pytest.raises(ValueError):
            cnbc_us_price("^SOX", 3, now=opening)
