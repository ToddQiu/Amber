"""Dated mainland company statements for gaps in same-industry research."""

from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import datetime, timezone
import re

from .instrument_fundamentals import _day, _rows, _value


_FIELDS = ('revenue_growth', 'net_margin')
_SOURCE = '东方财富 · 业绩报表'


def _company(row):
    symbol = row.get('symbol', '')
    return (row.get('market') == 'CN' and row.get('asset_type') == 'stock'
            and isinstance(symbol, str) and re.fullmatch(r'\d{6}\.(SS|SZ|BJ)', symbol)
            and row.get('target') == 'CN:' + symbol
            and not symbol.startswith(('180', '508', '204')))


def _statement(symbol, today):
    code, exchange = symbol.split('.')
    provider_symbol = f"{code}.{'SH' if exchange == 'SS' else exchange}"
    qualified = []
    for row in _rows('RPT_LICO_FN_CPD', code, 'REPORTDATE', 8):
        end, filed = _day(row.get('REPORTDATE')), _day(row.get('NOTICE_DATE'))
        if (row.get('SECURITY_CODE') == code and row.get('SECUCODE') == provider_symbol
                and end and filed and end <= filed <= today
                and end[5:] in {'03-31', '06-30', '09-30', '12-31'}):
            qualified.append((end, filed, row))
    if not qualified:
        raise ValueError('未取得身份与披露日期均可核验的累计财务报表')
    return max(qualified, key=lambda item: item[:2])


def supplement_company_financials(rows, target, *, now=None):
    """Return copied rows and errors; activate only for a CN target's financial gap.

    The affected industry cohort switches both fields to cumulative statements.
    A failed field remains absent rather than silently retaining a TTM value.
    Each company's actual report period is preserved for the peer engine's
    same-period guard; no period, P/E or payout ratio is inferred.
    """
    result = deepcopy(rows)
    own = next((row for row in result if row.get('target') == target), None)
    if (not own or not _company(own) or not own.get('industry')
            or all(isinstance(own.get(field), dict)
                   and _value(own[field].get('value')) is not None for field in _FIELDS)):
        return result, []

    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    stamp, today = current.isoformat(), current.date().isoformat()
    cohort = [row for row in result if _company(row) and row.get('industry') == own['industry']]
    symbols = list(dict.fromkeys(row['symbol'] for row in cohort))

    def fetch(symbol):
        try:
            return symbol, _statement(symbol, today), None
        except Exception as exc:
            return symbol, None, f'CN:{symbol} 累计财务补源失败：{str(exc)[:160]}'

    with ThreadPoolExecutor(max_workers=2) as pool:
        fetched = {symbol: (statement, error) for symbol, statement, error in pool.map(fetch, symbols)}

    errors = [error for _, error in fetched.values() if error]
    for row in cohort:
        statement, error = fetched[row['symbol']]
        code = row['symbol'].split('.')[0]
        url = f'https://data.eastmoney.com/notices/stock/{code}.html'
        row.update({field: None for field in _FIELDS})
        facts = {'source': _SOURCE, 'source_url': url, 'as_of': stamp,
                 'fields': list(_FIELDS), 'status': 'unavailable' if error else 'ready'}
        row['financial_supplement'] = facts
        if error:
            facts['error'] = error
            continue
        period, filed, raw = statement
        source_values = {key: _value(raw.get(key)) for key in
                         ('TOTAL_OPERATE_INCOME', 'PARENT_NETPROFIT', 'YSTZ', 'BASIC_EPS')}
        facts.update(report_period=period, report_start=period[:4] + '-01-01',
                     filing_date=filed, period_basis='累计', currency='CNY', source_values=source_values)
        meta = {'currency': 'percent', 'as_of': stamp, 'period': period,
                'period_start': period[:4] + '-01-01', 'filing_date': filed,
                'date_kind': 'financial_statement', 'source': _SOURCE, 'source_url': url}
        growth = source_values['YSTZ']
        if growth is not None:
            row['revenue_growth'] = {**meta, 'value': growth,
                                     'label': '收入同比增长率(累计)', 'basis': '累计收入同比增长(%)',
                                     'provider_field': 'RPT_LICO_FN_CPD.YSTZ'}
        revenue, profit = source_values['TOTAL_OPERATE_INCOME'], source_values['PARENT_NETPROFIT']
        if revenue is not None and revenue > 0 and profit is not None:
            margin = _value(profit / revenue * 100)
            if margin is not None:
                row['net_margin'] = {**meta, 'value': margin,
                                     'label': '归母净利率(累计)',
                                     'basis': '归母净利率(累计，%)：归母净利润/营业总收入',
                                     'provider_field': 'RPT_LICO_FN_CPD.PARENT_NETPROFIT/TOTAL_OPERATE_INCOME*100'}
        missing = [field for field in _FIELDS if row[field] is None]
        if missing:
            facts['status'] = 'partial'
            facts['missing_fields'] = missing
            message = f"{row['target']} 累计财务报表缺少有效字段：{', '.join(missing)}"
            if message not in errors:
                errors.append(message)
    return result, errors
