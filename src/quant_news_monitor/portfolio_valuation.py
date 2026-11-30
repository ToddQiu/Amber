"""Public PE-TTM reference ranges shared by the portfolio views."""
from __future__ import annotations

from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
import json
import math
from threading import Lock
from time import monotonic
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from .security_master import cached_identity, normalize


MARKETS = {
    'CN': ('china', 'CNY', {'SSE': '.SS', 'SZSE': '.SZ', 'BSE': '.BJ'}),
    'HK': ('hongkong', 'HKD', {'HKEX': ''}),
    'US': ('america', 'USD', {'NASDAQ': '', 'NYSE': '', 'AMEX': ''}),
    'KR': ('korea', 'KRW', {'KRX': ''}),
}
NON_COMPANIES = {'fund', 'etf', 'etn', 'leveraged_etf', 'inverse_etf', 'reit', 'reverse_repo', 'bond', 'index', 'preferred'}
FIELDS = ('name', 'industry', 'close', 'price_earnings_ttm', 'earnings_per_share_diluted_ttm',
          'currency', 'is_primary', 'market_cap_basic')
EASTMONEY = 'https://datacenter-web.eastmoney.com/api/data/v1/get?'


def _number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def company_market(position):
    market = position.get('market')
    symbol = str(position.get('symbol', ''))
    if (market not in MARKETS or position.get('asset_type') in NON_COMPANIES
            or market == 'CN' and symbol.startswith(('15', '180', '20', '50', '51', '52', '56', '58'))):
        return None
    if market == 'US':
        from .etf_sources import ISSUER_FUNDS, ISHARES, SPDR
        if symbol in ISSUER_FUNDS or symbol in ISHARES or symbol in SPDR:
            return None
    return market


def _symbol(market, code):
    _, symbol = normalize(market, code)
    return symbol.split('.')[0] if market == 'KR' else symbol


def fetch_market(market):
    if market == 'CN':
        return fetch_a_shares()
    region, currency, exchanges = MARKETS[market]
    end = 12000
    payload = {'columns': FIELDS, 'range': [0, end], 'sort': {'sortBy': 'name', 'sortOrder': 'asc'}, 'filter': [
        {'left': 'active_symbol', 'operation': 'equal', 'right': True},
        {'left': 'type', 'operation': 'equal', 'right': 'stock'},
        {'left': 'typespecs', 'operation': 'has', 'right': ['common']},
        {'left': 'exchange', 'operation': 'in_range', 'right': list(exchanges)},
        {'left': 'currency', 'operation': 'equal', 'right': currency},
    ]}
    request = Request(f'https://scanner.tradingview.com/{region}/scan', data=json.dumps(payload).encode(),
                      headers={'Content-Type': 'application/json', 'User-Agent': 'Mozilla/5.0',
                               'Origin': 'https://www.tradingview.com'})
    with urlopen(request, timeout=12) as response:
        raw = response.read(4_000_001)
    if len(raw) > 4_000_000:
        raise ValueError('PE-TTM 来源响应过大')
    data = json.loads(raw)
    rows = data.get('data') or []
    if not rows or data.get('totalCount', 0) > len(rows):
        raise ValueError('PE-TTM 市场样本未完整返回')
    return market_snapshot(market, rows, datetime.now(timezone.utc).isoformat())


def _eastmoney_valuation(**parameters):
    query = urlencode({'reportName': 'RPT_VALUEANALYSIS_DET', 'source': 'WEB', 'client': 'WEB',
                       'pageNumber': 1, **parameters})
    request = Request(EASTMONEY + query, headers={'User-Agent': 'Mozilla/5.0', 'Referer': 'https://data.eastmoney.com/'})
    with urlopen(request, timeout=12) as response:
        raw = response.read(4_000_001)
    if len(raw) > 4_000_000:
        raise ValueError('A股 PE-TTM 响应过大')
    result = json.loads(raw).get('result') or {}
    if not result.get('data'):
        raise ValueError('未取得 A 股估值数据')
    return result


def fetch_a_shares():
    calendar = _eastmoney_valuation(columns='TRADE_DATE', pageSize=1, sortColumns='TRADE_DATE', sortTypes=-1)
    day = date.fromisoformat(calendar['data'][0]['TRADE_DATE'][:10])
    today = datetime.now(timezone(timedelta(hours=8))).date()
    if not today - timedelta(days=14) <= day <= today:
        raise ValueError('A 股 PE-TTM 数据日期异常')
    data = _eastmoney_valuation(columns='SECURITY_CODE,SECUCODE,BOARD_NAME,PE_TTM,CLOSE_PRICE,TRADE_DATE,TOTAL_MARKET_CAP',
                               pageSize=12000, sortColumns='SECUCODE', sortTypes=1, filter=f"(TRADE_DATE='{day.isoformat()}')")
    if data.get('count') != len(data['data']):
        raise ValueError('A 股行业样本未完整返回')
    rows = []
    for row in data['data']:
        code, _, suffix = row['SECUCODE'].partition('.')
        exchange = {'SH': 'SSE', 'SZ': 'SZSE', 'BJ': 'BSE'}.get(suffix)
        if exchange and row['SECURITY_CODE'] == code and row['TRADE_DATE'][:10] == day.isoformat():
            rows.append({'s': f'{exchange}:{code}', 'd': [code, row['BOARD_NAME'], row['CLOSE_PRICE'],
                         row['PE_TTM'], None, 'CNY', True, row['TOTAL_MARKET_CAP']]})
    return market_snapshot('CN', rows, day.isoformat(), source='东方财富')


def market_snapshot(market, rows, as_of, *, source='TradingView'):
    _, currency, exchanges = MARKETS[market]
    companies, ambiguous = {}, set()
    for row in rows:
        exchange, _, code = row['s'].partition(':')
        if exchange not in exchanges or len(row['d']) != len(FIELDS):
            continue
        name, industry, price, pe, eps, unit, primary, cap = row['d']
        if name != code or unit != currency:
            continue
        try:
            symbol = _symbol(market, code + exchanges[exchange])
        except ValueError:
            continue
        if symbol in companies:
            ambiguous.add(symbol)
        point = {'symbol': symbol, 'industry': industry, 'price': price, 'pe': pe, 'cap': cap,
                 'negative_earnings': _number(eps) and eps <= 0,
                 'primary': primary is True, 'ticker': f'{exchange}-{code}'}
        companies[symbol] = point
    for symbol in ambiguous:
        del companies[symbol]
    industries = defaultdict(list)
    for point in companies.values():
        if point['primary'] and point['industry'] and _number(point['pe']) and point['pe'] > 0 and not point['negative_earnings']:
            industries[point['industry']].append((point['pe'], point['symbol']))
    if not companies:
        raise ValueError('PE-TTM 未取得可核验证券')
    return {'as_of': as_of, 'currency': currency, 'companies': companies, 'industries': dict(industries), 'source': source}


def _quartile(values, fraction):
    index = (len(values) - 1) * fraction
    lower, upper = math.floor(index), math.ceil(index)
    return values[lower] + (values[upper] - values[lower]) * (index - lower)


def estimate(position, snapshots):
    market = company_market(position)
    if not market:
        return {'status': 'unsupported', 'basis': '此类标的不适用公司 PE‑TTM 估值'}
    snapshot = snapshots.get(market)
    if not snapshot:
        return {'status': 'waiting', 'basis': '等待 PE‑TTM 来源更新'}
    symbol = _symbol(market, position['symbol'])
    point = snapshot['companies'].get(symbol)
    if not point and (cached_identity(market, position['symbol']) or {}).get('asset_type') in NON_COMPANIES:
        return {'status': 'unsupported', 'basis': '此类标的不适用公司 PE‑TTM 估值'}
    if not point or position.get('currency') != snapshot['currency']:
        return {'status': 'missing', 'basis': '未取得代码及币种匹配的普通股 PE‑TTM'}
    pe, price = point['pe'], point['price']
    source = snapshot['source']
    url = (f'https://data.eastmoney.com/gzfx/detail/{symbol.split(".")[0]}.html' if source == '东方财富'
           else f"https://www.tradingview.com/symbols/{point['ticker']}/financials-overview/")
    details = {'as_of': snapshot['as_of'], 'currency': snapshot['currency'], 'source': source, 'source_url': url}
    if point['negative_earnings'] or _number(pe) and pe <= 0:
        return {**details, 'status': 'unsupported', 'basis': '近十二个月每股盈利非正'}
    if not (_number(pe) and pe > 0 and _number(price) and price > 0):
        return {**details, 'status': 'missing', 'basis': '缺少有效 PE‑TTM 或同源价格'}
    eps = price / pe
    candidates = [(multiple, snapshot['companies'][other]['cap']) for multiple, other in
                  snapshot['industries'].get(point['industry'], []) if other != symbol]
    cap = point['cap']
    comparable = [(multiple, size) for multiple, size in candidates if _number(size) and size > 0]
    if _number(cap) and cap > 0 and len(comparable) >= 3:
        comparable.sort(key=lambda pair: abs(math.log(pair[1]) - math.log(cap)))
        peers = sorted(multiple for multiple, _ in comparable[:8])
        sample = '市值最接近的'
    else:
        peers = sorted(multiple for multiple, _ in candidates)
        sample = ''
    low_pe, high_pe = (_quartile(peers, .25), _quartile(peers, .75)) if len(peers) >= 3 else (pe, pe)
    relative = high_pe > low_pe
    if relative:
        basis = f"同市场「{point['industry']}」中{sample} {len(peers)} 只盈利普通股的 PE‑TTM 第25至75百分位，排除本股。"
    else:
        low_pe, high_pe = pe * .8, pe * 1.2
        basis = f"独立倍数区间不足（同行样本 {len(peers)} 只），采用本股 PE‑TTM 上下浮动 20% 的敏感性情景。"
    low, high = eps * low_pe, eps * high_pe
    if not (_number(low) and _number(high) and 0 < low < high):
        return {**details, 'status': 'missing', 'basis': '同源数据不能形成有效估值区间'}
    return {**details, 'status': 'ready', 'method': 'peer' if relative else 'sensitivity',
            'low': low, 'high': high, 'pe': pe, 'eps': eps,
            'low_pe': low_pe, 'high_pe': high_pe, 'peer_count': len(peers),
            'basis': f"隐含每股盈利 {eps:.4f} {snapshot['currency']} = 同源价格 {price:.4f} ÷ PE‑TTM {pe:.2f} 倍。{basis}每股区间 = 隐含每股盈利 × {low_pe:.2f}–{high_pe:.2f} 倍。"}


_snapshots = {}
_next_check = {}
_lock = Lock()
_worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix='portfolio-valuation')


def _refresh(market):
    try:
        snapshot = fetch_market(market)
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        with _lock:
            _next_check[market] = monotonic() + 300
    else:
        with _lock:
            _snapshots[market] = snapshot
            _next_check[market] = monotonic() + 6 * 3600


def valuation_snapshots(positions, *, refresh=True):
    markets = {company_market(row) for row in positions} - {None}
    with _lock:
        for market in sorted(markets):
            if refresh and monotonic() >= _next_check.get(market, 0):
                _next_check[market] = float('inf')
                _worker.submit(_refresh, market)
        return {market: _snapshots[market] for market in markets if market in _snapshots}
