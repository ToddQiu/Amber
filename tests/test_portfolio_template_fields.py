import copy
from datetime import datetime, timezone, time
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import pytest
from openpyxl import load_workbook
from quant_news_monitor.config_store import ConfigStore
from quant_news_monitor.portfolio_export import build_workbook, WHITELIST_HEADERS
from quant_news_monitor.portfolio_records import estimate_quota
from quant_news_monitor.portfolio_trades import template_metadata
from test_webapp import make_config
from test_portfolio_export import account, snapshot, table_rows, trade, STAMP


@pytest.fixture
def store():
    with TemporaryDirectory() as folder:
        result = ConfigStore(make_config(Path(folder)))
        data = result.read()
        data['portfolio'] = {'positions': [], 'base_currency': 'CNY'}
        data['portfolios'] = [{'id': 'a'*32, 'name': '第二组合', 'positions': []}]
        result.write(data)
        yield result


PROFILE = dict(pool_status='重点跟踪', rating='A', sector='科技', industry='半导体', asset_class='股票',
    themes='AI', reference_price=20.5, target_price=30, usage='长期核心', research_tracking='财报',
    meeting_notes='讨论一', committee_notes='讨论二', business='设备', added_date='2026-11-01',
    pe_analysis='周期底部', valuation_range='偏低', current_pe=-5.2, price_as_of='', pe_as_of='2026-10-30')
ITEM = dict(market='US',symbol='AAPL',name='Apple',analysis='分析及行动',reason='认可公司',profile=PROFILE)


def test_profile_roundtrip_inheritance_and_partial_edit(store):
    saved = store.save_stock_whitelist(ITEM)
    assert saved['profile'] == PROFILE
    edited = store.save_stock_whitelist({**ITEM,'action':'update','profile':{'rating':'B'}})
    assert edited['profile'] == {**PROFILE,'rating':'B'}
    identity = dict(market='US',symbol='AAPL',name='Apple',currency='USD',asset_type='stock')
    with patch('quant_news_monitor.security_master.resolve',return_value=identity):
        held = store.add_position(dict(market='US',symbol='AAPL',quantity=2,average_cost=15))
    assert held['plan']['usage'] == PROFILE['usage']
    assert held['plan']['business'] == PROFILE['business']
    assert held['plan']['entry_analysis'] == ITEM['analysis']
    assert held['whitelist_source']['profile']['rating'] == 'B'
    assert len(store.read()['stock_whitelist']) == 1
    for profile in ({'target_price':-1},{'current_pe':float('nan')},{'added_date':'bad'}, {'sector':123},[]):
        before = store.path.read_bytes()
        with pytest.raises(ValueError): store.save_stock_whitelist({**ITEM,'action':'update','profile':profile})
        assert before == store.path.read_bytes()


def test_meetings_execution_persist_export_and_portfolio_isolation(store):
    before = copy.deepcopy(store.read()['portfolio'])
    fields = dict(name='周例会',kind='投资例会',date='2026-11-09',minutes='纪要',conclusion='结论',research='调研',stocks='个股')
    result = store.save_portfolio_records(dict(action='meeting_save',portfolio_id='a'*32,**fields))
    identifier = result['meetings'][0]['id']
    result = store.save_portfolio_records(dict(action='meeting_save',portfolio_id='a'*32,id=identifier,**{**fields,'conclusion':'更新结论'}))
    assert len(result['meetings']) == 1
    assert store.portfolio_records()['meetings'] == []
    assert store.read()['portfolio'] == before
    ex = dict(budget=100000,notes='核实后登记',markets={'SH':dict(target_value=20000,simulated_value=21000,average20_value=15000,permission='已开通',quota=1000,status='已核实'), 'SZ':dict(quota=0)})
    store.save_portfolio_records(dict(action='execution_save',portfolio_id='a'*32,execution=ex))
    actual = ConfigStore(store.path).portfolio_records('a'*32)
    assert actual['execution']['markets']['SZ']['quota'] == 0
    assert actual['execution']['markets']['SZ']['average20_value'] is None
    a = account(**actual)
    _, content = build_workbook(a,snapshot(),[ITEM],portfolio_id='a'*32,captured_at=STAMP)
    book = load_workbook(BytesIO(content))
    m = table_rows(book['例会管理'])[0]
    assert m['会议结论'].value == '更新结论'
    assert m['会议日期'].value == datetime(2026,11,9)
    for address,value in {'C5':100000,'C8':20000,'D8':21000,'E8':15000,'F8':'已开通','G8':1000,'H8':'已核实',
                          'G9':0,'E9':None,'I7':'模板推算额度（股）','I8':1500,'I9':None}.items():
        assert book['打新与执行'][address].value == value
    white = table_rows(book['标的白名单'])[0]
    assert [book['标的白名单'].cell(1,i).value for i in range(1,21)] == WHITELIST_HEADERS
    assert [white[key].value for key in WHITELIST_HEADERS] == ['Apple','AAPL','重点跟踪','A','科技','半导体','股票','AI',120,30,'分析及行动','长期核心','财报','讨论一','讨论二','设备',datetime(2026,11,1),'周期底部','偏低',-5.2]
    assert white['原参考价'].value == 20.5
    assert not any(c.data_type in ('f','e') for s in book for row in s for c in row)
    store.save_portfolio_records(dict(action='meeting_delete',portfolio_id='a'*32,id=identifier))
    assert store.portfolio_records('a'*32)['meetings'] == []
    for values in (dict(action='meeting_save',name=''),dict(action='meeting_save',name='a',date='2026-02-30'),dict(action='execution_save',execution={'budget':-1}),dict(action='execution_save',execution={'markets':{'SH':{'quota':1.5}}})):
        before = store.path.read_bytes()
        with pytest.raises(ValueError): store.save_portfolio_records(values)
        assert store.path.read_bytes() == before


@pytest.mark.parametrize('average,expected', [(None,None), ('',None), (0,0), (9999.99,0), (10000,1000), (14999.99,1000), (15000,1500)])
def test_quota_estimate_follows_template_boundaries(average, expected):
    assert estimate_quota(average) == expected


def test_reference_price_is_never_live_and_template_blanks_stay_blank():
    _, content = build_workbook(account(positions=[]),{**snapshot(),'quotes':[]},[{**ITEM,'profile':{**PROFILE,'added_date':''}}],portfolio_id='default',captured_at=STAMP)
    white = table_rows(load_workbook(BytesIO(content))['标的白名单'])[0]
    assert white['现价'].value == 20.5
    assert '非实时' in white['报价状态'].value
    assert white['报价时间（北京时间）'].value is None
    assert white['添加日期'].value is None


def test_trade_template_metadata_does_not_change_cash_cost_or_pnl(store):
    data = store.read(); data['portfolio']['trades'] = [trade()]; store.write(data)
    before = copy.deepcopy(data['portfolio'])
    fields = dict(account_name='券商账户',opened_date='2026-11-01',trade_time='15:00:01',period_return_pct=-2.5,period_return_basis='11月1日至6日按账单',quantity_calculation='本次卖出1股')
    updated = store.add_historical_trade(dict(action='template_update',id='trade-one',**fields))
    assert {k:v for k,v in updated.items() if k not in fields} == trade()
    assert store.read()['portfolio']['positions'] == before['positions']
    _, content = build_workbook(account(trades=[updated]),snapshot(),[],portfolio_id='default',captured_at=STAMP)
    row = table_rows(load_workbook(BytesIO(content))['交易记录'])[0]
    assert row['交易时间'].value == time(15,0,1)
    assert row['持仓天数'].value == 5
    assert row['当期总收益率'].value == -.025
    for invalid in ({'trade_time':'25:10'}, {'opened_date':'2026-12-01'},{'period_return_pct':2}):
        with pytest.raises(ValueError): template_metadata(invalid,'2026-11-06')


def test_whitelist_quotes_are_collected_without_becoming_holdings(store):
    from quant_news_monitor.portfolio_monitor import PortfolioMonitor, build_portfolio_analysis
    store.save_stock_whitelist({**ITEM,'market':'CN','symbol':'600000','name':'测试'})
    monitor = PortfolioMonitor(str(store.path))
    quote = dict(symbol='600000.SS',price=20,currency='CNY',source='fixture',quote_time=STAMP.isoformat(),status='live')
    with patch('quant_news_monitor.portfolio_monitor._fetch_position_quote',return_value=quote) as fetch:
        result = monitor.refresh()
    fetch.assert_called_once()
    assert result['quotes'][0]['price'] == 20
    assert store.read()['portfolio']['positions'] == []
    assert build_portfolio_analysis([],result,[],[],account=store.read()['portfolio'])['summary']['position_count'] == 0
