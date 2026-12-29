"""Compact, deterministic reading of an existing frozen morning/evening report."""
from __future__ import annotations

from datetime import datetime, timedelta
from difflib import SequenceMatcher
from html import unescape
from math import isfinite
import re
from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode
from zoneinfo import ZoneInfo


ZONE = ZoneInfo("Asia/Shanghai")
MARKETS = {"CN": "A股", "HK": "港股", "KR": "韩股", "US": "美股"}
GENERIC = re.compile(r"^(?:本期(?:暂|未)|当前证据尚不足|方向待核对|原因仍待核对|先看原始披露|"
                     r"先看事件能否兑现|现有报道尚不足|价格方向证据仍不足|等待第五个交易日|"
                     r"检查时点尚未到达|缺少可核验|未取得|暂无|可查阅披露原文|"
                     r"涉及板块待核对|先核对原始公告|市场背景，尚未|原始披露是否明确|"
                     r"披露支持该传导|披露与传导相反|"
                     r"报道提及公告，内容和日期以发行人披露为准)")
LIFESTYLE = re.compile(r"纪念牌匾|紀念牌匾|同框直播|(?:餐厅|餐廳).{0,20}(?:牌匾|纪念)|"
                       r"commemorative plaque|restaurant.{0,30}plaque|\bshop owner\b|\bhandmade\b", re.I)
COMMENTARY = re.compile(r"\bduring recessions\b|\bhistory says\b|\banalyst sees\b|\bhow to\b|"
                        r"\bexplainer\b|\bwhat (?:is|are|the stock usually)\b|科普|投资入门|投资指南|如何在投资中", re.I)
MATERIAL = re.compile(r"央行|美联储|美聯儲|利率|通胀|通脹|非农|关税|關稅|出口管制|制裁|"
                      r"停火|停供|减产|停产|并购|併購|盈利|营收|财报|指引|订单|"
                      r"\b(?:fed|fomc|central bank|inflation|cpi|payrolls|tariffs?|export controls?|"
                      r"sanctions?|ceasefire|halts?|cuts?|earnings|guidance|revenue|merger|shortage)\b", re.I)


def _number(value):
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) and isfinite(value) else None


def _time(value):
    try:
        stamp = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return stamp.astimezone(ZONE) if stamp.tzinfo else stamp.replace(tzinfo=ZONE)
    except (TypeError, ValueError):
        return None


def _stamp(value):
    stamp = _time(value)
    return stamp.strftime("%Y-%m-%d %H:%M:%S 北京时间") if stamp else "时间未提供"


def _short(value, limit=140):
    text = re.sub(r"\s+", " ", unescape(str(value or ""))).strip()
    text = re.sub(r"</?[A-Za-z][^>]*>", "", text)
    text = re.sub(r"[\[【]([QNE]\d+)[\]】]", "", text).strip()
    sentences = re.split(r"(?<=[。；！？])|(?<=[.!?])\s+", text)
    text = " ".join(piece.strip() for piece in sentences if re.search(r"\w", piece) and not GENERIC.search(piece.strip())).strip()
    if len(text) <= limit:
        return text
    stop = max(text.rfind(mark, 0, limit) for mark in ("。", "；", "; ", ". ", "！", "？"))
    if stop >= limit // 2:
        return text[:stop + 1]
    return text[:limit - 1].rstrip("，,；; ") + "…"


def _url(value):
    try:
        part = urlsplit(str(value or ""))
        return str(value) if part.scheme in {"http", "https"} and part.netloc else ""
    except ValueError:
        return ""


def _meta(*parts):
    return _short(" · ".join(str(part) for part in parts if part), 80)


def _percent(value):
    value = _number(value)
    return f"（{value:+.2f}%）" if value is not None else ""


def _value(value):
    value = _number(value)
    return f"{value:,.2f}" if value is not None else "—"


def _card(title, detail="", meta="", url=""):
    return {"title": _short(title, 100), "detail": _short(detail), "meta": _short(meta, 80), "url": _url(url)}


def _market_rows(report, order):
    originals = report.get("quotes") or []
    rows = (report.get("front_page") or {}).get("markets") or [
        {**row, "label": row.get("name"), "price": row.get("close")} for row in originals if row.get("role") == "index"]
    references = {(row.get("market"), row.get("symbol")): row for row in originals}
    result = []
    for row in sorted(rows, key=lambda r: order.index(r.get("market")) if r.get("market") in order else 9)[:8]:
        origin = references.get((row.get("market"), row.get("symbol")), {})
        day = row.get("session_date") or origin.get("session_date")
        phase = "收盘" if day == report.get("session_date") else "最近收盘"
        meta = _meta(day or "交易日未提供", phase, row.get("source") or origin.get("source"))
        result.append({"name": _short(row.get("label") or row.get("name") or row.get("symbol"), 100),
                       "value": _value(row.get("price")), "change": _percent(row.get("change_pct")),
                       "meta": meta, "url": _url(row.get("source_url") or row.get("url") or origin.get("source_url"))})
    return result


def _asset_rows(report):
    rows = (report.get("cutoff_quotes") or {}).get("rows") or []
    result = []
    for symbol in ("GOLD", "BTC", "OIL", "US5Y"):
        row = next((r for r in rows if r.get("symbol") == symbol), None)
        # Preserve the actual reference instrument name; an ETF/perpetual is not NYMEX WTI.
        if symbol == "OIL" and (row is None or _number(row.get("price")) is None):
            row = next((r for r in rows if "WTI" in str(r.get("title")) and _number(r.get("price")) is not None), row)
        if row is None:
            continue
        detail = str(row.get("detail") or "")
        change = _percent(row.get("change_pct"))
        if not change:
            match = re.search(r"([+\-−]\d[\d,.]*)\s*(%|bp)", detail)
            if match:
                raw = match[1].replace(",", "").replace("−", "-")
                change = _percent(float(raw)) if match[2] == "%" else f"{float(raw):+.2f} bp"
        price = _value(row.get("price"))
        unit = re.search(r"\d[\d,.]*\s*(USD/桶|USD|CNY|HKD|KRW|元/克|美元/盎司|%)", detail)
        if price != "—" and unit:
            price += " " + unit[1]
        result.append({"name": _short(row.get("title") or symbol, 100), "value": price,
                       "change": change, "meta": _meta(_stamp(row.get("as_of")), row.get("status"), row.get("source")),
                       "url": _url(row.get("url"))})
    return result


def _metrics(report):
    saved = report.get("sentiment_snapshot") or {}
    mood, cnn = saved.get("market_mood") or {}, saved.get("cnn") or {}
    result = []
    for label, row, stamp in (("休市情绪" if mood.get("mode") == "offhours" else "综合市场情绪", mood, mood.get("as_of")),
                              ("CNN 恐惧与贪婪", cnn, cnn.get("source_time"))):
        value = _number(row.get("score"))
        display = f"{value:.2f}".rstrip("0") if value is not None and 0 <= value <= 100 else "—"
        if display.endswith("."):
            display += "0"
        result.append({"label": label, "value": display,
                       "detail": _short(row.get("label") or row.get("rating") or "数据未取得"),
                       "meta": _meta(_stamp(stamp), "已过期" if row.get("stale") else "")})
    return result


def _identity_url(value):
    part = urlsplit(value)
    params = [(k, v) for k, v in parse_qsl(part.query) if not k.lower().startswith("utm_")]
    return urlunsplit((part.scheme.lower(), part.netloc.lower(), part.path.rstrip("/"), urlencode(params), ""))


def _events(report, end):
    start = _time((report.get("window") or {}).get("start"))
    if start is None and end:
        start = end - timedelta(hours=36 if report.get("kind") == "morning" else 24)
    candidates = list((report.get("front_page") or {}).get("events") or [])
    for section in report.get("sections") or []:
        if section.get("title") in {"重要新闻与行业影响", "盘中重要新闻与异动", "地缘政治", "产业／行业动态"}:
            candidates.extend(section.get("rows") or [])
    candidates.extend(row for row in report.get("news") or [] if MATERIAL.search(str(row.get("title") or "")))
    impacts = {ref: row.get("impact") for row in (report.get("narrative") or {}).get("hypotheses") or []
               for ref in row.get("refs") or [] if row.get("impact")}
    result, urls, titles, refs = [], set(), [], set()
    for row in candidates:
        title = _short(row.get("title"), 100)
        stamp = _time(row.get("published_at") or row.get("as_of"))
        if not title or LIFESTYLE.search(title) or COMMENTARY.search(str(row.get("title") or "")) or stamp is None or (end and stamp > end) or (start and stamp < start):
            continue
        link = _url(row.get("url"))
        identity = _identity_url(link) if link else ""
        normalized = re.sub(r"[\W_]", "", title.lower())
        row_refs = set(row.get("refs") or ([row["ref"]] if row.get("ref") else []))
        if (identity and identity in urls) or (row_refs and row_refs & refs) or any(
                normalized == old or SequenceMatcher(None, normalized, old).ratio() >= .86 for old in titles):
            continue
        impact = next((impacts[ref] for ref in row_refs if ref in impacts), "")
        detail = _short(row.get("detail") or impact or row.get("summary") or row.get("analysis") or row.get("news_summary"))
        normalized_detail = re.sub(r"[\W_]", "", detail.removeprefix("来源摘要：").lower())
        if detail == title or (normalized in normalized_detail and len(normalized_detail) - len(normalized) < 35):
            detail = ""
        result.append(_card(title, detail, _meta(_stamp(stamp.isoformat()), row.get("source")), link))
        urls.add(identity); titles.append(normalized); refs.update(row_refs)
        if len(result) == 5:
            break
    return result


def _watchpoints(report, end):
    result = []
    if end:
        next_days = [stamp.date() for row in report.get("markets") or []
                     if (stamp := _time(row.get("next_open"))) and stamp > end]
        through = max(next_days, default=(end + timedelta(days=1)).date())
        upcoming = []
        for row in report.get("calendar_events") or []:
            stamp = _time(row.get("as_of"))
            if stamp and end < stamp and stamp.date() <= through:
                upcoming.append((stamp, _card(row.get("title"), row.get("detail"), _meta(_stamp(row.get("as_of")), row.get("source")), row.get("url"))))
        followed = {row.get("symbol") for row in report.get("focus") or []}
        for row in report.get("earnings") or []:
            if not (row.get("held") or row.get("watched") or row.get("popular") or row.get("symbol") in followed):
                continue
            stamp = _time(row.get("earnings_date"))
            if stamp and end.date() <= stamp.date() <= through:
                source = next((x for x in row.get("sources") or [] if x.get("url")), {})
                detail = f"{row.get('earnings_date')} · {'日期已确认' if row.get('date_status') == 'confirmed' and not row.get('date_conflict') else '预计日期'}"
                upcoming.append((stamp, _card(f"{row.get('name') or row.get('symbol')}财报", detail, source.get("name"), source.get("url"))))
        result.extend(row for _, row in sorted(upcoming, key=lambda item: item[0]))
    evidence = {row.get("id"): row for row in (report.get("narrative") or {}).get("evidence") or []}
    for row in (report.get("narrative") or {}).get("watchpoints") or []:
        title = _short(row.get("condition"), 100)
        detail = _short("；".join(str(row[k]) for k in ("confirms", "weakens") if row.get(k)))
        if title and (detail or not GENERIC.search(title)):
            source = next((evidence[ref] for ref in row.get("refs") or [] if ref in evidence), {})
            title = f"{source['symbol']} · {title}" if source.get("symbol") else title
            result.append(_card(title, detail, _meta(_stamp(source["as_of"]) if source.get("as_of") else "", source.get("source")), source.get("url")))
    unique, seen = [], set()
    for row in result:
        if row["title"] and row["title"] not in seen:
            unique.append(row); seen.add(row["title"])
    return unique[:4]


def _portfolios(report):
    result = []
    for row in (report.get("front_page") or {}).get("portfolios") or []:
        if not row.get("total") or (_number(row.get("change_pct")) is None and _number(row.get("daily_pnl")) is None):
            continue
        pnl = _number(row.get("daily_pnl"))
        detail = f"较前收 {_percent(row.get('change_pct')) or '—'}"
        if pnl is not None:
            detail += f" · 盈亏 {pnl:+,.2f} {row.get('currency') or ''}"
        result.append(_card(row.get("name"), detail, _meta(_stamp(row.get("quote_time")), f"行情覆盖{row.get('covered', 0)}/{row['total']}")))
    return result[:2]


def _sectors(report, order):
    rows = (report.get("market_detail") or {}).get("sectors") or []
    result = []
    for row in sorted(rows, key=lambda r: order.index(r.get("market")) if r.get("market") in order else 9):
        if _number(row.get("change_pct")) is None:
            continue
        result.append(_card(row.get("name"), f"{_percent(row['change_pct'])} · {row.get('basis') or '来源行业排行'}",
                            _meta(row.get("session_date"), MARKETS.get(row.get("market")), row.get("source")), row.get("source_url") or row.get("url")))
    return result[:4]


_CAUSAL_LIMIT = re.compile(r"不能|不代表|不等于|无法|缺少|尚无|晚于|未确认|待确认|不足|未能|并非|不证明")


def _reason_text(value, limit):
    """Keep causal caveats even when a long frozen explanation needs shortening."""
    text = re.sub(r"\s+", " ", unescape(str(value or ""))).strip()
    text = re.sub(r"</?[A-Za-z][^>]*>|[\[【][QNE]\d+[\]】]", "", text).strip()
    if len(text) <= limit:
        return text
    clauses = [piece.strip() for piece in re.split(r"(?<=[。；！？])|(?<=[.!?])\s+", text) if piece.strip()]
    protected = [piece for piece in clauses if _CAUSAL_LIMIT.search(piece)]
    # A late/absent observation must not disappear while a causal assertion remains.
    ordered = protected + [piece for piece in clauses if piece not in protected]
    selected = []
    for piece in ordered:
        remaining = limit - sum(len(x) for x in selected) - len(selected)
        if len(piece) <= remaining:
            selected.append(piece)
        elif not selected:
            fragments = [part.strip() for part in re.split(r"(?<=[，,；;])", piece) if part.strip()]
            caveats = [part for part in fragments if _CAUSAL_LIMIT.search(part)]
            relevant = caveats + [part for part in fragments if part not in caveats]
            for part in relevant:
                space = limit - sum(len(x) for x in selected) - len(selected)
                if len(part) <= space:
                    selected.append(part)
            if not selected:
                match = _CAUSAL_LIMIT.search(piece)
                start = max(0, match.start() - 12) if match and match.start() >= limit else 0
                selected.append(("…" if start else "") + piece[start:start + limit - 2] + "…")
    return " ".join(selected)[:limit]


def _is_explainable_verification(row):
    if not isinstance(row, dict) or row.get("status") == "insufficient":
        return False
    if row.get("reference_price") is None:
        return False
    if row.get("status") in {"supporting", "contrary", "mixed"}:
        return True
    return bool((row.get("support_count") or 0) > 0 or (row.get("contrary_count") or 0) > 0)


def _verification_cards(report, end):
    """Prioritise holdings and competing evidence in the three-slot reading view."""
    held = {(item.get("market"), item.get("symbol")) for item in report.get("focus") or []
            if item.get("role") == "holding"}
    rows = [row for row in report.get("reverse_verifications") or []
            if _is_explainable_verification(row)
            and (stamp := _time(row.get("detected_at"))) and end and stamp <= end]
    rows.sort(key=lambda row: ((row.get("market"), row.get("symbol")) not in held,
                               row.get("status") != "mixed"))
    result = []
    for row in rows[:3]:
        evidence = {}
        for item in row.get("evidence") or []:
            if (published := _time(item.get("published_at"))) and published <= end:
                evidence.setdefault(item.get("kind"), item)
        support, contrary, followup = (evidence.get(kind) or {} for kind in ("supporting", "contrary", "followup"))
        primary = support or contrary or followup or evidence.get("neutral") or {}
        symbol = row.get("symbol") or ""
        label = " · ".join(dict.fromkeys(filter(None, (symbol, row.get("name")))))
        heading = "异动反推验证（存档补算）" if report.get("reverse_verifications_derived") else "异动反推验证"
        title = f"{heading} · {label}{_percent(row.get('change_pct'))}"
        reference = _number(row.get("reference_price"))
        if reference is not None:
            title += f" · 隐含基准 {reference:,.4f}"
        inference = str(row.get("conclusion") or "")
        if support:
            inference += " 支持报道：" + str(support.get("title") or "")
        alternative = "反证：" + str(contrary.get("title") or "") if contrary else ""
        validation = []
        if (recovery := _number(row.get("recovery_pct"))) is not None:
            validation.append(f"回到基准需变动{_percent(recovery)}")
        if followup:
            validation.append("后发消息不能解释此前异动：" + str(followup.get("title") or ""))
        elif row.get("missing"):
            validation.append("、".join(row["missing"]))
        source = " · ".join(filter(None, (primary.get("source"), _stamp(primary["published_at"]) if primary else "")))
        result.append({"title": _reason_text(title, 100), "inference": _reason_text(inference, 170),
                       "alternative": _reason_text(alternative, 90), "validation": _reason_text("。".join(validation), 100),
                       "meta": _reason_text(f"监测 {_stamp(row['detected_at'])} · {source}".rstrip(" ·"), 100),
                       "url": _url(primary.get("url")), "alternative_url": _url(contrary.get("url")),
                       "validation_url": _url(followup.get("url"))})
    return result


def _reasoning(report, end):
    narrative = report.get("narrative") or {}
    evidence = {row.get("id"): row for row in narrative.get("evidence") or []}
    source_rows = {row.get("url") or row.get("source_url"): row
                   for row in [*(report.get("news") or []), *(report.get("quotes") or [])]}

    def rank(row):
        mechanism = str(row.get("mechanism") or "")
        specific = bool(mechanism) and not GENERIC.search(mechanism)
        quotes = [evidence[ref] for ref in row.get("supporting_refs") or [] if ref in evidence and evidence[ref].get("kind") == "quote"]
        observed = any((_time(q.get("as_of")) is not None) and (end is None or _time(q["as_of"]) <= end)
                       and (_number(q.get("change_pct")) is not None or _number(q.get("price")) is not None) for q in quotes)
        return specific, observed

    result, seen = [], set()
    for row in sorted(narrative.get("reasoning") or [], key=rank, reverse=True):
        raw_title = str(row.get("phenomenon") or row.get("hypothesis") or "")
        if not raw_title or LIFESTYLE.search(raw_title) or re.search(r"【视频】.{0,80}(?:真的|体验|试驾)", raw_title):
            continue
        title = _reason_text(raw_title.removeprefix("来源报道："), 100)
        if title in seen:
            continue
        hypothesis = _reason_text(row.get("hypothesis"), 170)
        mechanism = _reason_text(row.get("mechanism"), 170)
        if hypothesis and mechanism and mechanism != hypothesis:
            combined = hypothesis + " " + mechanism
            if len(combined) > 170:
                combined = _reason_text(row.get("hypothesis"), 100) + " " + _reason_text(row.get("mechanism"), 69)
        else:
            combined = hypothesis or mechanism
        if not combined:
            continue
        supporting = list(dict.fromkeys(str(ref) for ref in row.get("supporting_refs") or []))
        contrary = list(dict.fromkeys(str(ref) for ref in row.get("contrary_refs") or []))
        refs = [evidence[ref] for ref in supporting if ref in evidence]
        source = next((ref for ref in refs if ref.get("kind") == "news"), refs[0] if refs else {})
        origin = source_rows.get(source.get("url"), {})
        source_name = source.get("source") or origin.get("source") or ""
        stamp = source.get("as_of") or origin.get("published_at") or origin.get("as_of")
        weak = bool(_CAUSAL_LIMIT.search(str(row.get("hypothesis") or "") + str(row.get("mechanism") or "")))
        parts = ["证据有限" if weak else "待验证推断"]
        if supporting:
            parts.append("支持 " + "/".join(supporting))
        if contrary:
            parts.append("反证 " + "/".join(contrary))
        if source_name:
            parts.append(_reason_text(source_name, 24))
        if stamp:
            parts.append(_stamp(stamp))
        alternative = row.get("alternative") or ""
        if not alternative and contrary:
            alternative = "；".join(evidence[ref].get("label", "") for ref in contrary if ref in evidence)
        result.append({"title": title, "inference": combined, "alternative": _reason_text(alternative, 90),
                       "validation": _reason_text(row.get("validation"), 100),
                       "meta": _reason_text(" · ".join(parts), 100), "url": _url(source.get("url") or origin.get("source_url"))})
        seen.add(title)
        if len(result) == 3:
            break
    checks = _verification_cards(report, end)
    # Leave space for the lead market-wide explanation when checks exist.
    return [*checks[:1], *result[:1], *checks[1:], *result[1:]][:3]


def _reviews(report, end):
    """Only completed numerical checkpoints from the existing review schema."""
    labels = {"intraday": "后续盘中", "next_day": "下一交易日", "week": "一周后"}
    candidates = []
    for item in (report.get("narrative_review") or {}).get("items") or []:
        if LIFESTYLE.search(str(item.get("event") or "")):
            continue
        observed = []
        for stage in labels:
            row = item.get(stage) or {}
            stamp = _time(row.get("as_of"))
            if (row.get("status") in {"aligned", "opposed", "flat", "observed", "completed"}
                    and _number(row.get("change_pct")) is not None and stamp and (end is None or stamp <= end)):
                observed.append((stamp, stage, row))
        if not observed:
            continue
        stamp, stage, row = max(observed, key=lambda value: value[0])
        title = f"{item.get('name') or item.get('target') or item.get('event') or '历史判断'} · {labels[stage]}"
        detail = f"较冻结基准{_percent(row['change_pct'])}"
        if row.get("reason"):
            detail += " · " + str(row["reason"])
        card = {"title": _reason_text(title, 100), "detail": _reason_text(detail, 140),
                "meta": _reason_text(" · ".join(str(x) for x in (_stamp(row.get("as_of")), row.get("source"), f"原报告 {item.get('origin_date')}" if item.get("origin_date") else "") if x), 80),
                "url": _url(row.get("source_url") or item.get("event_url"))}
        candidates.append((stamp, card))
    result, seen = [], set()
    for _, card in sorted(candidates, key=lambda entry: entry[0], reverse=True):
        key = (card["title"], card["meta"])
        if key not in seen:
            result.append(card); seen.add(key)
        if len(result) == 2:
            break
    return result


def build_digest(report):
    """Return a bounded display model without changing, fetching or rescoring its input."""
    kind = "morning" if report.get("kind") == "morning" else "close"
    order = ("US", "CN", "HK", "KR") if kind == "morning" else ("CN", "HK", "KR", "US")
    markets = _market_rows(report, order)
    end = _time((report.get("window") or {}).get("end")) or _time(report.get("generated_at"))
    phases = {row.get("market"): row.get("phase") for row in report.get("markets") or []}
    closed = bool(phases) and all(phase == "休市" for phase in phases.values())
    day = str(report.get("session_date") or "")
    headline = "；".join(f"{row['name']}{row['change']}" for row in [row for row in markets if row["change"]][:3])
    headline = _short(headline, 140) if headline else "本期未取得有效指数涨跌数据"
    return {"version": 3, "title": "STock 早报" if kind == "morning" else "STock 晚报", "kind": kind,
            "session_date": day, "generated_at": _stamp(report.get("generated_at")),
            "market_title": "隔夜行情" if kind == "morning" else "今日行情",
            "market_note": ("休市 · 展示最近已完成交易日，各行注明交易日" if closed else
                            "美股优先 · 各市场按所列交易日收盘" if kind == "morning" else "A股、港股、韩股优先 · 海外市场按所列最近收盘"),
            "headline": headline, "markets": markets, "assets": _asset_rows(report), "metrics": _metrics(report),
            "events": _events(report, end), "watchpoints": _watchpoints(report, end),
            "portfolios": _portfolios(report), "sectors": _sectors(report, order),
            "reasoning": _reasoning(report, end), "reviews": _reviews(report, end)}
