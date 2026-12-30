"""Build the numbers and attributed headlines on page one of a frozen briefing."""
from __future__ import annotations

import re
from datetime import timedelta
from zoneinfo import ZoneInfo

from .asset_signals import _same_news_story
from .briefing_evidence import _iso, _number, _time
from .portfolio_alerts import conversion_current
from .portfolio_book import portfolios
from .portfolio_monitor import build_portfolio_analysis


_MAJOR_TYPES = {"earnings", "guidance", "regulation", "legal", "m_and_a", "management", "product"}
_MAJOR_TERMS = re.compile(
    r"董事会|指控|辟谣|监管|财报|利率|关税|制裁|降息|加息|半导体|央行|停火|并购|芯片|"
    r"\b(board|ceo|allegations?|regulat\w+|earnings|guidance|rate cuts?|central bank|tariffs?|"
    r"sanctions?|ceasefire|merger|semiconductor\w*|chipmakers?)\b", re.IGNORECASE)
_GOVERNANCE = re.compile(r"董事会|调查|指控|通报|\b(board|allegations?|investigat\w*|probe|scandal|spy claims)\b", re.IGNORECASE)
_BOARD_ACTION = re.compile(r"董事会|\bboard\b", re.IGNORECASE)
_POLICY_SUBJECT = re.compile(r"关税|贸易休战|利率|出口管制|制裁|通胀|\b(tariffs?|trade truce|rates?|export controls?|sanctions?|inflation)\b", re.IGNORECASE)
_POLICY_ACTION = re.compile(r"延长|延续|暂停|上调|下调|取消|生效|公布|\b(extends?|suspends?|imposes?|cuts?|raises?|removes?|announces?|takes effect)\b", re.IGNORECASE)
_NAME_PAIRS = re.compile(r"(?=(\b[A-Z][a-z]{2,}\s+[A-Z][a-z]{2,}\b))")
_GENERAL_NAMES = {"Stock Market", "Wall Street", "United States", "White House", "New York", "Federal Reserve"}
_COMMENTARY = re.compile(r"^(opinion\s*[|:]|观点[｜：])|make you a fortune|bargain shares to (buy|consider)", re.IGNORECASE)

_MACRO = re.compile(r"央行|美联储|美聯儲|降准|降息|加息|通胀|通脹|非农|失业率|关税|關稅|出口管制|制裁|停火|封锁|原油减产|"
                    r"\b(?:fed|ecb|boj|pboc|central bank|inflation|cpi|payrolls|unemployment|gdp|opec\+?|tariffs?|export controls?|sanctions?|ceasefire|blockade)\b", re.I)
_ACTION = re.compile(r"宣布|通过|生效|实施|签署|达成|降至|升至|下调|上调|维持|降准|降息|加息|减产|超预期|低于预期|回落|加速|放缓|"
                     r"\b(?:cuts?|raises?|holds?|imposes?|extends?|suspends?|lifts?|approves?|agrees?|signs?|blocks?|halts?|"
                     r"falls?|fell|rises?|rose|slows?|accelerates?|unexpectedly|takes? effect)\b", re.I)
_SECTOR = re.compile(r"行业|产业|供应链|芯片|半导体|存储|能源|航运|银行业|晶圆|电动车|"
                     r"\b(?:industr(?:y|ies)|supply chain|sector|semiconductors?|chips?|memory|energy|shipping|banks?|oil|gas)\b", re.I)
_SUPPLY = re.compile(r"减产|停产|停供|断供|短缺|限产|停运|产能翻倍|供应中断|出货量翻倍|"
                     r"\b(?:shortages?|disruptions?|shutdowns?|supply cuts?|production cuts?|supply commitments?)\b", re.I)
_MATERIAL = re.compile(r"上调.{0,8}指引|下调.{0,8}指引|盈利预警|违约|破产|收购|併購|并购|信用评级.{0,4}下调|推迟提交.{0,8}(?:年报|季报|10-[QK])|"
                       r"\b(?:acquires?|agrees? to buy|merger agreement|files? for bankruptcy|defaults? on|profit warning|"
                       r"(?:raises?|cuts?|lowers?) (?:its |full.year )?(?:guidance|outlook)|cuts? .{1,30} credit outlook|downgrades?)\b", re.I)
_SCALE = re.compile(r"(?:百亿|千亿|万亿)|(?:\d[\d,.]*\s*(?:亿|億|billion\b|bn\b|b\b|trillion\b))", re.I)
_BELLWETHERS = tuple(re.compile(pattern, re.I | re.ASCII) for pattern in (
    r"\bnvidia\b|英伟达|英偉達|輝達", r"\btsmc\b|台积电|台積電", r"\bsamsung\b|三星", r"sk\s*(?:hynix|海力士)",
    r"\bapple\b|苹果|蘋果", r"\bmicrosoft\b|微软|微軟", r"\balphabet\b|谷歌", r"\bamazon\b|亚马逊|亞馬遜",
    r"\btencent\b|腾讯|騰訊", r"\balibaba\b|阿里巴巴", r"\bjpmorgan\b|摩根大通"))
_RESULT = re.compile(r"业绩超预期|业绩不及预期|财报提振|盈利翻倍|"
                     r"\b(?:earnings beat|earnings miss|beat[s]? (?:estimates|forecasts|expectations)|beat lifts|strong outlook|"
                     r"(?:raises?|cuts?) (?:its )?(?:forecast|guidance)|\$[\d.,]+ billion guid(?:e|ance))\b", re.I)
_LEADERSHIP = re.compile(r"(?:董事长|董事長|创始人|CEO|黄仁勋).{0,8}(?:辞职|下台|离职|卸任)|"
                         r"\b(?:CEO|founder|chief executive)\b.{0,40}\b(?:resigns?|steps down|ousted|exits?)\b", re.I)
_PREVIEW = re.compile(r"值得买|预测股价|有望|据传|传闻|或将|前瞻|即将公布|"
                      r"\b(?:opinion|rumou?rs?|might|could|should you|what to expect|ahead of|expected to|may (?:cut|raise)|"
                      r"preview|my prediction|set to report|to report results)\b", re.I)

_SYSTEMIC = re.compile(r"全面停火|爆发战争|封锁.{0,6}海峡|交易所.{0,6}暂停交易|银行挤兑|主权违约|"
                       r"\b(?:declares? war|sovereign default|bank run|exchange halts trading|strait of hormuz closed)\b", re.I)
_BROAD_MARKETS = re.compile(r"亚太股市|亚洲股市|全球股市|欧美股市|芯片股|"
                            r"\b(?:global markets|asian stocks|chipmakers|bond markets|world stocks)\b", re.I)
_RATE_BANKS = tuple(re.compile(pattern, re.I) for pattern in (
    r"\b(?:fed|federal reserve|fomc)\b|美联储|美聯儲", r"\b(?:ecb|european central bank)\b|欧洲央行",
    r"\b(?:boj|bank of japan)\b|日本央行", r"\b(?:pboc|people's bank of china)\b|中国央行|中国人民银行",
    r"\b(?:bok|bank of korea)\b|韩国央行", r"\b(?:boe|bank of england)\b|英国央行"))


def _morning_impact(title, row):
    """Rank the reported development, independently of the stock's bullish/bearish score."""
    if _PREVIEW.search(title):
        return 0, None
    if _SYSTEMIC.search(title):
        return 4, None
    if _MACRO.search(title) and _ACTION.search(title):
        bank = next((i for i, pattern in enumerate(_RATE_BANKS) if pattern.search(title)), None)
        if bank is not None:
            for action, pattern in (('cut', r'降息|下调.{0,5}利率|\bcuts?\b.{0,28}\brates?\b'),
                                    ('raise', r'加息|上调.{0,5}利率|\braises?\b.{0,28}\brates?\b'),
                                    ('hold', r'维持.{0,5}利率|\bholds?\b.{0,28}\brates?\b')):
                if re.search(pattern, title, re.I):
                    return 4, ('rates', bank, action)
        return 4, None
    issuers = [index for index, pattern in enumerate(_BELLWETHERS) if pattern.search(title)]
    issuer = issuers[0] if len(issuers) == 1 else None
    result = _RESULT.search(title)
    if result and (issuers or _SECTOR.search(title)):
        if issuer is None:
            before = re.sub(r"(?:['’]s|的)$", '', title[:result.start()].rstrip())
            issuer = next((i for i in issuers if any(m.end() == len(before) for m in _BELLWETHERS[i].finditer(before))), None)
        return 3, ('results', issuer) if issuer is not None else None
    if issuers and row.get('event_type') == 'earnings' and row.get('public_at_source') and re.search(
            r'net (?:income|loss)|earnings per share|revenue|净利润|营收', row.get('excerpt', ''), re.I):
        return 3, ('results', issuer) if issuer is not None else None
    if _MATERIAL.search(title) and (issuers or _SCALE.search(title) or _SECTOR.search(title)):
        return 2, None
    if issuers and _LEADERSHIP.search(title):
        return 3, ('leadership', issuer) if issuer is not None else None
    if re.search(r'(?:全球|全国|大范围).{0,16}(?:中断|宕机)|\b(?:global|nationwide|widespread)\b.{0,35}\boutage\b', title, re.I):
        return 2, ('outage', issuer) if issuer is not None else None
    if _SUPPLY.search(title) and (_SECTOR.search(title) or issuers):
        return 2, None
    if _SCALE.search(title) and re.search(r"投资|投资额|订单|擔保|担保|\b(?:invests?|guarantees?|order|investment|supply deal)\b", title, re.I):
        return 2 if issuers or _SECTOR.search(title) else 1, None
    if (_number(row.get('importance')) or 0) >= .8 and row.get('event_type') in {'regulation', 'guidance', 'capacity', 'm_and_a', 'order'}:
        if _SECTOR.search(title) or _MATERIAL.search(title) or _BROAD_MARKETS.search(title):
            return 2, None
    return 0, None


def morning_news_picks(rows, cutoff):
    candidates = []
    since = cutoff - timedelta(hours=36)
    for row in rows:
        source = row.get('source')
        stamp = _time(row.get('published_at'))
        if not stamp or not since <= stamp <= cutoff or not row.get('url') or source in (None, '', '未标明来源'):
            continue
        title = row['title'].removesuffix(' - ' + source).strip()
        if _COMMENTARY.search(title):
            continue
        impact, topic = _morning_impact(title, row)
        if impact:
            candidates.append((impact, stamp, topic, title, row))
    def priority(candidate):
        impact, stamp, _, title, row = candidate
        return impact, bool(_BROAD_MARKETS.search(title)), bool(_SCALE.search(title)), row.get('public_at_source', False), stamp

    candidates.sort(key=priority, reverse=True)
    events, important, covered = [], [], []
    for impact, stamp, topic, title, row in candidates:
        bucket = events if impact >= 3 and len(events) < 5 else important
        if len(bucket) == 5:
            continue
        story = dict(title=title, url=row['url'], published_at=stamp)
        if any((topic is not None and topic == prior_topic) or
               (row.get('event_key') and row['event_key'] == key) or _same_news_story(story, other)
               for prior_topic, key, other in covered):
            continue
        bucket.append(row)
        covered.append((topic, row.get('event_key'), story))
        if len(events) + len(important) == 10:
            break
    return events, important


def lead_news(rows, cutoff):
    """Surface recent market-moving topics; every headline remains a reported claim."""
    groups = {}
    since = cutoff - timedelta(hours=36)
    for row in rows:
        published = _time(row.get("published_at"))
        source = row.get("source", "")
        title = row.get("title", "").removesuffix(" - " + source).strip()
        if not published or not since <= published <= cutoff or not title or not row.get("url") or source in {"", "未标明来源"} or _COMMENTARY.search(title):
            continue
        keys = [re.sub(r"[\W_]+", "", title).casefold()]
        governance = bool(_GOVERNANCE.search(title))
        thematic = bool(_MAJOR_TERMS.search(title))
        if row.get("event_type") == "legal" and row.get("signal") == "unknown" and not (governance or thematic):
            continue
        if governance:
            # Different publishers often describe the same board action with different headlines.
            keys.extend("governance:" + name.casefold() for name in set(_NAME_PAIRS.findall(title)) - _GENERAL_NAMES)
        major = governance or thematic or row.get("event_type") in _MAJOR_TYPES
        subject = _POLICY_SUBJECT.search(title)
        policy = bool(subject and _POLICY_ACTION.search(title))
        if policy:
            prefix = re.findall(r"[a-z]+", title.casefold())[:4]
            if len(prefix) == 4:
                keys.append(f"policy:{subject.group().casefold()}:{' '.join(prefix)}")
        tier = 2 if policy or governance and _BOARD_ACTION.search(title) else int(major)
        for key in keys:
            group = groups.setdefault(key, {"rows": [], "sources": set(), "tier": 0})
            group["rows"].append(row)
            group["sources"].add(source.casefold())
            group["tier"] = max(group["tier"], tier)

    def rank(group):
        latest = max(row["published_at"] for row in group["rows"])
        return (group["tier"], min(4, len(group["sources"])), latest)

    result, used = [], set()
    for group in sorted(groups.values(), key=rank, reverse=True):
        keys = {id(row) for row in group["rows"]}
        if keys & used:
            used.update(keys)
            continue
        representative = max(group["rows"], key=lambda row: (row.get("signal") != "unknown",
                            bool(re.search(r"董事会|通报|\b(board|statement)\b", row["title"], re.IGNORECASE)), row["published_at"]))
        result.append(representative)
        used.update(keys)
        if len(result) == 3:
            break
    return result


def cutoff_quote_section(cutoff, assets, indices, portfolio, positions):
    rows = []
    def add(title, symbol, market, q, status, unit, stamp, *, delayed_reference=False):
        when, price = _time(stamp), _number(q.get("price"))
        fresh = when is not None and 0 <= (cutoff-when).total_seconds() <= 120
        closed = status in {"closed", "break"} and when is not None and when <= cutoff
        delayed = delayed_reference and status == "delayed" and when is not None and timedelta(0) <= cutoff-when <= timedelta(minutes=30)
        usable = ((fresh and status == "live" and not q.get("delayed") and not q.get("delay_seconds") or closed or delayed)
                  and price is not None and price > 0 and not q.get("error") and not q.get("restored_from_cache"))
        state = ("休市末价" if closed else "延迟参考" if delayed else "分钟行情" if q.get("price_kind") == "minute_sample" else "实时") if usable else "实时源缺失"
        detail = f"{state} · {price:,.4f} {unit}" if usable else state
        if usable:
            if (bps := _number(q.get("change_bps"))) is not None:
                detail += f" · {bps:+.2f} bp"
            elif (change := _number(q.get("change_pct") if q.get("change_pct") is not None else q.get("change_24h"))) is not None:
                detail += f" · {change:+.2f}%"
        row = {"title": title, "symbol": symbol, "market": market, "detail": detail,
               "price": price if usable else None, "status": state, "as_of": stamp if usable else None,
               "source": q.get("source") if usable else "", "url": q.get("source_url") if usable else ""}
        if not usable:
            row["reason"] = ("来源报价时间晚于截稿" if when and when > cutoff else
                             "只有上次缓存，尚未确认报价" if q.get("restored_from_cache") else
                             "报价已超出可用时限" if when and not fresh and not (closed or delayed) else
                             "来源没有提供可用的价格、时间或行情状态")
        rows.append(row)
        return row
    for key, name in (("GOLD","黄金"),("BTC","BTC"),("OIL","WTI 近月期货 · NYMEX · USD/桶"),("US5Y","五年期美债收益率")):
        q = (assets.get("current_quotes") or {}).get(key, {})
        title = "WTI 原油 CFD · USD/桶" if key == "OIL" and str(q.get("symbol")).endswith(":USOIL") else name
        row = add(title,key,"",q,q.get("quote_status"),q.get("unit") or q.get("currency") or "",q.get("price_time"))
        if key == "OIL" and row["price"] is None:
            ref = assets.get("oil_reference")
            if ref:
                alternate = add(f"{ref['name']} · WTI 参考",ref["symbol"],"US" if ref["symbol"] == "USO" else "",
                                ref,ref.get("quote_status"),ref["unit"],ref.get("price_time"))
                if alternate["price"] is not None:
                    row.update(status="已采用参考", detail=f"采用 {ref['symbol']} 独立参考")
                    continue
                rows.pop()
            fallback = next((q for q in assets.get("assets", []) if q.get("key") == "OIL"), None)
            if fallback:
                status = fallback.get("quote_status")
                when = _time(fallback.get("price_time"))
                if status == "closed" and (not when or cutoff-when > timedelta(days=3)):
                    status = "stale"
                alternate = add(name, key, "", fallback, status, "USD/桶", fallback.get("price_time"), delayed_reference=True)
                rows.pop()
                if alternate["price"] is not None:
                    row.update(alternate)
                else:
                    row["reason"] = alternate["reason"]
    for row in indices.get("quotes", []):
        ref = row.get("reference") or {}
        off = row.get("session_state") in {"closed","break"}
        use_ref = ref.get("active") or (row.get("id") == "sox" and off and ref.get("market_session") != "closed")
        q = ref if use_ref else row
        status = ("live" if ref.get("active") else "unavailable") if use_ref else q.get("status")
        add(q.get("label") or ("SOXX 半导体 ETF" if use_ref and row.get("id")=="sox" else row["name"]),
            q.get("symbol") or ("SOXX" if use_ref and row.get("id") == "sox" else row["symbol"]),
            row["market"],q,status,"USD" if q.get("unit")=="USD" else "点",q.get("quote_time"))
    quotes = {q["symbol"]: q for q in portfolio.get("quotes", [])}
    for p in positions:
        q = quotes.get(p["symbol"], {})
        add(f"{p.get('name') or p['symbol']} · {p['symbol']}",p["symbol"],p["market"],q,q.get("status"),
            q.get("currency") or p.get("currency") or "",q.get("quote_time"))
    return {"title": "截稿时行情", "summary": f"北京时间 {cutoff.astimezone(ZoneInfo('Asia/Shanghai')):%Y-%m-%d %H:%M:%S}，逐项列示来源报价时间。", "rows": rows}


def selected_books(raw):
    books = portfolios(raw)
    settings = raw.get("briefing") or {}
    ids = settings.get("portfolio_ids") if isinstance(settings, dict) else None
    if isinstance(ids, list):
        by_id = {book["id"]: book for book in books}
        matched = [by_id[key] for key in dict.fromkeys(key for key in ids if isinstance(key, str)) if key in by_id][:2]
        if matched:
            return matched
    return sorted(books, key=lambda book: not bool(book.get("positions")))[:2]


def portfolio_moves(books, snapshot, quotes, cutoff):
    closes = {(row["market"], row["symbol"]): row for row in quotes if row["status"] == "ready"}
    return [_portfolio_move(book, snapshot, closes, cutoff) for book in books]


def _portfolio_move(book, snapshot, closes, cutoff):
    positions = {(row["market"], row["symbol"]): row for row in book.get("positions", [])}
    snapshot = {**snapshot, "quotes": [row for row in snapshot.get("quotes", [])
                                      if (stamp := _time(row.get("quote_time"))) and stamp <= cutoff]}
    view = build_portfolio_analysis(list(positions.values()), snapshot, [], [], account=book, now=cutoff)
    currency, total = view["base_currency"], len(positions)
    current = {}
    for row in view["positions"]:
        pnl, value = _number(row["daily_pnl_base"]), _number(row["market_value_base"])
        stamp = _time(row.get("quote_time"))
        if pnl is not None and value is not None and stamp:
            fx_stamp = _fx_reference_time(row["currency"], currency, snapshot.get("fx_details") or {})
            current[(row["market"], row["symbol"])] = (value - pnl, pnl, stamp, fx_stamp)

    missing = [position for key, position in positions.items() if key not in current]
    closed = _completed_moves(missing, snapshot, closes, currency, cutoff) if missing else []
    moves = [*current.values(), *closed]
    covered = len(moves)
    previous = sum(row[0] for row in moves)
    pnl = sum(row[1] for row in moves) if moves else None
    quote_time = _iso(min(row[2] for row in moves)) if moves else None
    fx_quote_time = None
    note = "持仓行情快照 · 各市场按最近有效报价较前收估算"
    if view["summary"]["daily_pnl_prior_session_count"]:
        note += " · 含上一交易日"
    if closed:
        note = (f"混合估算 · 行情 {len(current)} 项，最近收盘 {len(closed)} 项 · 各市场对应前收"
                if current else "各市场最近已完成交易日收盘较前收")
    fx_times = [stamp for _, _, _, stamp in moves if stamp]
    if fx_times:
        oldest_fx = min(fx_times)
        fx_quote_time = _iso(oldest_fx)
        note += f" · 汇率参考 {oldest_fx.astimezone(ZoneInfo('Asia/Shanghai')):%m/%d %H:%M}（北京时间）"

    change = _number(pnl / previous * 100) if pnl is not None and covered == total and previous and previous > 0 else None
    status = "ready" if change is not None else "partial" if covered else "unavailable"
    if not covered:
        note = "暂无可计行情或汇率" if total else "暂无证券持仓"
    return {"id": book["id"], "name": book.get("name") or "未命名组合", "currency": currency, "covered": covered, "total": total,
            "daily_pnl": _number(pnl), "change_pct": change, "quote_time": quote_time, "fx_quote_time": fx_quote_time,
            "status": status, "note": note}


def _fx_reference_time(denomination, currency, details):
    if denomination == currency:
        return None
    legs = {"USD_CNY", f"USD_{denomination}", f"USD_{currency}"} & details.keys()
    return min((_time(details[key]["quote_time"]) for key in legs), default=None)


def _completed_moves(positions, snapshot, closes, currency, cutoff):
    rates = {**(snapshot.get("fx_rates") or {}), "CNY": 1}
    # Fresh delayed FX is adequate for this constant-rate report estimate. Keep
    # the shared snapshot and the live portfolio/risk valuation gate untouched.
    fx_source_usable = snapshot.get("status") not in {"stale", "waiting", "error"} and not snapshot.get("restored_from_cache")
    details = {}
    for key, leg in (snapshot.get("fx_details") or {}).items():
        stamp = _time(leg.get("quote_time"))
        candidate = {**leg, "status": "live"} if leg.get("status") == "delayed" else leg
        details[key] = candidate if stamp and stamp <= cutoff else {**leg, "status": "stale"}
    report_fx = {**snapshot, "fx_details": details}
    moves = []
    for position in positions:
        row = closes.get((position["market"], position["symbol"])) or {}
        denomination = position.get("currency") or "CNY"
        stamp = _time(row.get("as_of"))
        close, prior, quantity = (_number(value) for value in (row.get("close"), row.get("previous_close"), position.get("quantity")))
        if not stamp or stamp > cutoff or row.get("currency") != denomination or not all(x is not None and x > 0 for x in (close, prior, quantity)):
            continue
        if denomination != currency and (not fx_source_usable or not conversion_current(report_fx, denomination, currency, cutoff)):
            continue
        rate = 1 if denomination == currency else rates[denomination] / rates[currency]
        moves.append((quantity * prior * rate, quantity * (close - prior) * rate, stamp,
                      _fx_reference_time(denomination, currency, details)))
    return moves
