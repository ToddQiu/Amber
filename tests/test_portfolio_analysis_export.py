from datetime import datetime, timezone
from io import BytesIO
import json
import threading
from types import SimpleNamespace
from urllib.error import HTTPError
from urllib.parse import unquote
from urllib.request import Request, urlopen
from unittest.mock import Mock, patch

from openpyxl import load_workbook
import pytest

from quant_news_monitor.portfolio_analysis_export import build_analysis_workbook
from quant_news_monitor.portfolio_analysis_pdf import build_analysis_pdf
from quant_news_monitor.portfolio_export import MIME_TYPE
from quant_news_monitor.portfolio_research import PortfolioResearch
from quant_news_monitor.webapp import DashboardServer


STAMP = datetime(2026, 11, 9, 8, 0, tzinfo=timezone.utc)
BOOK = 'a' * 32
ACCOUNT = {'id': BOOK, 'name': '�������', 'base_currency': 'HKD', 'positions': [
    {'market': 'US', 'symbol': 'AAPL', 'name': '=Apple'},
    {'market': 'US', 'symbol': 'MSFT', 'name': 'Microsoft'},
]}


def packet():
    pair = {'a': 'US:AAPL', 'b': 'US:MSFT', 'correlation': .81, 'samples': 250,
            'from': '2024-12-31', 'to': '2025-12-31'}
    return {'portfolio_id': BOOK, 'year': 2025, 'performance': {
        'year': 2025, 'status': 'available', 'annualReturn': 10, 'maxDrawdown': -6, 'volatility': 12,
        'averageCorrelation': .81, 'medianCorrelation': .81, 'cashWeight': .1, 'validPairs': 1,
        'targets': [{'target': 'US:AAPL', 'currency': 'USD', 'value': 400, 'source': '������Դ'},
                    {'target': 'US:MSFT', 'currency': 'USD', 'value': 500, 'source': '������Դ'}],
        'weights': [{'target': 'US:AAPL', 'weight': .4}, {'target': 'US:MSFT', 'weight': .5}],
        'pairs': [pair], 'matrix': [[1, .81], [.81, 1]],
        'path': [{'date': '2024-12-31', 'value': 1, 'change': 0, 'drawdown': 0},
                 {'date': '2025-12-31', 'value': 1.1, 'change': 10, 'drawdown': 0}],
    }, 'risk': {'correlations': [{**pair, 'correlation': None, 'samples': 2, 'reason': '��������'}],
                'total': 1000, 'max': 50, 'top5': 90, 'cash': 10, 'coverage': {'valued': 2, 'sector': 100},
                'sector': [{'name': '����', 'value': 900, 'weight': 90, 'missing': 0}]},
        'diagnosis': [{'title': '���жȷ���', 'fact': 'ǰ���ֲ�ռ��90%', 'meaning': '���ռ���', 'action': '����'}],
        'context': {'risk_window': 120, 'observed_at': STAMP.isoformat(), 'quote_as_of': STAMP.isoformat()}}


def workbook_values(book):
    return {row[0]: row[1] for row in book['��Ϸ���'].iter_rows(min_row=2, values_only=True)}


def test_report_has_numeric_workbook_values_and_missing_pairs():
    name, data = build_analysis_workbook(ACCOUNT, packet(), captured_at=STAMP)
    assert name == 'STock-�������-2025����Ϸ���-20261109-160000.xlsx'
    book = load_workbook(BytesIO(data))
    summary = workbook_values(book)
    assert summary['ͳ�����'] == 2025
    assert summary['ģ��������'] == .1
    assert summary['���س�'] == -.06
    assert summary['�껯������'] == .12
    assert summary['�ֲ�ƽ�����ϵ��'] == .81
    assert summary['����سֲֶ���'] == 1
    assert summary['�������ɼ�ʱ�䣨����ʱ�䣩'] == datetime(2026, 11, 9, 16)
    assert book['�������Ծ���']['C2'].value == .81
    assert book['��������']['J2'].value == '�������'
    assert book['��������']['A3'].value == '120�մ���'
    assert book['��������']['F3'].value is None
    assert book['��������']['K3'].value == '��������'
    assert book['���Ȩ������Դ']['B2'].value == '=Apple'
    assert book['���Ȩ������Դ']['B2'].data_type == 's'
    assert book['���Ȩ������Դ']['E2'].value == .4
    assert book['ģ�⾻ֵ']['C2'].value == 0
    assert book['�ʲ�����']['D2'].value == .9
    assert book['������']['A3'].value == '���жȷ���'


def test_missing_year_preserves_coverage_without_inventing_metrics():
    payload = packet()
    payload['context'] = {}
    payload['performance'].update(status='unavailable', annualReturn=None, maxDrawdown=None, volatility=None,
                                  averageCorrelation=None, matrix=[[None, None], [None, None]], path=[],
                                  weights=[], issues=['��ѡ����δȡ����Ч��Ȩ����'])
    _, data = build_analysis_workbook(ACCOUNT, payload, captured_at=STAMP)
    book = load_workbook(BytesIO(data))
    summary = workbook_values(book)
    assert '����' in summary['��ȷ���״̬']
    assert summary['ģ��������'] is None
    assert summary['��ֵ���Ǳ����'] == 2
    assert book['�������Ծ���']['C2'].value is None
    assert any(row[2] == '��ѡ����δȡ����Ч��Ȩ����' for row in book['��Ϸ���'].values)


@pytest.mark.parametrize('market,symbol,english,chinese', [
    ('CN', '601169.SS', 'Bank of Beijing', '��������'),
    ('HK', '0700.HK', 'Tencent Holdings', '��Ѷ�ع�'),
])
def test_export_uses_market_language_names_without_changing_account(market, symbol, english, chinese):
    target = market + ':' + symbol
    payload = json.loads(json.dumps(packet()).replace('US:AAPL', target))
    payload['holdings'] = [{'target': target, 'name': chinese}, {'target': 'US:MSFT', 'name': '΢��'}]
    payload['risk']['largest'] = [{'target': target, 'name': english, 'value': 400, 'weight': 40}]
    account = {**ACCOUNT, 'positions': [{'market': market, 'symbol': symbol, 'name': english},
                                      {'market': 'US', 'symbol': 'MSFT', 'name': 'Microsoft'}]}
    _, data = build_analysis_workbook(account, payload, captured_at=STAMP)
    book = load_workbook(BytesIO(data))
    assert book['���Ȩ������Դ']['B2'].value == chinese
    assert book['���Ȩ������Դ']['B3'].value == 'Microsoft'
    assert book['��������']['C2'].value == chinese
    assert book['�ֲ�����Դ']['B2'].value == chinese
    assert any(row[1] == chinese for row in book['�ʲ�����'].iter_rows(min_row=2, values_only=True))
    assert account['positions'][0]['name'] == english


def test_export_collects_selected_year_and_latest_rolling_inputs():
    ledger = Mock(inputs=Mock(return_value={'items': []}))
    account = {**ACCOUNT, 'positions': [*ACCOUNT['positions'], {'market': 'CN', 'symbol': '515000.SS', 'asset_type': 'stock'}]}
    state = SimpleNamespace(config_store=Mock(read=Mock(return_value={'portfolios': [account]})), research_ledger=ledger)
    research = PortfolioResearch(state, BOOK)

    def history(target, year, *, now, recent=False):
        if not recent and target == 'US:MSFT':
            raise OSError('����Դ�ݲ�����')
        return {'points': [{'time': '2025-12-31', 'close': 1, 'adjusted_close': 1}],
                'source': '��Ȩ����', 'currency': 'USD', 'year': year}

    with patch('quant_news_monitor.portfolio_research.fetch_performance_history', side_effect=history), \
         patch('quant_news_monitor.portfolio_research._export_fund_disclosure', return_value=(
             {'investment_focus': '�Ƽ���ͷָ��'}, {'holdings': [{'name': '��¶���'}], 'partial': True})), \
         patch('quant_news_monitor.etf_research.latest_holdings', return_value={'payload': {'funds': {}}}):
        snapshot = research.prepare_analysis_export(2025)
    assert snapshot['portfolio_id'] == BOOK
    assert snapshot['performance']['year'] == 2025
    assert set(snapshot['performance']['histories']) == {'US:AAPL', 'CN:515000.SS'}
    assert 'US:MSFT' in snapshot['performance']['errors'][0]
    assert set(snapshot['histories']) == {'US:AAPL', 'US:MSFT', 'CN:515000.SS'}
    assert snapshot['funds']['CN:515000.SS']['partial']
    ledger.observe.assert_not_called()


def test_report_exports_detail_and_separates_partial_interval_from_annual_return():
    payload = packet()
    payload['performance'].update(status='partial', to='2025-12-31')
    payload['performance']['from'] = '2025-02-01'
    payload['holdings'] = [{'target': 'US:AAPL', 'price': 100, 'value': 400, 'description': '���ѵ���',
                            'quote_source': '����������', 'quote_time': STAMP.isoformat()}]
    payload['fx'] = [{'pair': 'USD_HKD', 'price': 7.8, 'source': '���Դ', 'status': 'live'}]
    payload['exposure'] = {'overlaps': [{'name': '��ͬ���', 'value': 50, 'weight': 5, 'origins': ['US:AAPL']}],
                           'unknown': ['�ײֽ�������¶']}
    _, data = build_analysis_workbook(ACCOUNT, payload, captured_at=STAMP)
    book = load_workbook(BytesIO(data))
    summary = workbook_values(book)
    assert summary['ģ��������'] is None
    assert summary['��ͬ��Ч����ģ��������'] == .1
    assert any('���ѵ���' in row for row in book['�ֲ�����Դ'].values)
    assert any(7.8 in row for row in book['��ֵ����'].values)
    assert any('���±���' in row for row in book['��ֵ����'].values)
    assert any('�ײֽ�������¶' in row for row in book['ETF��͸���ص�'].values)


@pytest.fixture
def server(tmp_path):
    store = Mock(read=Mock(return_value={'portfolios': [ACCOUNT]}))
    state = SimpleNamespace(config_store=store, config_path=tmp_path / 'config.json',
                            briefing_monitor=SimpleNamespace())
    server = DashboardServer(('127.0.0.1', 0), state)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    yield server, store
    server.shutdown()
    server.server_close()
    worker.join(2)


@pytest.mark.parametrize('extension', ['xlsx', 'pdf'])
def test_binary_export_is_read_only_and_rejects_wrong_year_or_book(server, extension):
    http, store = server
    base = f'http://127.0.0.1:{http.server_port}'

    def send(body, query=''):
        request = Request(base + '/api/portfolio/analysis.' + extension + query, data=json.dumps(body).encode(),
                          headers={'Origin': base, 'Content-Type': 'application/json'}, method='POST')
        return urlopen(request, timeout=10)

    with send(packet()) as response:
        assert response.status == 200
        assert response.headers['Content-Type'] == (MIME_TYPE if extension == 'xlsx' else 'application/pdf')
        assert response.headers['Cache-Control'] == 'no-store'
        assert '�������' in unquote(response.headers['Content-Disposition'])
        content = response.read()
        if extension == 'xlsx':
            assert workbook_values(load_workbook(BytesIO(content)))['�������'] == '�������'
        else:
            assert content.startswith(b'%PDF-')
    store.read.assert_called_once_with()
    store.write.assert_not_called()
    for payload, query in [({**packet(), 'year': 2024}, ''), (packet(), '?portfolio_id=default'),
                           ({**packet(), 'performance': {**packet()['performance'], 'targets': []}}, '')]:
        with pytest.raises(HTTPError) as error:
            send(payload, query)
        assert error.value.code == 400
        error.value.close()


def test_pdf_preserves_partial_metrics_zeroes_missing_values_and_evidence(tmp_path):
    from pypdf import PdfReader
    payload = packet()
    payload['performance']['status'] = 'partial'
    payload['holdings'] = [{'target': 'US:AAPL', 'quantity': 2, 'value': 400, 'pnl': 0, 'pnl_pct': 0,
                            'description': '���ѵ��� <b>��������</b>', 'quote_source': '������',
                            'quote_url': 'https://example.com/quotes', 'quote_time': STAMP.isoformat()}]
    payload['exposure'] = {'overlaps': [{'name': '��ͬ�ײ�', 'value': 50, 'weight': 5, 'origins': ['US:AAPL']}],
                           'dates': [{'target': 'US:AAPL', 'as_of': '2025-12-31', 'source': '������¶',
                                      'source_url': 'javascript:alert(1)'}], 'unknown': ['��ǰʮ��ײ֣���������͸']}
    before = json.dumps(payload)
    filename, content = build_analysis_pdf(ACCOUNT, payload, captured_at=STAMP)
    assert filename == 'STock-�������-2025����Ϸ���-20261109-160000.pdf'
    assert json.dumps(payload) == before
    reader = PdfReader(BytesIO(content))
    text = '\n'.join(page.extract_text() for page in reader.pages)
    for value in ['�ֲ���Ϸ�������', '�������', '��ͬ��Ч����ģ��������', '10.00%', '-6.00%',
                  '0.810', '0.00%', 'δȡ��', '��������', '��ͬ�ײ�', '5.00%', '��������͸', '2025-12-31']:
        assert value in text
    assert 'ʵ���˻�����' in text
    links = [annotation.get_object().get('/A', {}).get('/URI', '') for page in reader.pages for annotation in page.get('/Annots', [])]
    assert 'https://example.com/quotes' in links
    assert not any(link.startswith('javascript:') for link in links)
    (tmp_path / filename).write_bytes(content)


def test_pdf_handles_missing_year_and_paginated_long_notes():
    from pypdf import PdfReader
    payload = packet()
    payload['performance'].update(status='unavailable', annualReturn=None, maxDrawdown=None, volatility=None,
                                  averageCorrelation=None, path=[])
    payload['diagnosis'] = [{'title': '���η���', 'fact': '����������Ҫ�˶ԡ�' * 250, 'action': 'ĩβ��֤����'} for _ in range(4)]
    _, content = build_analysis_pdf(ACCOUNT, payload, captured_at=STAMP)
    reader = PdfReader(BytesIO(content))
    text = '\n'.join(page.extract_text() for page in reader.pages)
    assert len(reader.pages) > 3
    assert 'δȡ��' in text and 'ĩβ��֤����' in text
    assert '10.00%' not in text.split('������鲻��')[0]  # Missing annual return must not reuse a previous value.
