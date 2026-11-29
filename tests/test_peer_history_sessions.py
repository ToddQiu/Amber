from datetime import datetime, timezone
from unittest.mock import patch

from quant_news_monitor.market_sessions import CalendarUnavailable
from quant_news_monitor.portfolio_research import _verify_history_session_gaps


NOW = datetime(2026, 11, 29, tzinfo=timezone.utc)


def history(*days):
    return {"points": [{"time": day, "close": 10, "adjusted_close": 10} for day in days]}


def test_national_day_closure_is_verified_without_changing_quotes():
    original = history("2026-09-30T01:30:00+00:00", "2026-10-08T01:30:00+00:00")
    result = _verify_history_session_gaps(original, "CN", now=NOW)
    assert result["verified_session_gaps"] == ["2026-09-30/2026-10-08"]
    assert "XSHG" in result["verified_session_gap_source"]
    assert result["points"] == original["points"]
    assert "verified_session_gaps" not in original


def test_missing_trading_day_suspension_or_non_session_is_not_holiday():
    for days in [("2026-09-29", "2026-10-08"),
                 ("2026-09-30", "2026-10-09"),
                 ("2026-09-30", "2026-10-10")]:
        assert _verify_history_session_gaps(history(*days), "CN", now=NOW)["verified_session_gaps"] == []


def test_unclosed_or_future_candle_cannot_verify_gap():
    data = history("2026-09-30", "2026-10-08")
    before_close = datetime(2026, 10, 8, 6, tzinfo=timezone.utc)
    assert _verify_history_session_gaps(data, "CN", now=before_close)["verified_session_gaps"] == []
    assert _verify_history_session_gaps(data, "CN", now=datetime(2026, 10, 1, tzinfo=timezone.utc))["verified_session_gaps"] == []


def test_unknown_calendar_does_not_whitelist_gap_or_keep_imported_claim():
    data = {**history("2026-09-30", "2026-10-08"), "verified_session_gaps": ["2026-09-30/2026-10-08"]}
    with patch("quant_news_monitor.portfolio_research._PERFORMANCE_CALENDAR.session", side_effect=CalendarUnavailable("unknown")):
        assert _verify_history_session_gaps(data, "CN", now=NOW)["verified_session_gaps"] == []
