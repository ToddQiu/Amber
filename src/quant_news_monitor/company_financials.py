"""Dated mainland company statements for gaps in same-industry research."""

from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import datetime, timezone
import re

from .instrument_fundamentals import _day, _rows, _value


FINANCIAL_FIELDS = ('revenue_growth', 'net_margin', 'roe', 'leverage', 'fcf_margin')
_FIELDS = FINANCIAL_FIELDS
_SOURCE = '东方财富 · 业绩报表'


def _company(row):
    symbol = row.get('symbol', '')
    return (row.get('market') == 'CN' and row.get('asset_type') == 'stock'
            and isinstance(symbol, str) and re.fullmatch(r'\d{6}\.(SS|SZ|BJ)', symbol)
            and row.get('target') == 'CN:' + symbol
            and not symbol.startswith(('180', '508', '204')))


def _statement(symbol, today, report='RPT_LICO_FN_CPD', date_field='REPORTDATE', period=None):
    code, exchange = symbol.split('.')
    provider_symbol = f"{code}.{'SH' if exchange == 'SS' else exchange}"
    qualified = []
    for row in _rows(report, code, date_field, 8):
        end, filed = _day(row.get(date_field)), _day(row.get('NOTICE_DATE'))
        if (row.get('SECURITY_CODE') == code and row.get('SECUCODE') == provider_symbol
                and end and filed and end <= filed <= today
                and end[5:] in {'03-31', '06-30', '09-30', '12-31'}
                and (period is None or end == period)):
            qualified.append((end, filed, row))
    if not qualified:
        raise ValueError('未取得身份、报告期与披露日期均可核验的财务报表')
    return max(qualified, key=lambda item: item[:2])


def supplement_company_financials(rows, target, *, now=None):
    """Attach dated statements to every mainland company's comparable cohort.

    The affected industry cohort switches its financial fields to dated statements.
    A failed field remains absent rather than silently retaining a TTM value.
    Each company's actual report period is preserved for the peer engine's
    same-period guard; no period, P/E or payout ratio is inferred.
    """
    result = deepcopy(rows)
    own = next((row for row in result if row.get('target') == target), None)
    if not own or not _company(own) or not own.get('industry'):
        return result, []

    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    stamp, today = current.isoformat(), current.date().isoformat()
    cohort = [row for row in result if _company(row) and row.get('industry') == own['industry']]
    symbols = list(dict.fromkeys(row['symbol'] for row in cohort))

    def fetch(symbol):
        try:
            statement = _statement(symbol, today)
        except Exception as exc:
            return symbol, (None, {}, [f'CN:{symbol} 累计财务补源失败：{str(exc)[:160]}'])
        supplements, errors = {}, []
        for name, report in (('balance', 'RPT_DMSK_FN_BALANCE'), ('cashflow', 'RPT_DMSK_FN_CASHFLOW')):
            try:
                supplements[name] = _statement(symbol, today, report, 'REPORT_DATE', statement[0])
            except Exception as exc:
                errors.append(f'CN:{symbol} {"资产负债表" if name == "balance" else "现金流量表"}同期补源失败：{str(exc)[:160]}')
        return symbol, (statement, supplements, errors)

    with ThreadPoolExecutor(max_workers=2) as pool:
        fetched = dict(pool.map(fetch, symbols))

    errors = [error for _, _, failures in fetched.values() for error in failures]
    for row in cohort:
        statement, supplements, failures = fetched[row['symbol']]
        code = row['symbol'].split('.')[0]
        url = f'https://data.eastmoney.com/notices/stock/{code}.html'
        row.update({field: None for field in _FIELDS})
        facts = {'source': _SOURCE, 'source_url': url, 'as_of': stamp,
                 'fields': list(_FIELDS), 'status': 'unavailable' if statement is None else 'ready'}
        row['financial_supplement'] = facts
        if statement is None:
            facts['error'] = failures[0]
            continue
        period, filed, raw = statement
        source_values = {key: _value(raw.get(key)) for key in
                         ('TOTAL_OPERATE_INCOME', 'PARENT_NETPROFIT', 'YSTZ', 'BASIC_EPS', 'WEIGHTAVG_ROE')}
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
        if source_values['WEIGHTAVG_ROE'] is not None:
            row['roe'] = {**meta, 'value': source_values['WEIGHTAVG_ROE'],
                          'label': '加权ROE(累计)', 'basis': '加权平均净资产收益率(累计，%)',
                          'provider_field': 'RPT_LICO_FN_CPD.WEIGHTAVG_ROE'}
        for name, (_, supplement_filed, values) in supplements.items():
            supplement_source = '东方财富 · ' + ('资产负债表' if name == 'balance' else '现金流量表')
            supplement_meta = {**meta, 'filing_date': max(filed, supplement_filed),
                               'source': supplement_source}
            if name == 'balance':
                liabilities, equity = (_value(values.get(key)) for key in ('TOTAL_LIABILITIES', 'TOTAL_EQUITY'))
                facts['source_values'].update(TOTAL_LIABILITIES=liabilities, TOTAL_EQUITY=equity)
                ratio = _value(liabilities / equity) if liabilities is not None and liabilities >= 0 and equity is not None and equity > 0 else None
                if ratio is not None:
                    row['leverage'] = {**supplement_meta, 'value': ratio,
                                       'currency': 'ratio', 'period_start': period,
                                       'label': '负债/权益(含非付息负债)',
                                       'basis': '期末总负债/总权益(含非付息负债，倍)',
                                       'provider_field': 'RPT_DMSK_FN_BALANCE.TOTAL_LIABILITIES/TOTAL_EQUITY'}
            else:
                operating, capex = (_value(values.get(key)) for key in ('NETCASH_OPERATE', 'CONSTRUCT_LONG_ASSET'))
                facts['source_values'].update(NETCASH_OPERATE=operating, CONSTRUCT_LONG_ASSET=capex)
                margin = _value((operating - capex) / revenue * 100) if operating is not None and capex is not None and capex >= 0 and revenue is not None and revenue > 0 else None
                if margin is not None:
                    row['fcf_margin'] = {**supplement_meta, 'value': margin,
                                        'label': '自由现金流率(累计)',
                                        'basis': '自由现金流率(累计，%)：(经营现金净额-购建长期资产现金)/营业总收入',
                                        'provider_field': '(RPT_DMSK_FN_CASHFLOW.NETCASH_OPERATE-CONSTRUCT_LONG_ASSET)/RPT_LICO_FN_CPD.TOTAL_OPERATE_INCOME*100'}
        if failures:
            facts['errors'] = failures
        missing = [field for field in _FIELDS if row[field] is None]
        if missing:
            facts['status'] = 'partial'
            facts['missing_fields'] = missing
            message = f"{row['target']} 累计财务报表缺少有效字段：{', '.join(missing)}"
            if message not in errors:
                errors.append(message)
    return result, errors

