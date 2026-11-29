"""Timestamped index research using the index's own candles and related news."""
from __future__ import annotations

import copy
import math
import re
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode, urlsplit
from zoneinfo import ZoneInfo

from .asset_monitor import _clamp, _news_direction, _rsi, _trend_signal
from .models import iso_utc, utc_now
from .portfolio_chart import fetch_portfolio_chart, _fetch_backup_chart
from .sources import _fetch_rss, _parse_feed_datetime


HORIZONS = (("15m", "15分钟", 15, .62, .23, .15),
            ("1h", "1小时", 60, .52, .25, .23),
            ("24h", "24小时", 1440, .40, .25, .35))
TERMS = {
    "kospi": ("kospi", "韩国综合", "韩国股市", "코스피"),
    "star50": ("科创50", "科创 50", "star 50", "star50"),
    "sox": ("phlx semiconductor", "semiconductor index", "费城半导体", "費城半導體"),
    "nasdaq": ("nasdaq composite", "纳斯达克综合", "纳指综合", "納斯達克綜合"),
    "dow": ("dow jones", "dow industrial", "道琼斯", "道瓊斯"),
    "sp500": ("s&p 500", "s&p500", "标普500", "标普 500", "標普500"),
    "nasdaq100": ("nasdaq 100", "nasdaq-100", "纳斯达克100", "纳斯达克 100", "纳指100"),
}


def _time(value):
    stamp = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if stamp.tzinfo is None:
        raise ValueError("Missing timezone")
    return stamp.astimezone(timezone.utc)


def _candles(chart, definition, now):
    if not chart or chart.get("symbol") != definition["symbol"]:
        return []
    if chart.get("instrument_type") not in (None, "", "INDEX"):
        return []
    rows = {}
    for row in chart.get("candles", []):
        stamp, close = row.get("timestamp"), row.get("close")
        if (isinstance(stamp, (int, float)) and not isinstance(stamp, bool)
                and isinstance(close, (int, float)) and not isinstance(close, bool)
                and math.isfinite(stamp) and 0 < stamp <= now.timestamp() + 60
                and math.isfinite(close) and close > 0):
            rows[stamp] = {"timestamp": stamp, "close": close}
    return [rows[k] for k in sorted(rows)]


def _news(definition, now, timeout):
    locale = {"hl": "zh-CN", "gl": "CN", "ceid": "CN:zh-Hans"} if definition["market"] == "CN" else {"hl": "en-US", "gl": "US", "ceid": "US:en"}
    url = "https://news.google.com/rss/search?" + urlencode({"q": definition["news_query"] + " when:1d", **locale})
    try:
        raw = _fetch_rss(url, "Google News RSS", timeout, cache_seconds=300)
    except Exception:
        params = {"q": definition["news_query"], "format": "rss", "setlang": "zh-CN" if definition["market"] == "CN" else "en-US"}
        raw = _fetch_rss("https://www.bing.com/news/search?" + urlencode(params), "Bing News RSS", timeout, cache_seconds=300)
    rows, seen = [], set()
    for item in raw:
        title = str(item.get("title") or "")
        text = (title + " " + str(item.get("summary") or "")).casefold()
        if not any(term in text for term in TERMS[definition["id"]]):
            continue
        published = _parse_feed_datetime(item.get("published_at"))
        if not now - timedelta(hours=24) <= published <= now + timedelta(minutes=5):
            continue
        link = str(item.get("url") or "")
        parsed = urlsplit(link)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username or parsed.password:
            continue
        key = re.sub(r"\W+", "", title.casefold().rsplit(" - ", 1)[0])
        if not key or key in seen:
            continue
        seen.add(key)
        score = _news_direction(title.casefold())
        rows.append({"title": title, "url": link, "source": item.get("source") or "Google News",
                     "published_at": iso_utc(published), "score": score})
    return sorted(rows, key=lambda r: r["published_at"], reverse=True)[:40]


def build_index_research(definition, quote, inputs, *, now=None, errors=None):
    now = now or utc_now()
    errors = errors or {}
    zone = ZoneInfo(definition["timezone"])
    closed = quote.get("session_state") in {"closed", "break"}
    try:
        quote_at = _time(quote.get("quote_time"))
        age = (now - quote_at).total_seconds()
    except (TypeError, ValueError):
        quote_at, age = None, float("inf")
    # Recent closing data may support a dated review; an old cache cannot.
    quote_ok = (quote.get("symbol") == definition["symbol"] and quote.get("instrument_type") == "INDEX"
                and quote.get("status") in {"live", "available", "delayed", "closed", "break"}
                and -60 <= age <= (4 * 86400 if closed else 1800))
    intraday = _candles(inputs.get("intraday"), definition, now)
    daily = _candles(inputs.get("daily"), definition, now)
    news = [r for r in inputs.get("news", []) if now - timedelta(hours=24) <= _time(r["published_at"]) <= now + timedelta(minutes=5)]
    weights = [math.exp(-(now - _time(r["published_at"])).total_seconds() / 64800) for r in news]
    news_score = sum(r["score"] * weight for r, weight in zip(news, weights)) / sum(weights) if weights else 0.0
    tone = "偏多" if news_score > .08 else "偏空" if news_score < -.08 else "中性" if news else "暂无样本"
    summary = {"story_count": len(news), "bullish_count": sum(r["score"] > 0 for r in news),
               "bearish_count": sum(r["score"] < 0 for r in news), "channel_count": len({r["source"] for r in news}),
               "tone": tone, "key_events": news[:3], "data_time": max((r["published_at"] for r in news), default=None)}
    summary["text"] = (f"过去24小时收录 {len(news)} 条与{definition['name']}相关的消息，消息面{tone}。" if news else
                       f"过去24小时暂未取得新的可验证{definition['name']}消息，方向研究仅参考指数自身行情。")
    if errors.get("news"):
        summary["text"] = "新闻来源暂不可用，保留仍在24小时窗口内的上次消息。" if news else "新闻来源暂不可用，正在等待重试；暂无可核对样本。"
        summary["tone"] = "待更新"
    rows = []
    for horizon, label, minutes, momentum_weight, trend_weight, news_weight in HORIZONS:
        bars = daily if horizon == "24h" else intraday
        row = {"horizon": horizon, "horizon_label": label, "available": False, "signal": "待确认",
               "up_probability": None, "down_probability": None, "confidence": None, "drivers": [],
               "score_kind": "uncalibrated_research_signal"}
        reason = ""
        if not quote_ok:
            reason = "指数报价尚未就绪或已过期，等待有效行情"
        elif len(bars) < 21:
            reason = "指数自身K线样本不足，正在补充"
        elif datetime.fromtimestamp(bars[-1]["timestamp"], zone).date() != quote_at.astimezone(zone).date():
            reason = "K线与当前报价不属于同一交易日，等待同步"
        elif (horizon != "24h" and abs(quote_at.timestamp() - bars[-1]["timestamp"]) > 600
              and not (closed and isinstance(quote.get("price"), (int, float))
                       and math.isclose(bars[-1]["close"], quote["price"], rel_tol=.001))):
            reason = "分钟线与报价时间不一致，等待同步"
        elif horizon == "15m" and not closed and quote.get("delay_status") == "delayed":
            reason = "延迟行情暂不提供当前15分钟方向，休市后可查看收盘研究"
        if not reason:
            closes = [r["close"] for r in bars]
            if horizon == "24h":
                reference = bars[-2]
            else:
                target = bars[-1]["timestamp"] - minutes * 60
                reference = next((r for r in reversed(bars) if r["timestamp"] <= target), None)
                segment = [r for r in bars if r["timestamp"] >= (reference or {}).get("timestamp", float("inf"))]
                if (not reference or target-reference["timestamp"] > 300
                        or any(b["timestamp"]-a["timestamp"] > 600 for a, b in zip(segment, segment[1:]))):
                    reason = "该周期内有休市或分钟线缺口，暂不生成方向分"
        if reason:
            row["drivers"] = [reason]
        else:
            change = (closes[-1] / reference["close"] - 1) * 100
            trend = _trend_signal(closes)
            technical = .72 * trend + .28 * _clamp((_rsi(closes)-50) / 35, -1, 1)
            scale = {"15m": .25, "1h": .6, "24h": 1.5}[horizon]
            raw = momentum_weight * math.tanh(change / scale) + trend_weight * technical + news_weight * news_score
            up = round(_clamp(50 + 38 * math.tanh(raw * 1.2), 12, 88), 1)
            signal = "偏多" if up >= 58 else "偏空" if up <= 42 else "震荡"
            basis = "休市收盘研究" if closed else "延迟行情研究" if quote.get("delay_status") == "delayed" else "盘中研究"
            if errors.get("daily" if horizon == "24h" else "intraday"):
                basis = "上次行情参考"
            row.update(available=True, up_probability=up, down_probability=round(100-up, 1), signal=signal,
                       confidence=round(min(88, 38 + abs(up-50)*.84 + min(1, len(news)/6)*12), 1),
                       price_return=round(change, 4), quote_time=iso_utc(quote_at), basis_note=basis,
                       data_time=iso_utc(datetime.fromtimestamp(bars[-1]["timestamp"], timezone.utc)),
                       source=inputs.get("daily" if horizon == "24h" else "intraday", {}).get("source"),
                       drivers=[f"{'较前一交易日' if horizon == '24h' else '区间动量'} {change:+.2f}%",
                                "趋势向上" if trend > .12 else "趋势向下" if trend < -.12 else "趋势平稳",
                                f"新闻{tone} ({len(news)})"])
        rows.append(row)
    long = rows[-1]
    forecast = {"available": long["available"], "signal": long["signal"], "basis_note": long.get("basis_note", ""),
                "text": (f"未来24小时方向研究{long['signal']}：多向 {long['up_probability']:.1f} 点，空向 {long['down_probability']:.1f} 点。" +
                         ("休市期间依据最近收盘行情及当前新闻，开盘后自动更新。" if closed else "随行情与新闻更新。")) if long["available"] else "；".join(long["drivers"])}
    chart_time = intraday[-1]["timestamp"] if intraday else daily[-1]["timestamp"] if daily else None
    return {"symbol": definition["symbol"], "generated_at": inputs.get("checked_at"), "quote_time": iso_utc(quote_at) if quote_at else None,
            "market_data_time": iso_utc(datetime.fromtimestamp(chart_time, timezone.utc)) if chart_time else None,
            "closed_reference": closed, "probabilities": rows, "news_summary": summary, "forecast": forecast,
            "errors": errors, "method": "指数自身动量、趋势与相关消息形成0—100方向研究分；不是上涨概率。24小时项以相邻交易日日线为动量依据。"}


def collect_index_inputs(definition, previous=None, *, now=None, timeout=6):
    """Background only. Keep independently usable inputs on a source failure."""
    now = now or utc_now()
    inputs, errors = copy.deepcopy(previous or {}), {}
    for key, mode, period in (("intraday", "intraday", "1d"), ("daily", "daily", "3m")):
        try:
            chart = fetch_portfolio_chart(definition["market"], definition["symbol"], period, mode=mode, timeout_seconds=timeout)
            # Yahoo's STAR50 daily response can be a single current bar despite a
            # three-month request. Use the existing exact-code mainland source.
            if definition["id"] == "star50" and mode == "daily" and len(_candles(chart, definition, now)) < 21:
                chart = _fetch_backup_chart("CN", definition["symbol"], period, mode, timeout)
                # The backup validates secid 1.000688 and returns the raw code.
                if chart.get("symbol") == "000688":
                    chart.update(symbol=definition["symbol"], instrument_type="INDEX", unit="points", currency=None)
            if not _candles(chart, definition, now):
                raise ValueError("指数K线身份或内容不符")
            if len(_candles(chart, definition, now)) < 21:
                raise ValueError("指数K线历史不足21个样本")
            inputs[key] = {k: chart.get(k) for k in ("symbol", "instrument_type", "candles", "source", "source_url")}
        except Exception as exc:
            errors[key] = f"{type(exc).__name__}: {exc}"[:240]
    try:
        inputs["news"] = _news(definition, now, timeout)
    except Exception as exc:
        errors["news"] = f"{type(exc).__name__}: {exc}"[:240]
    inputs["checked_at"] = iso_utc(now)
    return inputs, errors
