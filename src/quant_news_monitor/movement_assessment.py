"""Automatic, reproducible calculations and public-source checks for price moves.

No model, account data or invented event attribution is involved. A calculation
from a scanner snapshot is kept separate from a subsequently fetched quote.
"""
from datetime import datetime, timedelta, timezone
from functools import lru_cache
import math
import re
from urllib.parse import quote, urlsplit
from zoneinfo import ZoneInfo

from .models import canonical_news_url, iso_utc, news_event_key, utc_now
from .market_sessions import CalendarUnavailable, SessionCalendar
from .movement_reason import legacy_movement_reason
from .security_master import normalize


VERSION = 2
ZONES = {'CN': 'Asia/Shanghai', 'HK': 'Asia/Hong_Kong', 'US': 'America/New_York', 'KR': 'Asia/Seoul'}
BENCHMARKS = {'CN': ('000300.SS', '沪深300'), 'HK': ('^HSI', '恒生指数'),
              'US': ('^GSPC', '标普500'), 'KR': ('^KS11', '韩国综合指数')}
_CALENDAR = SessionCalendar()


def number(value):
    return value if isinstance(value, (float, int)) and not isinstance(value, bool) and math.isfinite(value) else None


def stamp(value):
    try:
        result = datetime.fromisoformat(str(value).replace('Z', '+00:00'))
        return result if result.tzinfo else None
    except (TypeError, ValueError):
        return None


def _source(identifier, title, source, url='', published_at=None, scope='quote'):
    return dict(id=identifier, title=title, source=source, url=url,
                published_at=published_at, scope=scope)


def _check(key, label, status, text, evidence=()):
    return dict(key=key, label=label, status=status, text=text, evidence=list(evidence))


def _chart_context(symbol, now):
    """One bounded, identity-checked public chart request also checks split events."""
    from .portfolio_chart import _request_json
    url = ('https://query1.finance.yahoo.com/v8/finance/chart/' + quote(symbol, safe='')
           + '?interval=1d&range=1mo&events=splits%2Cdiv&includePrePost=false')
    payload = _request_json(url, timeout_seconds=6)
    rows = payload.get('chart', {}).get('result') or []
    if len(rows) != 1 or not isinstance(rows[0], dict):
        raise ValueError('未返回历史行情')
    row, meta = rows[0], rows[0].get('meta') or {}
    if str(meta.get('symbol', '')).upper() != symbol.upper():
        raise ValueError('返回证券代码不符')
    price, seconds = number(meta.get('regularMarketPrice')), number(meta.get('regularMarketTime'))
    if price is None or price <= 0 or seconds is None or seconds <= 0 or seconds > now.timestamp() + 60:
        raise ValueError('未返回有效价格或时间')
    zone = ZoneInfo(meta.get('exchangeTimezoneName') or 'UTC')
    when = datetime.fromtimestamp(seconds, timezone.utc)
    target_date = when.astimezone(zone).date()
    candles = []
    closes = (((row.get('indicators') or {}).get('quote') or [{}])[0]).get('close') or []
    for tick, close in zip(row.get('timestamp') or [], closes):
        if number(tick) is not None and number(close) is not None and close > 0:
            day = datetime.fromtimestamp(tick, timezone.utc).astimezone(zone).date()
            if day < target_date:
                candles.append((day, close))
    previous = sorted(candles)[-1][1] if candles else None
    # chartPreviousClose is the range's first close, not necessarily yesterday.
    if previous is None:
        previous = number(meta.get('previousClose'))
    splits = []
    for item in ((row.get('events') or {}).get('splits') or {}).values():
        seconds = number(item.get('date'))
        if seconds and seconds <= now.timestamp():
            splits.append({'date': iso_utc(datetime.fromtimestamp(seconds, timezone.utc)),
                           'ratio': str(item.get('splitRatio') or '')[:40]})
    return {'symbol': symbol, 'price': price, 'previous_close': previous,
            'change_pct': (price / previous - 1) * 100 if previous and previous > 0 else None,
            'currency': str(meta.get('currency') or ''), 'instrument_type': meta.get('instrumentType'),
            'quote_time': iso_utc(when), 'source': 'Yahoo Finance',
            'source_url': f'https://finance.yahoo.com/quote/{quote(symbol, safe="")}/history/',
            'splits': splits, 'history_dates': [value[0].isoformat() for value in candles]}


@lru_cache(maxsize=32)
def _benchmark_context(market, time_bucket):
    # A shared ten-minute benchmark avoids one request for every visible row.
    now = utc_now()
    try:
        return _chart_context(BENCHMARKS[market][0], now)
    except (OSError, RuntimeError, ValueError, KeyError, TypeError, OverflowError):
        return None


def collect_market_context(movement, *, now=None):
    now = now or utc_now()
    market, symbol = normalize(movement['market'], movement['symbol'])
    result = {'pending': False, 'quote': None, 'history': None, 'benchmark': None,
              'quote_attempt': '腾讯财经' if market in {'CN', 'HK', 'US'} else 'Naver Finance',
              'history_attempt': 'Yahoo Finance 近一个月日线及拆并股记录',
              'benchmark_attempt': 'Yahoo Finance ' + BENCHMARKS[market][1]}
    try:
        if market == 'KR':
            from .public_quotes import fetch_korean_quote
            result['quote'] = fetch_korean_quote(symbol, timeout=6)
        else:
            from .public_quotes import fetch_tencent_quote
            result['quote'] = fetch_tencent_quote(market, symbol, timeout=6)
    except (OSError, RuntimeError, ValueError, KeyError, TypeError, OverflowError):
        pass
    try:
        result['history'] = _chart_context(symbol, now)
    except (OSError, RuntimeError, ValueError, KeyError, TypeError, OverflowError):
        pass
    result['benchmark'] = _benchmark_context(market, int(now.timestamp() // 600))
    return result


def calculations(movement, *, ordinary_equity=False):
    price, change = number(movement.get('price')), number(movement.get('change_pct'))
    rows = []
    if price is None or price <= 0 or change is None or change <= -100:
        return rows
    currency = movement.get('currency') or ''
    ratio = 1 + change / 100
    reference = price / ratio
    reverse = (1 / ratio - 1) * 100
    half_level = (price + reference) / 2
    direction = '回落' if change > 0 else '反弹' if change < 0 else '变动'
    rows.append(dict(key='reference_price', label='涨跌基准反推', value=round(reference, 6), unit=currency,
        formula='采样价 ÷ (1 + 涨跌幅 ÷ 100)',
        text=f'由 {price:,.4f} {currency} 和（{change:+.2f}%）反推基准价为 {reference:,.4f} {currency}，价差 {price-reference:+,.4f}。这是按来源四舍五入涨跌幅计算的隐含基准，独立报价核对结果见下方。'))
    rows.append(dict(key='reverse_move_pct', label='恢复至基准的幅度', value=round(reverse, 6), unit='%',
        formula='(基准价 ÷ 采样价 − 1) × 100',
        text=f'从采样价恢复到上述基准需{direction} {abs(reverse):.2f}%；回吐／收复本次价差的一半对应 {half_level:,.4f} {currency}（距采样价 {(half_level/price-1)*100:+.2f}%）。这些是情景价位，不是目标价。'))
    rv, volume = number(movement.get('relative_volume')), number(movement.get('volume'))
    if rv is not None and rv > 0:
        text = f'来源相对量 {rv:.2f} 倍，对应较来源10日均量{ "增加" if rv >= 1 else "减少"} {abs(rv-1)*100:,.2f}%。'
        if volume is not None and volume > 0:
            text += f'按来源成交量 {volume:,.0f} 反推10日均量约 {volume/rv:,.0f}（沿用来源单位）。'
        text += '盘中累计量与完整交易日均量口径不同；该比率不能识别买卖方向或参与者。'
        rows.append(dict(key='volume_multiple', label='量能测算', value=rv, unit='倍', formula='来源成交量 ÷ 来源相对量 = 隐含10日均量', text=text))
    if ordinary_equity:
        balanced = (math.sqrt(ratio)-1)*100
        rows.append(dict(key='valuation_bridge', label='盈利与估值反推（条件测算）', value=round(ratio, 8), unit='倍',
            formula='价格变动倍数 = 每股盈利变动倍数 × 市盈率变动倍数',
            text=f'若股本稳定、每股盈利为正，且排除公司行动的价格调整：市盈率不变时，每股盈利预期需变动（{change:+.2f}%）才对应这次价格变化；盈利不变时，市盈率需变为原来的 {ratio:.4f} 倍。若两项按相同比例共同变化，每项需（{balanced:+.2f}%）。这是代数情景，不是已披露业绩或预测。'))
    return rows


def _target(row):
    if not row.get('symbol'):
        return None
    try:
        return normalize(row.get('market'), row['symbol'])
    except ValueError:
        return None


def _public_url(row):
    url = str(row.get('url') or '')
    try:
        parts = urlsplit(url)
        if parts.scheme in {'http', 'https'} and parts.hostname and not parts.username and not parts.password:
            return url
    except ValueError:
        pass
    return ''


def matching_feed(movement, rows, cutoff):
    """Only material available by the cutoff, with the earliest copy of a story first."""
    detected = stamp(movement.get('detected_at'))
    target = _target(movement)
    if not target or not detected or detected > cutoff:
        return []
    eligible = []
    for row in rows:
        published = stamp(row.get('published_at'))
        if (not row.get('title') or not published or not detected - timedelta(hours=72) <= published <= cutoff
                or _target(row) != target):
            continue
        if any(row.get(k) and (not (observed := stamp(row[k])) or observed > cutoff)
               for k in ('discovered_at', 'analyzed_at')):
            continue
        eligible.append((published, row))
    seen, result = set(), []
    for published, row in sorted(eligible, key=lambda pair: pair[0]):
        title_key = news_event_key(*target, row['title'], '', published.isoformat())
        keys = {k for k in (title_key, row.get('event_key'), row.get('fingerprint'),
                            canonical_news_url(_public_url(row))) if k}
        if seen.isdisjoint(keys):
            result.append(row)
        seen.update(keys)
    return result


def _feed_evidence(row, detected, change):
    published = stamp(row['published_at'])
    metadata = row.get('analysis_metadata') or {}
    status = row.get('evidence_status') or metadata.get('evidence_status')
    score = number(row.get('score'))
    detail = row.get('impact_reason') or row.get('analysis_summary')
    # Archived briefings kept the validated signal instead of raw metadata.
    # matching_feed has already rejected timestamps beyond the report cutoff.
    if (not status and stamp(row.get('analyzed_at')) and score and row.get('analysis')
            and row.get('signal') == ('bullish' if score > 0 else 'bearish')):
        status, detail = 'supported', row['analysis']
    kind, reason = 'neutral', '报道缺少可归属于该标的的明确方向证据。'
    if published > detected:
        kind, reason = 'followup', '报道晚于异动采样，只作后续跟进。'
    elif published == detected:
        reason = '发布时间与采样相同，无法判断先后。'
    elif not change:
        reason = '缺少有效的异动方向，暂不能比对。'
    elif row.get('scanner_relation') in {'aligned', 'opposed'} and detail and _public_url(row):
        kind = 'supporting' if row['scanner_relation'] == 'aligned' else 'contrary'
        reason = str(detail)[:220]
    elif (status == 'supported' and row.get('direction_eligible') is not False
          and metadata.get('direction_eligible') is not False and score and abs(score) > .04 and detail):
        kind = 'supporting' if change * score > 0 else 'contrary'
        reason = ('与涨跌同向。' if kind == 'supporting' else '与涨跌反向。') + str(detail)[:220]
    elif status == 'mixed':
        reason = '同一报道含相反线索，无法确定净方向。'
    elif status == 'price_only':
        reason = '报道仅复述行情，不作成因证据。'
    return dict(kind=kind, fingerprint=row.get('fingerprint') or '', title=row['title'],
                url=_public_url(row), source=row.get('source') or '', published_at=row['published_at'], reason=reason)


def reverse_verifications(movements, news, *, cutoff):
    """Compare price moves with the same frozen news used by the feed and briefings. No I/O."""
    cutoff = stamp(cutoff)
    if not cutoff:
        raise ValueError('反推验证需要带时区的截止时间')
    latest, grouped = {}, {}
    for move in movements:
        target, detected = _target(move), stamp(move.get('detected_at'))
        if not target or target[0] not in ZONES or not detected or detected > cutoff:
            continue
        if target not in latest or detected > latest[target][0]:
            latest[target] = (detected, move)
    if not latest:
        return []
    for row in news:
        target = _target(row)
        if target in latest:
            grouped.setdefault(target, []).append(row)
    results = []
    for target, (detected, move) in latest.items():
        market, symbol = target
        values = {item['key']: item['value'] for item in calculations(move)}
        change = number(move.get('change_pct'))
        rows = list(grouped.get(target, ()))
        # A scanner may have found a direct article before the main news feed.
        details = move.get('reason_details') or {}
        if move.get('evidence_title') and move.get('evidence_source') and move.get('evidence_published_at'):
            relation = details.get('relation') if details.get('status') == 'linked' else None
            rows.append(dict(market=market, symbol=symbol, title=move['evidence_title'],
                             source=move['evidence_source'], url=move.get('evidence_url'),
                             published_at=move['evidence_published_at'], analysis_summary=details.get('summary'),
                             scanner_relation=relation))
        articles = matching_feed(move, rows, cutoff)
        evidence = [_feed_evidence(row, detected, change if values else None) for row in reversed(articles)]
        support, contrary, follow = (sum(item['kind'] == kind for item in evidence)
                                     for kind in ('supporting', 'contrary', 'followup'))
        missing = []
        if not values:
            missing.append('无有效价格或涨跌幅，无法反推基准。')
        if not support and not contrary:
            missing.append('缺少采样前可判断方向的同标的新闻。')
        status = 'mixed' if support and contrary else 'supporting' if support else 'contrary' if contrary else 'insufficient'
        summary = {'mixed': '正反证据并存，单一消息不能解释全部变动。', 'contrary': '事前证据与行情相反，消息驱动解释受到质疑。',
                   'supporting': '报道与行情方向一致，尚不能确认因果。', 'insufficient': '现有信息不足以解释本次行情。'}[status]
        conclusion = f'采样前同向 {support} 条、反向 {contrary} 条，采样后 {follow} 条。{summary}'
        results.append(dict(market=market, symbol=symbol, name=move.get('name') or symbol,
                            detected_at=move['detected_at'], price=number(move.get('price')) if values else None,
                            change_pct=change, reference_price=values.get('reference_price'),
                            recovery_pct=values.get('reverse_move_pct'), conclusion=conclusion, status=status,
                            evidence=evidence, support_count=support, contrary_count=contrary,
                            followup_count=follow, missing=missing))
    return results


def _quote_valid(row, market, symbol, now):
    if not isinstance(row, dict):
        return False
    try:
        if normalize(market, row.get('symbol', '')) != (market, symbol):
            return False
    except ValueError:
        return False
    moment = stamp(row.get('quote_time'))
    price, change = number(row.get('price')), number(row.get('change_pct'))
    currency = {'CN': 'CNY', 'HK': 'HKD', 'US': 'USD', 'KR': 'KRW'}[market]
    return bool(moment and -60 <= (now-moment).total_seconds() <= 4*86400
                and price is not None and price > 0 and change is not None and change > -100
                and row.get('currency') == currency)


def _movement_period(movement, market):
    """Resolve a real session before treating another quote as contemporaneous."""
    detected = stamp(movement.get('detected_at'))
    zone = ZoneInfo(ZONES[market])
    direct = stamp(movement.get('quote_time'))
    if direct and detected and direct <= detected + timedelta(seconds=60):
        return direct, direct.astimezone(zone).date(), '原异动的行情时间'
    if not detected:
        return None
    try:
        session = _CALENDAR.session(market, detected.astimezone(zone).date())
        if session and session.open <= detected < session.close:
            return detected, session.date, '交易日历确认采样在开盘时段'
        completed = _CALENDAR.last_completed(market, detected)
        return completed.close, completed.date, '交易日历确认采样对应最近已完成交易日'
    except (CalendarUnavailable, ValueError, OverflowError):
        return None


def _business_headline(title):
    # Preserve a concrete reported event even when the direction classifier does
    # not recognize traditional Chinese. A headline is still only a headline.
    cooperation = re.search(r'(?:达成|達成|签署|簽署|深化|宣布).{0,12}(?:合作|協議|协议)|(?:战略|戰略)合作|strategic\s+(?:partnership|collaboration)', title, re.I)
    product = re.search(r'上线|上線|(?:推出|發布|发布).{0,12}(?:产品|產品|平台|系统|系統|模型|版本|软件|軟件|服务|服務)|\blaunch(?:es|ed)?\b.{0,25}\b(?:product|platform|model|service|software|device|iphone)\b', title, re.I)
    return '合作与产品' if cooperation and product else '合作' if cooperation else '产品' if product else ''


def _news_checks(movement, news, context, now):
    detected = stamp(movement.get('detected_at'))
    valid = [row for row in news if stamp(row.get('published_at')) and row.get('id')
             and detected - timedelta(hours=72) <= stamp(row['published_at']) <= now]
    before = [row for row in valid if stamp(row['published_at']) < detected]
    after = [row for row in valid if stamp(row['published_at']) > detected]
    business = [row for row in before if _business_headline(row.get('title', ''))]
    linked = []
    checks = []
    for row in before:
        if row.get('kind'):
            if row['kind'] in {'supporting', 'contrary'}:
                linked.append((row, {'summary': row['reason'],
                                     'relation': 'opposed' if row['kind'] == 'contrary' else 'aligned'}))
            continue
        reason = legacy_movement_reason(movement['market'], movement['symbol'], movement.get('name') or '',
            row.get('title') or '', row.get('url') or '', row.get('source') or '',
            row['published_at'], movement['detected_at'], movement['change_pct'], row.get('excerpt') or '')
        if reason.get('status') == 'linked':
            linked.append((row, reason))
    audit = context.get('news_audit') or []
    attempted = '、'.join(row['source'] for row in audit if row.get('status') != 'disabled')
    if context.get('pending'):
        checks.append(_check('events', '事件与发布时间', 'pending',
            '已完成量价反推，后台正在检索同一标的新闻并比对发布时间。'))
        return checks, linked
    text = f'已检查 {len(valid)} 条同一标的公开标题／摘要，其中 {len(before)} 条发布早于采样、{len(after)} 条晚于采样。'
    simultaneous = len(valid) - len(before) - len(after)
    if simultaneous:
        text += f'另有 {simultaneous} 条与采样同时，无法判断先后。'
    if attempted:
        text += f'检索来源：{attempted}。'
    if not linked and business:
        text += f'其中 {len(business)} 条标题提到合作或产品事件，但现有材料未核实事件发生时间和可量化的经营影响，尚不能确认为本次异动成因。'
    elif not linked:
        text += '这些材料未提供可与本次涨跌对应的实质事件依据，原因仍未核实；行情复述、静态报价页及仅登记标题未被当作成因。'
    else:
        text += f'其中 {len(linked)} 条提供可核对的事件线索，仍未核验公告全文和异动起点。'
    if after:
        text += '晚于采样的报道不作为此前行情的已知诱因。'
    failures = [row['source'] for row in audit if row.get('status') == 'error']
    if failures:
        text += '本轮未返回有效内容的来源：' + '、'.join(failures) + '。'
    checks.append(_check('events', '事件与发布时间', 'limited' if linked or business else 'missing', text, [row['id'] for row in valid]))
    for index, (row, reason) in enumerate(linked[:3]):
        facts = reason.get('fact_summary') or '；'.join(item.get('text', '') for item in reason.get('facts', [])[:2])
        text = (f'《{row["title"]}》：{facts} {reason.get("summary", "")} '
                + reason.get('relation_text', '')
                + ' 本轮取得的是标题／摘要，发布时间早于采样并不能确认事件早于异动起点。')
        checks.append(_check(f'event_{index}', '已取得的事件线索' if reason.get('relation') != 'opposed' else '已取得的反向证据',
                             'conflict' if reason.get('relation') == 'opposed' else 'limited', text, [row['id']]))
    linked_ids = {row['id'] for row, _ in linked}
    unlinked = [row for row in before if row['id'] not in linked_ids]
    unlinked.sort(key=lambda row: not bool(_business_headline(row.get('title', ''))))
    for index, row in enumerate(unlinked[:2]):
        text = f'已取得《{row["title"]}》（{row.get("source", "公开报道")}，{row["published_at"]}）。'
        business_kind = _business_headline(row['title'])
        if business_kind:
            text += (f'报道标题提供{business_kind}线索；若其实际带来新增订单、收入或利润，才可能经盈利预期影响估值。'
                     f'本轮尚未建立合同金额、利润贡献与估值增量的量化对应，也未核实事件实际发生时间，因此不能验证其足以解释（{movement["change_pct"]:+.2f}%）的价格变化，不能把发布时间当作合作或产品实际落地时间。')
        elif re.search(r'觸發市調|触发市调|volatility\s+(?:control|interruption)', row['title'], re.I):
            text += '标题提到市调机制触发，这是波动发生后的交易机制反应，不能反过来作为价格上涨的已证实原因。'
        elif re.search(r'異動股|异动股|股價|股价|shares\s+(?:jump|rise|fall|surge)|stock\s+(?:jump|rise|fall|surge)', row['title'], re.I):
            text += '这份材料主要跟踪价格异动，标题本身没有给出新的经营事件依据。'
        else:
            text += '现有标题／摘要不足以确认具体事件及其对本次价格幅度的影响。'
        text += '本轮未读取公告全文。'
        checks.append(_check(f'reported_{index}', '合作／产品报道线索' if business_kind else '已检索到的材料', 'limited', text, [row['id']]))
    return checks, linked


def automatic_assessment(movement, *, news=(), context=None, now=None):
    now = now or utc_now()
    context = context or {'pending': True}
    market, symbol = normalize(movement['market'], movement['symbol'])
    sources = [_source('M1', '异动行情采样', '行情扫描', published_at=movement['detected_at'], scope='scanner_snapshot')]
    sources.extend({key: value for key, value in row.items() if key not in {'excerpt', 'timing'}} for row in news)
    history, quote_row, benchmark = context.get('history'), context.get('quote'), context.get('benchmark')
    ordinary = bool(history and history.get('instrument_type') == 'EQUITY')
    # Only an explicitly classified ordinary equity receives a PE identity scenario.
    if not history and movement.get('asset_type') in {'stock', 'equity'}:
        ordinary = True
    result = calculations(movement, ordinary_equity=ordinary)
    checks, linked = _news_checks(movement, news, context, now)
    reference_row = quote_row if _quote_valid(quote_row, market, symbol, now) else history if _quote_valid(history, market, symbol, now) else None
    matching = False
    if reference_row:
        sources.append(_source('Q1', '独立行情交叉核对', reference_row.get('source', ''), reference_row.get('source_url', ''), reference_row.get('quote_time')))
        price_delta = (reference_row['price']/movement['price']-1)*100
        change_delta = reference_row['change_pct']-movement['change_pct']
        quote_stamp = stamp(reference_row['quote_time'])
        period = _movement_period(movement, market)
        time_aligned = (period and quote_stamp.astimezone(ZoneInfo(ZONES[market])).date() == period[1]
                        and abs(quote_stamp - period[0]) <= timedelta(minutes=20))
        matching = bool(time_aligned and abs(price_delta) <= .5 and abs(change_delta) <= .5)
        text = (f'{reference_row["source"]} 报价 {reference_row["price"]:,.4f} {reference_row["currency"]}、涨跌（{reference_row["change_pct"]:+.2f}%），'
                f'来源时间 {reference_row["quote_time"]}；与采样价格偏差（{price_delta:+.2f}%）、涨跌差 {change_delta:+.2f} 个百分点。')
        prior = number(reference_row.get('previous_close'))
        if prior is not None and prior > 0:
            text += f'该源同时返回前收盘 {prior:,.4f} {reference_row["currency"]}。'
        if period:
            text += f'原异动对应行情交易日 {period[1].isoformat()}；采样时点 {movement["detected_at"]}（{period[2]}）。'
        else:
            text += '原异动未提供可核实行情时间，且交易日历未能确认对应交易期。'
        text += '两份快照数值接近，仍不能单凭报价排除公司行动。' if matching else '两份快照未对齐；可能涉及采样时差或基准差异，本轮不把独立报价替换成原异动的价格，也不计算其市场超额涨跌。'
        checks.append(_check('quote', '独立报价核对', 'verified' if matching else 'conflict', text, ['M1', 'Q1']))
    else:
        checks.append(_check('quote', '独立报价核对', 'pending' if context.get('pending') else 'missing',
            '正在请求独立报价和来源时间。' if context.get('pending') else f'已请求{context.get("quote_attempt", "独立行情源")}及 Yahoo Finance，未取得代码、币种、价格和时间均可核验的报价；基准价暂保留为反推值。'))
    if history:
        sources.append(_source('H1', '近一个月日线与拆并股记录', 'Yahoo Finance', history.get('source_url', ''), history.get('quote_time'), 'chart_events'))
        splits = history.get('splits') or []
        text = ('该来源近一个月返回拆并股记录：' + '；'.join(f'{row["date"]} 比例 {row["ratio"]}' for row in splits)
                + '。不能直接把未复权价格变化解释为经营变化。') if splits else '已查询 Yahoo Finance 近一个月日线附带的公司行动字段，本次未返回拆并股记录。该来源未返回不等于交易所确认不存在，尚不能排除配股、除权或其他价格基准变化。'
        checks.append(_check('corporate_actions', '价格基准与公司行动', 'conflict' if splits else 'limited', text, ['H1']))
    else:
        checks.append(_check('corporate_actions', '价格基准与公司行动', 'pending' if context.get('pending') else 'missing',
            '正在查询近一个月日线及拆并股事件。' if context.get('pending') else '已请求 Yahoo Finance 近一个月日线及拆并股字段，本轮未取得有效结果，拆并股／除权对价格基准的影响尚不能排除。'))
    benchmark_stamp = stamp(benchmark.get('quote_time')) if benchmark else None
    benchmark_valid = bool(benchmark and benchmark.get('symbol') == BENCHMARKS[market][0]
                           and number(benchmark.get('change_pct')) is not None and benchmark_stamp
                           and -60 <= (now-benchmark_stamp).total_seconds() <= 4*86400)
    if benchmark_valid:
        sources.append(_source('B1', BENCHMARKS[market][1] + '行情', benchmark.get('source', ''), benchmark.get('source_url', ''), benchmark.get('quote_time')))
    same_day = bool(benchmark_valid and reference_row and stamp(benchmark['quote_time']).astimezone(ZoneInfo(ZONES[market])).date()
                    == stamp(reference_row['quote_time']).astimezone(ZoneInfo(ZONES[market])).date())
    time_gap = abs((stamp(benchmark['quote_time']) - stamp(reference_row['quote_time'])).total_seconds()) if same_day else None
    extended = movement.get('movement_type') == 'extended_price' or movement.get('session') in {'pre', 'post', 'overnight', 'pre_market', 'post_market'}
    if same_day and time_gap <= 20*60 and matching and not extended:
        excess = movement['change_pct']-benchmark['change_pct']
        text = (f'行情交易日 {period[1].isoformat()}，{BENCHMARKS[market][1]} 涨跌（{benchmark["change_pct"]:+.2f}%），标的采样涨跌（{movement["change_pct"]:+.2f}%），'
                f'算术差为 {excess:+.2f} 个百分点，两份对照报价时间相差 {time_gap/60:.1f} 分钟。这是大盘对照，不是同行排名，也不是已验证的事件贡献。')
        checks.append(_check('benchmark', '同期市场对照', 'verified', text, ['M1', 'Q1', 'B1']))
    else:
        text = '正在取得同一交易日市场指数对照。' if context.get('pending') else (
            '已取得市场指数，但原异动与独立报价未对齐、对照时间相差超过20分钟、交易日不同或属于盘外时段，未将不同时间口径相减。' if benchmark_valid else
            f'已请求 {context.get("benchmark_attempt", BENCHMARKS[market][1])}，本轮未取得可核验的同期指数涨跌。')
        checks.append(_check('benchmark', '同期市场对照', 'pending' if context.get('pending') else 'missing', text, ['B1'] if benchmark_valid else []))
    checks.append(_check('limits', '本轮测算边界', 'limited',
        '当前输入没有同口径同行收益、逐笔买卖方向、买卖价差和实际参与者资料；量能倍数不能证明净流入、机构买入或逼空。后续采样可重新计算价格与基准差，不能把价格延续本身当作成因验证。', ['M1']))
    business_count = sum(1 for row in checks if row['label'] == '合作／产品报道线索')
    conclusion = ('已按本次采样自动算出价格基准、恢复幅度和量能差，正在补充公开证据核对。' if context.get('pending') else
                  f'已完成量价反推及公开来源核对，取得 {len(linked)} 条实质事件线索。' if linked else
                  f'已取得 {business_count} 条合作／产品报道线索并完成量价反推；尚无可量化经营影响证明其足以解释本次幅度，原因仍未核实。' if business_count else
                  '已完成量价反推及公开来源核对；尚未取得足以解释本次幅度的实质事件证据，原因仍未核实。')
    return {'method': 'automatic', 'complete': not context.get('pending', False), 'as_of': iso_utc(now),
            'conclusion': conclusion, 'calculations': result, 'checks': checks, 'sources': sources,
            'facts': [], 'hypotheses': []}
