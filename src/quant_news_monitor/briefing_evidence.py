"""Rules for selecting, freezing and reviewing market evidence across briefings."""
from __future__ import annotations

import math
import re
from datetime import timezone

from .evidence_scope import direction_allowed, evidence_time as _time, public_link as _link, target_key
from .market_sessions import MARKETS
from .portfolio_book import all_positions


INDEXES = {
    "CN": [("000001.SS", "上证指数"), ("000300.SS", "沪深300")],
    "HK": [("^HSI", "恒生指数")],
    "US": [("^GSPC", "标普500"), ("^IXIC", "纳斯达克综合")],
    "KR": [("^KS11", "韩国综合指数")],
}
MAX_QUOTES = 64
MAX_NEWS = 200


def _iso(value):
    return value.astimezone(timezone.utc).isoformat()


def _number(value):
    if isinstance(value, bool):
        return None
    try:
        value = float(value)
        return value if math.isfinite(value) else None
    except (ValueError, TypeError, OverflowError):
        return None


def data_gaps(report, *, errors=()):
    """Describe frozen data gaps, including older reports without a gap list."""
    gaps = []
    sources = report.get("sources") or []
    for row in sources:
        if row.get("status") not in {"partial", "unavailable", "failed"} or row.get("kind") == "analysis" or row.get("name") in {
                "叙事研判", "综合叙事研判", "证券/指数收盘"}:
            continue
        reason = row.get("note") or "来源未返回可用数据"
        if reason == "OSError":
            reason = "来源请求失败，旧版报告未保存具体网络错误"
        if row.get("name") == "美股分时行情与业绩公告":
            reason = "；".join(s["summary"] for s in report.get("us_update", []) if s.get("summary")) or reason
        gaps.append({"item": row["name"], "reason": reason})
    for quote in report.get("quotes") or []:
        if quote.get("status") != "ready":
            gaps.append({"item": f"{quote.get('name') or quote.get('symbol')} · {quote.get('session_date') or '收盘行情'}",
                         "reason": quote.get("reason") or "未取得有效收盘数据"})
    snapshot = report.get("cutoff_quotes") or {}
    rows = snapshot.get("rows") or []
    has_oil_reference = any("WTI" in str(row.get("title")) and row.get("price") is not None for row in rows)
    for row in rows:
        if row.get("price") is None and not (has_oil_reference and row.get("symbol") == "OIL"):
            gaps.append({"item": f"{row.get('title') or row.get('symbol')} · 截稿报价",
                         "reason": row.get("reason") or "截稿前没有通过时间与来源校验的报价"})
    if snapshot.get("error"):
        gaps.append({"item": "截稿时行情", "reason": snapshot["error"]})
    for market in report.get("markets") or []:
        if not market.get("news_count") and not any(s.get("market") == market.get("market") and s.get("status") != "ready" for s in sources):
            gaps.append({"item": f"{market['name']}市场新闻", "reason": "本期窗口内没有纳入有效报道"})
    gaps.extend({"item": "报告输入", "reason": reason} for reason in dict.fromkeys(errors))
    return gaps


def relevant_targets(raw):
    """All portfolios plus the explicit whitelist; ordinary watches alone do not schedule."""
    result = {}
    for role, rows in (("holding", all_positions(raw)), ("whitelist", raw.get("stock_whitelist", []))):
        for row in rows:
            market, symbol = str(row.get("market", "")).upper(), str(row.get("symbol", "")).upper()
            if market not in MARKETS or not symbol:
                continue
            key = target_key(row) or (market, symbol)
            if key not in result:
                result[key] = {"market": market, "symbol": symbol, "name": str(row.get("name") or symbol), "role": role}
                if sector := row.get("sector") or (row.get("plan") or {}).get("sector"):
                    result[key]["sector"] = str(sector)[:80]
            elif role == "whitelist":
                result[key]["in_whitelist"] = True
    return list(result.values())


def verified_events(context, markets, start, cutoff):
    """Freeze the event centre's checks before shortening rows for the report."""
    from .movement_assessment import reverse_verifications

    events = []
    for row in context.get("events") or []:
        detected = _time(row.get("detected_at"))
        if row.get("market") not in markets or not detected or not start < detected <= cutoff:
            continue
        # The narrative also quotes the scanner's own explanation and link.
        # Keep the observation but omit unverified or out-of-window attribution.
        if row.get("evidence_url") or row.get("evidence_title"):
            published = _time(row.get("evidence_published_at"))
            if not published or not start < published <= cutoff:
                row = {k: v for k, v in row.items() if not k.startswith(("evidence_", "reason_"))}
        events.append(row)
        if len(events) == 100:
            break
    if not events:
        return [], []
    # The display archive is capped and drops analysis metadata. Use the
    # original news flow, including counterevidence outside its first page.
    news = [row if row.get("analyzed_at") else dict(row, direction_eligible=False)
            for row in context.get("news") or [] if row.get("market") in markets
            and (published := _time(row.get("published_at"))) and start < published <= cutoff
            and (discovered := _time(row.get("discovered_at"))) and discovered <= cutoff]
    return events, reverse_verifications(events, news, cutoff=cutoff)


def _preliminary_news(row):
    from .briefing_narrative import _TRANSMISSION
    title, symbol = row.get("title") or "", row.get("symbol") or ""
    excerpt = " ".join(str(row.get("excerpt") or "").split())
    event = row.get("event_type")
    if event == "earnings":
        measure = next((part for part in re.split(r"(?<=[。；;])|(?<=\.)\s+(?=[A-Z])", excerpt)
                        if len(part) <= 220 and re.search(r"\d", part) and re.search(
                            r"\b(?:net (?:income|loss)|revenue|earnings per share|diluted EPS)\b|营业收入|净利润",
                            part, re.I)), "")
        fact = f"公告摘要提到“{measure.strip()}”。" if measure else ""
        return f"{symbol or '公司'}披露业绩。{fact}先比较本期盈利与此前指引，再看下一交易时段是否重新定价。"
    if event in _TRANSMISSION and event != "other":
        _, mechanism, check = _TRANSMISSION[event]
        return f"{mechanism}观察{check}。"
    if not symbol:
        if re.search(r"Federal Reserve|央行|美联储|美聯儲", title, re.I):
            return "先按货币政策背景观察。后续核对央行原文，以及消息发布后的利率变化，再判断估值影响。"
        if re.search(r"人才培养|培养模式|培养.{0,12}人才|校企合作", title):
            return "初步影响在中长期人才供给。只有出现具体企业、项目投入或订单，才有依据上调相关公司的盈利预期。"
        if excerpt and excerpt.casefold() not in title.casefold() and title.casefold() not in excerpt.casefold():
            return f"市场背景，尚未明确受影响的标的。来源摘要：{excerpt[:180]}"
        return "市场背景报道。尚未识别直接受影响的上市公司，暂不计入标的方向评分。"
    return f"暂列为 {symbol} 的跟踪线索。核对原文所涉业务和影响规模，再与披露后的价格表现对照。"


def select_news(rows, market, start, cutoff, targets, *, include_overseas=False, limit=MAX_NEWS):
    """Only inputs known by cutoff may influence a frozen briefing."""
    keys = {key for row in targets if (key := target_key(row))}
    selected, seen = [], set()
    dated = [(published, row) for row in rows
             if (row.get("market") == market or include_overseas)
             and (published := _time(row.get("published_at"))) and start < published <= cutoff]
    for published, row in sorted(dated, key=lambda pair: pair[0], reverse=True):
        discovered, analyzed = (_time(row.get(key)) for key in ("discovered_at", "analyzed_at"))
        row_market = row.get("market")
        if row_market not in MARKETS or discovered is None:
            continue
        if discovered > cutoff and not row.get("public_at_source"):
            continue
        identity = str(row.get("event_key") or row.get("fingerprint") or row.get("url") or "")
        # The same event can legitimately belong to several tracked companies.
        key = target_key(row)
        identity = (identity, key or (row_market, row.get("symbol")))
        if not identity[0] or identity in seen:
            continue
        seen.add(identity)
        score = _number(row.get("score"))
        supported = (analyzed is not None and analyzed <= cutoff and row.get("evidence_status") == "supported"
                     and row.get("event_type") not in {None, "other"} and score is not None
                     and direction_allowed(row) and bool(row.get("analysis_summary")))
        signal = "unknown" if not supported else "bullish" if score > .04 else "bearish" if score < -.04 else "neutral"
        selected.append({
            "market": row_market, "symbol": key[1] if key else str(row.get("symbol") or ""), "title": str(row.get("title") or "")[:600],
            "event_key": str(row.get("event_key") or row.get("fingerprint") or row.get("url") or ""),
            "excerpt": str(row.get("news_summary") or "")[:4000],
            "source": str(row.get("source") or "未标明来源"), "url": _link(row.get("url")),
            "published_at": _iso(published), "discovered_at": _iso(discovered),
            "public_at_source": bool(row.get("public_at_source")),
            "analyzed_at": _iso(analyzed) if analyzed and analyzed <= cutoff else None,
            "signal": signal, "score": score if supported else None,
            "importance": _number(row.get("importance")) if supported else None,
            "analysis": str(row.get("analysis_summary") or "")[:1600] if supported else "",
            "event_type": str(row.get("event_type") or "other") if not analyzed or analyzed <= cutoff else "other",
            "related": key in keys, "background": row_market != market,
        })
        if not supported:
            selected[-1]["analysis"] = _preliminary_news(selected[-1])
    selected.sort(key=lambda row: (row["related"], row["published_at"]), reverse=True)
    return selected[:limit], len(selected)


def closing_quote(target, session, previous, chart):
    rows = {str(row.get("date")): row for row in chart.get("candles", [])}
    current = rows.get(session.date.isoformat())
    prior = rows.get(previous.date.isoformat())
    close = _number(current.get("close")) if current else None
    before = _number(prior.get("close")) if prior else None
    result = {**target, "session_date": session.date.isoformat(), "close": None, "previous_close": None,
              "change_pct": None, "currency": str(chart.get("currency") or ""),
              "source": str(chart.get("source") or "未标明来源"), "source_url": _link(chart.get("source_url")),
              "as_of": _iso(session.close), "status": "unavailable", "reason": "未取得对应交易日的有效收盘价"}
    quote_clock = _time(chart.get("source_quote_at"))
    result["source_quote_at"] = _iso(quote_clock) if quote_clock else None
    if target.get("market") == "CN" and target.get("symbol") == "204007.SS" and chart.get("instrument_type") == "REPO":
        result.update(name="GC007 · 七天国债逆回购年化利率", price_kind="repo_rate")
    if chart.get("stale") or chart.get("_startup_cache") or current and (current.get("partial") or current.get("complete") is False):
        result["reason"] = "来源标记为旧快照或未完成日K，未当作收盘数据"
        return result
    if close is None or close <= 0:
        return result
    # A later daily candle confirms this is a historical completed bar. For the
    # latest bar, require a source clock at/after the close; a wall-clock
    # after close alone cannot turn a stale intraday price into a closing price.
    later_bar = any(key > session.date.isoformat() for key in rows)
    if not later_bar and (quote_clock is None or quote_clock < session.close):
        result["reason"] = "来源尚未确认更新至收盘，未把盘中日K作为收盘价"
        return result
    result.update(close=close, status="partial", reason="前一交易日收盘缺失，未计算涨跌幅")
    for field, bar in (("volume", current), ("previous_volume", prior)):
        value = _number((bar or {}).get("volume"))
        if value is not None and value > 0:
            result[field] = value
    if before is not None and before > 0:
        result.update(previous_close=before, change_pct=(close / before - 1) * 100, status="ready", reason="")
    return result


def focus_signals(targets, news):
    result = []
    by_target = {}
    for row in news:
        if row["signal"] != "unknown" and (key := target_key(row)):
            by_target.setdefault(key, []).append(row)
    for target in targets:
        related = by_target.get(target_key(target), [])
        positive = sum(row["signal"] == "bullish" for row in related)
        negative = sum(row["signal"] == "bearish" for row in related)
        if not related:
            signal, reason = "unknown", "窗口内没有足够的已核实新闻方向"
        elif positive and negative:
            signal, reason = "mixed", f"利多{positive}条、利空{negative}条，消息存在分歧"
        elif positive:
            signal, reason = "bullish", f"{positive}条已核实利多消息；仍需观察实际价格反应"
        elif negative:
            signal, reason = "bearish", f"{negative}条已核实利空消息；仍需观察实际价格反应"
        else:
            signal, reason = "neutral", "已核实消息未给出明确方向"
        result.append({**target, "signal": signal, "reason": reason, "news_count": len(related)})
    return result


def review_morning(morning, quotes, session_date, *, targets=None):
    result = {"status": "unavailable", "session_date": session_date,
              "note": f"没有{session_date}按时完成的盘前报告，不能事后补造观点", "items": [], "checked": 0, "matched": 0}
    if not morning or not morning.get("is_preopen") or morning.get("session_date") != session_date:
        return result
    by_symbol = {key: row for row in quotes if (key := target_key(row))}
    current = {target_key(row) for row in targets} if targets is not None else None
    for row in morning.get("focus", []):
        key = target_key(row)
        if not key or (current is not None and key not in current):
            continue
        if row["signal"] not in {"bullish", "bearish"}:
            continue
        quote = by_symbol.get(key) or {}
        change = _number(quote.get("change_pct"))
        valid = quote.get("session_date") == session_date and quote.get("status") == "ready" and change is not None
        # A zero return is neither a fulfilled bullish nor bearish direction.
        matched = (change > 0 if row["signal"] == "bullish" else change < 0) if valid else None
        result["items"].append({"symbol": row["symbol"], "name": row["name"], "signal": row["signal"],
                                "change_pct": change if valid else None, "matched": matched,
                                "status": "checked" if valid else "missing_quote"})
        result["checked"] += int(valid)
        result["matched"] += int(matched is True)
    result["status"] = "ready" if result["checked"] else "unavailable"
    result["note"] = "盘前消息方向与本日收盘涨跌对照；不是收益预测准确率，也不证明消息导致涨跌"
    return result
