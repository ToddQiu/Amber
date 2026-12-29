from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from quant_news_monitor.briefing_narrative_review import build_narrative_review
from quant_news_monitor.market_sessions import Session


CN = ZoneInfo("Asia/Shanghai")
TARGET = "CN:600519.SS"


class Calendar:
    def session(self, market, day):
        if day.weekday() >= 5:
            return None
        return Session(market, day, datetime.combine(day, time(9, 30), CN),
                       datetime.combine(day, time(15), CN), "fixture")

    def next(self, market, day):
        day += timedelta(days=1)
        while self.session(market, day) is None:
            day += timedelta(days=1)
        return self.session(market, day)

    def previous(self, market, day):
        day -= timedelta(days=1)
        while self.session(market, day) is None:
            day -= timedelta(days=1)
        return self.session(market, day)

    def last_completed(self, market, cutoff):
        day = cutoff.astimezone(CN).date()
        value = self.session(market, day)
        return value if value and value.close <= cutoff else self.previous(market, day)


def quote(day, price, *, status="ready"):
    return {"market": "CN", "symbol": "600519.SS", "name": "贵州茅台", "close": price,
            "status": status, "session_date": day, "as_of": day + "T15:00:00+08:00",
            "source": "行情", "source_url": "https://example.com/quotes", "currency": "CNY"}


def report(day, hour="08:30", *, kind="morning", quotes=(), hypotheses=()):
    stamp = f"{day}T{hour}:00+08:00"
    return {"market": "GLOBAL", "kind": kind, "session_date": day, "generated_at": stamp,
            "window": {"end": stamp}, "quotes": list(quotes),
            "narrative": {"hypotheses": list(hypotheses)}}


def origin(hour="08:30"):
    return report("2026-11-11", hour, quotes=[quote("2026-11-10", 100)], hypotheses=[
        {"event": "公司公布销量数据", "sector": "白酒", "target": TARGET, "signal": "bullish",
         "impact": "关注销量改善能否持续", "validation": "后续公告与价格表现", "refs": []}
    ])


def prices(market, symbol, period, *, mode, timeout_seconds):
    assert market == "CN" and symbol == "600519.SS"
    if mode == "intraday":
        return {"symbol": symbol, "currency": "CNY", "interval": "1m", "source": "分钟线",
                "source_url": "https://example.com/intraday", "candles": [
                    {"datetime": "2026-11-11T10:29:00+08:00", "close": 103, "session": "regular"},
                    {"datetime": "2026-11-11T10:31:00+08:00", "close": 500, "session": "regular"},
                ]}
    return {"symbol": symbol, "currency": "CNY", "source": "日线",
            "source_url": "https://example.com/daily", "source_quote_at": "2026-11-17T15:00:00+08:00",
            "candles": [{"date": "2026-11-11", "close": 104}, {"date": "2026-11-16", "close": 97},
                        {"date": "2026-11-17", "close": 96}]}


def test_removed_position_is_not_reintroduced_by_a_previous_report():
    first = origin()
    first["focus"] = [{"market": "CN", "symbol": "600519.SS", "role": "holding"}]
    first["narrative_review"] = build_narrative_review(first, [], calendar=Calendar())
    assert first["narrative_review"]["tracking"]
    current = report("2026-11-11", "18:00", kind="close")
    current["focus"] = [{"market": "US", "symbol": "GS", "role": "holding"}]
    review = build_narrative_review(current, [first], calendar=Calendar(), chart_fetcher=prices)
    assert review["items"] == []
    assert first["narrative_review"]["tracking"][0]["target"] == TARGET


def test_next_report_and_fifth_session_use_frozen_baseline_and_independent_cutoffs():
    first = origin()
    first["narrative_review"] = build_narrative_review(first, [], calendar=Calendar())
    assert first["narrative_review"]["tracking"][0]["baseline"]["price"] == 100

    evening = report("2026-11-11", "18:00", kind="close", quotes=[quote("2026-11-11", 104)])
    evening["narrative_review"] = build_narrative_review(evening, [first], calendar=Calendar(), chart_fetcher=prices)
    early = evening["narrative_review"]["items"][0]
    assert (early["intraday"]["status"], early["intraday"]["change_pct"]) == ("aligned", 3.0)
    assert (early["next_day"]["status"], early["next_day"]["change_pct"]) == ("aligned", 4.0)
    assert early["week"]["status"] == "pending"

    def daily_only(*args, **kwargs):
        assert kwargs["mode"] == "daily"
        return prices(*args, **kwargs)

    following = report("2026-11-12", quotes=[quote("2026-11-11", 104)])
    following["narrative_review"] = build_narrative_review(following, [first, evening], calendar=Calendar(), chart_fetcher=daily_only)
    assert following["narrative_review"]["items"][0]["intraday"] == early["intraday"]
    week = report("2026-11-17", "18:00", kind="close")
    assessed = build_narrative_review(week, [first, evening, following], calendar=Calendar(), chart_fetcher=daily_only)["items"][0]
    assert assessed["week"]["session_date"] == "2026-11-17"
    assert (assessed["week"]["status"], assessed["week"]["change_pct"]) == ("opposed", -4.0)
    assert assessed["pricing"]["status"] == "unverified"


def test_late_generation_cannot_use_same_session_and_future_baseline_is_rejected():
    first = origin("10:00")
    first["quotes"].append(quote("2026-11-11", 900))
    evening = report("2026-11-11", "18:00", kind="close", quotes=[quote("2026-11-11", 104)])
    result = build_narrative_review(evening, [first], calendar=Calendar(), chart_fetcher=prices)["items"][0]
    assert result["intraday"]["session_date"] == "2026-11-12"
    assert result["intraday"]["status"] == "pending"
    assert result["baseline"] is None


def test_clearly_label_missing_source_without_replacing_it_with_another_day():
    first = origin()
    current = report("2026-11-12", quotes=[quote("2026-11-10", 100)])
    result = build_narrative_review(current, [first], calendar=Calendar(),
                                    chart_fetcher=lambda *_a, **_k: {"candles": []})["items"][0]
    assert result["next_day"]["status"] == "unavailable"
    assert result["next_day"]["session_date"] == "2026-11-11"
    assert result["next_day"]["change_pct"] is None


def test_legacy_news_tag_does_not_create_a_past_directional_prediction():
    first = origin()
    event = {"market": "CN", "symbol": "600519.SS", "url": "https://example.com/event"}
    first["narrative"] = {
        "reasoning": [{"supporting_refs": ["N1"], "validation": "复核价格和后续公告"}],
        "evidence": [{**event, "kind": "news", "id": "N1", "label": "来源报道：销量数据"}],
    }
    first["news"] = [{**event, "signal": "bullish"}]
    current = report("2026-11-12", quotes=[quote("2026-11-11", 104)])
    item = build_narrative_review(current, [first], calendar=Calendar(), chart_fetcher=prices)["items"][0]
    assert item["signal"] == "unrecorded"
    assert item["next_day"]["status"] == "observed"


def test_followup_shows_only_new_same_target_attributed_evidence():
    first = origin()
    event_url = "https://example.com/event"
    first["narrative"]["hypotheses"][0]["refs"] = ["N1"]
    first["narrative"]["evidence"] = [{"id": "N1", "kind": "news", "url": event_url}]
    first["news"] = [{"url": event_url, "event_key": "original"}]
    current = report("2026-11-12", quotes=[quote("2026-11-11", 104)])
    new = {"market": "CN", "symbol": "600519.SS", "event_type": "guidance",
           "title": "公司更新全年销量指引", "event_key": "guidance", "source": "公司公告",
           "published_at": "2026-11-11T16:00:00+08:00", "discovered_at": "2026-11-11T16:05:00+08:00",
           "url": "https://example.com/guidance"}
    current["news"] = [
        {**new, "event_key": "original", "url": "https://example.com/reprint", "title": "原新闻转载"},
        {**new, "event_key": "other-target", "url": "https://example.com/other-target", "symbol": "601169.SS"},
        {**new, "event_key": "after-cutoff", "url": "https://example.com/after", "discovered_at": "2026-11-12T09:00:00+08:00"},
        new,
        {**new, "event_key": "noise", "url": "https://example.com/noise", "event_type": "other"},
    ]
    item = build_narrative_review(current, [first], calendar=Calendar(), chart_fetcher=prices)["items"][0]
    assert item["followup"] == [
        {"title": new["title"], "as_of": "2026-11-11T08:00:00+00:00", "source": "公司公告", "url": new["url"]}
    ]


def test_benchmark_uses_frozen_same_market_closes_and_preserves_published_comparison():
    def benchmark(day, price):
        return {**quote(day, price), "symbol": "000001.SS", "name": "上证指数", "role": "index"}

    first = origin()
    first["quotes"].append(benchmark("2026-11-10", 100))
    evening = report("2026-11-11", "18:00", kind="close",
                     quotes=[quote("2026-11-11", 104), benchmark("2026-11-11", 107)])
    evening["narrative_review"] = build_narrative_review(evening, [first], calendar=Calendar(), chart_fetcher=prices)
    item = evening["narrative_review"]["items"][0]
    assert item["next_day"]["relative_change_pct"] == -3.0
    assert item["next_day"]["benchmark_change_pct"] == 7.0
    assert item["next_day"]["benchmark_name"] == "上证指数"
    assert "绝对和相对方向相反" in item["pricing"]["reason"]
    assert "relative_change_pct" not in item["intraday"]

    week = report("2026-11-17", "18:00", kind="close",
                  quotes=[quote("2026-11-17", 96), benchmark("2026-11-16", 80), benchmark("2026-11-17", 95)])
    item = build_narrative_review(week, [first, evening], calendar=Calendar())["items"][0]
    assert item["next_day"]["relative_change_pct"] == -3.0
    assert item["week"]["relative_change_pct"] == 1.0
    assert item["pricing"]["status"] == "unverified"
