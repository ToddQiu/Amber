import copy
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from quant_news_monitor.portfolio_research import PortfolioResearch, _merge_company_metrics
from quant_news_monitor.research_ledger import ResearchLedger


def service(tmp_path, positions=None):
    raw = {'portfolio': {'positions': positions or [{'market': 'CN', 'symbol': '600177.SS'}]}}
    app = SimpleNamespace(config_store=SimpleNamespace(read=lambda: copy.deepcopy(raw)),
                          research_ledger=ResearchLedger(tmp_path/'research.db'),
                          earnings_calendar=SimpleNamespace(query=lambda **kw: {'items': [], 'runtime': {}}))
    return PortfolioResearch(app)


def test_target_queue_dedupes_and_keeps_each_clients_requested_target(tmp_path):
    r = service(tmp_path)
    with patch('quant_news_monitor.portfolio_research.threading.Thread') as thread:
        assert r.ensure_company('CN:600177.SS')
        assert r.ensure_company('US:AAPL')
        assert not r.ensure_company('US:AAPL')
        assert thread.call_count == 1
        assert r.snapshot(target='US:AAPL')['requested_target'] == 'US:AAPL'
        assert r.snapshot(target='CN:600177.SS')['requested_target'] == 'CN:600177.SS'
        assert set(r.company_status) == {'CN:600177.SS', 'US:AAPL'}


def test_default_target_reuses_saved_company_then_first_actual_company(tmp_path):
    r=service(tmp_path, [{'market':'CN','symbol':'204007.SS'}, {'market':'CN','symbol':'518850.SS'}, {'market':'CN','symbol':'600177.SS'}, {'market':'US','symbol':'MSFT'}])
    assert r.company_target() == 'CN:600177.SS'
    r.data['target']='HK:2328.HK'
    assert r.company_target() == 'CN:600177.SS'
    assert r.company_target('HK:2328.HK') == 'HK:2328.HK'
    r.data['target']='US:MSFT'
    assert r.company_target() == 'US:MSFT'
    for target in ['CN:204007.SS', 'CN:518850.SS', 'FUND:000001']:
        assert not r.ensure_company(target)
        assert r.snapshot(target=target)['company_status'][target]['state'] == 'unsupported'


def test_snapshot_requested_target_is_not_overwritten_by_annual_history_iteration(tmp_path):
    r=service(tmp_path);r.data['target']='CN:600177.SS'
    r.analysis={'histories':{'US:MSFT':{'observed_at':'2026-11-29'},'HK:2328.HK':{'observed_at':'2026-11-29'}},'funds':{'CN:518850.SS':{}}}
    assert r.snapshot(target='US:AAPL')['requested_target']=='US:AAPL'
    assert r.snapshot()['requested_target']=='CN:600177.SS'


def test_success_and_error_have_separate_automatic_refresh_intervals(tmp_path):
    r=service(tmp_path); now=datetime.now(timezone.utc)
    r.data['peers']=[{'target':'US:AAPL','market':'US','asset_type':'stock','industry':'Hardware'}, {'target':'US:OTHER','market':'US','asset_type':'stock','industry':'Hardware'}]
    r.company_status['US:AAPL']={'state':'ready','observed_at':now.isoformat(),'attempted_at':now.isoformat(),'peer_count':2}
    with patch.object(r, 'refresh', return_value=True) as refresh:
        assert not r.ensure_company('US:AAPL', now=now+timedelta(hours=1))
        assert r.ensure_company('US:AAPL', now=now+timedelta(hours=7))
        refresh.assert_called_once()
    r.company_status['US:AAPL'].update(state='error',error='source empty')
    with patch.object(r, 'refresh', return_value=True) as refresh:
        assert not r.ensure_company('US:AAPL', now=now+timedelta(minutes=1))
        assert r.ensure_company('US:AAPL', now=now+timedelta(minutes=6))


def test_ready_status_cannot_hide_evicted_primary_or_peer_data(tmp_path):
    r=service(tmp_path);now=datetime.now(timezone.utc)
    r.company_status['US:AAPL']={'state':'ready','observed_at':now.isoformat(),'peer_count':2}
    for rows in [[],[{'target':'US:AAPL','market':'US','industry':'Hardware','asset_type':'stock'}]]:
        r.data['peers']=rows
        with patch.object(r,'refresh',return_value=True) as refresh:
            assert r.ensure_company('US:AAPL',now=now)
            refresh.assert_called_once()


def test_ready_legacy_cn_snapshot_upgrades_financial_periods_once(tmp_path):
    r=service(tmp_path);now=datetime.now(timezone.utc);target='CN:600177.SS'
    own={'target':target,'market':'CN','industry':'Apparel','asset_type':'stock'}
    r.data['peers']=[own]
    r.company_status[target]={'state':'ready','observed_at':now.isoformat(),'peer_count':0}
    with patch.object(r,'refresh',return_value=True) as refresh:
        assert r.ensure_company(target,now=now)
        refresh.assert_called_once()
    own['financial_supplement']={'fields':['revenue_growth','net_margin','roe','leverage','fcf_margin'],'status':'partial'}
    with patch.object(r,'refresh',return_value=True) as refresh:
        assert not r.ensure_company(target,now=now)
        refresh.assert_not_called()
    # A partial/unavailable CN financial_supplement that already ran must also respect the 6h cooldown.
    own['financial_supplement']={'fields':['revenue_growth'],'status':'partial'}
    with patch.object(r,'refresh',return_value=True) as refresh:
        assert not r.ensure_company(target,now=now)
        refresh.assert_not_called()
    own['financial_supplement']={'fields':[],'status':'unavailable'}
    with patch.object(r,'refresh',return_value=True) as refresh:
        assert not r.ensure_company(target,now=now)
        refresh.assert_not_called()


def test_valid_industry_containing_only_own_company_is_not_a_network_failure(tmp_path):
    r=service(tmp_path, [{'market':'HK','symbol':'2328.HK'}])
    own={'target':'HK:2328.HK','market':'HK','symbol':'2328.HK','name':'中国财险','asset_type':'stock','industry':'Property/Casualty Insurance','currency':'HKD'}
    with patch('quant_news_monitor.portfolio_research.fetch_peers',return_value=[own]),patch('quant_news_monitor.portfolio_chart.fetch_portfolio_chart',return_value={'candles':[]}):
        r._collect('HK:2328.HK')
    status=r.snapshot(target='HK:2328.HK')['company_status']['HK:2328.HK']
    assert status['state']=='ready';assert status['peer_count']==0
    assert '仅有当前公司' in status['coverage_reason']


def test_empty_response_records_failure_and_preserves_good_rows(tmp_path):
    r=service(tmp_path); target='CN:600177.SS'; stamp=datetime.now(timezone.utc).isoformat()
    old={'target':target,'market':'CN','symbol':'600177.SS','name':'雅戈尔','asset_type':'stock','industry':'Apparel','currency':'CNY','observed_at':stamp}
    r.data['peers']=[old];r.company_status[target]={'state':'ready','observed_at':stamp,'peer_count':1}
    with patch('quant_news_monitor.portfolio_research.fetch_peers',return_value=[]), patch('quant_news_monitor.portfolio_chart.fetch_portfolio_chart',return_value={'candles':[]}):
        r._collect(target)
    result=r.snapshot(target=target)
    assert old in result['peers']
    assert result['company_status'][target]['state']=='error'
    assert result['company_status'][target]['observed_at']==stamp
    assert '当前公司' in result['company_status'][target]['error']
    restored=PortfolioResearch(r.app)
    assert restored.company_status[target]['state']=='error'


def test_us_incomplete_calendar_identity_falls_back_to_cached_exchange(tmp_path):
    r=service(tmp_path, [{'market':'US','symbol':'MSFT'}])
    r.app.earnings_calendar=SimpleNamespace(query=lambda **kw: {'items':[{'symbol':'MSFT','name':'Microsoft'}]})
    with patch('quant_news_monitor.portfolio_research.fetch_peers',return_value=[]) as fetch, patch('quant_news_monitor.portfolio_research.fetch_consensus',side_effect=OSError('offline')), patch('quant_news_monitor.portfolio_chart.fetch_portfolio_chart',return_value={'candles':[]}):
        r._collect('US:MSFT')
    assert any(row.get('exchange')=='NASDAQ' for row in fetch.call_args_list[0].args[0])


def test_worker_drains_queued_targets_after_a_failure(tmp_path):
    r=service(tmp_path)
    with patch('quant_news_monitor.portfolio_research.threading.Thread'):
        r.refresh('US:AAPL');r.refresh('US:MSFT')
    seen=[]
    def collect(target):
        seen.append(target)
        if target=='US:AAPL': raise RuntimeError('fixture failure')
    with patch.object(r,'_collect',side_effect=collect):r._run_company_queue()
    assert seen==['US:AAPL','US:MSFT']
    assert not r.busy
    assert not r._company_worker_running


def test_scanner_gaps_keep_cached_metric_date_and_source():
    old={'target':'CN:601318.SS','source':'Previous source','source_url':'https://example.org/old',
         'observed_at':'2026-11-28T00:00:00+00:00','pe':{'value':8,'as_of':'2026-11-27','basis':'TTM'},
         'financial_supplement':{'period':'2026-09-30'},
         'revenue_growth':{'value':4,'period':'2026-09-30','basis':'YTD','source_url':'https://example.org/report'},
         'net_margin':{'value':12,'period':'2026-09-30','basis':'YTD'}}
    fresh={'target':old['target'],'observed_at':'2026-11-29T00:00:00+00:00','source':'TradingView',
           'source_url':'https://example.org/tv','pe':None,'revenue_growth':None,'net_margin':{'value':18,'basis':'TTM'}}
    result=_merge_company_metrics(old,fresh)
    assert result['pe']['as_of']=='2026-11-27'
    assert result['pe']['source_url']=='https://example.org/old'
    assert result['revenue_growth']['source_url']=='https://example.org/report'
    assert result['net_margin']['value']==12
    assert result['net_margin']['period']=='2026-09-30'
    assert result['financial_supplement']==old['financial_supplement']
    assert 'source' not in old['pe']


def test_new_supplement_explicit_gap_never_restores_old_ttm():
    old={'target':'CN:601318.SS','revenue_growth':{'value':9,'basis':'TTM'},'net_margin':{'value':5,'basis':'TTM'}}
    fresh={'target':old['target'],'financial_supplement':{'period':'2026-09-30'},'revenue_growth':None,'net_margin':None}
    assert _merge_company_metrics(old,fresh)==fresh


def test_current_company_financial_failure_retries_but_peer_gaps_keep_ready(tmp_path):
    target='CN:600177.SS'
    own={'target':target,'market':'CN','symbol':'600177.SS','name':'雅戈尔','asset_type':'stock','industry':'Apparel','currency':'CNY'}
    peer={**own,'target':'CN:600398.SS','symbol':'600398.SS','name':'海澜之家'}
    r=service(tmp_path)
    for failures, expected in [([target+' 累计财务补源失败：offline'],'error'),(['CN:600398.SS 累计财务报表缺少有效字段'],'ready')]:
        with patch('quant_news_monitor.portfolio_research.fetch_peers',return_value=[own,peer]),patch('quant_news_monitor.portfolio_chart.fetch_portfolio_chart',return_value={'candles':[]}),patch('quant_news_monitor.portfolio_research.supplement_company_financials',return_value=([own,peer],failures)):
            r._collect(target)
        assert r.company_status[target]['state']==expected
        assert all(error in r.data['errors'] for error in failures)


def test_financial_helper_failure_preserves_last_valid_source_fact(tmp_path):
    target='CN:600177.SS';r=service(tmp_path)
    own={'target':target,'market':'CN','symbol':'600177.SS','name':'雅戈尔','asset_type':'stock','industry':'Apparel','currency':'CNY'}
    old={**own,'revenue_growth':{'value':6,'basis':'TTM','as_of':'2026-11-27','source_url':'https://example.org/report'}}
    r.data['peers']=[old]
    with patch('quant_news_monitor.portfolio_research.fetch_peers',return_value=[own]),patch('quant_news_monitor.portfolio_chart.fetch_portfolio_chart',return_value={'candles':[]}),patch('quant_news_monitor.portfolio_research.supplement_company_financials',side_effect=OSError('source unavailable')):
        r._collect(target)
    assert r.data['peers'][0]['revenue_growth']['as_of']=='2026-11-27'
    assert r.data['peers'][0]['revenue_growth']['source_url']=='https://example.org/report'
    assert r.company_status[target]['state']=='error'


def test_unavailable_financial_supplement_keeps_prior_statements_but_never_ttm(tmp_path):
    target='CN:600177.SS';r=service(tmp_path)
    own={'target':target,'market':'CN','symbol':'600177.SS','name':'雅戈尔','asset_type':'stock','industry':'Apparel','currency':'CNY'}
    old={**own,'financial_supplement':{'status':'ready','as_of':'2026-11-27','report_period':'2026-09-30'},
         'revenue_growth':{'value':6,'basis':'YTD','period':'2026-09-30','date_kind':'financial_statement','as_of':'2026-11-27','source_url':'https://example.org/report'},
         'net_margin':{'value':7,'basis':'TTM','as_of':'2026-11-27'}}
    r.data['peers']=[old]
    failed={**own,'revenue_growth':None,'net_margin':None,
            'financial_supplement':{'status':'unavailable','as_of':'2026-11-29','error':'offline'}}
    with patch('quant_news_monitor.portfolio_research.fetch_peers',return_value=[own]),patch('quant_news_monitor.portfolio_chart.fetch_portfolio_chart',return_value={'candles':[]}),patch('quant_news_monitor.portfolio_research.supplement_company_financials',return_value=([failed],[target+' 累计财务补源失败：offline'])):
        r._collect(target)
    actual=r.data['peers'][0]
    assert actual['revenue_growth']==old['revenue_growth']
    assert actual['net_margin'] is None
    assert actual['financial_supplement']['status']=='unavailable'
    assert actual['financial_supplement']['retained_snapshot']==old['financial_supplement']
    assert r.company_status[target]['state']=='error'


def test_company_collection_treats_repo_as_principal_without_stock_history(tmp_path):
    r=service(tmp_path,[{'market':'US','symbol':'MSFT'}, {'market':'CN','symbol':'204007.SS'}])
    own={'target':'US:MSFT','market':'US','symbol':'MSFT','name':'Microsoft','asset_type':'stock','industry':'Software','currency':'USD'}
    with patch('quant_news_monitor.portfolio_research.fetch_peers',return_value=[own]),patch('quant_news_monitor.portfolio_research.fetch_consensus',return_value={}),patch('quant_news_monitor.portfolio_chart.fetch_portfolio_chart',return_value={'candles':[]}) as chart:
        r._collect('US:MSFT')
    assert not any(call.args[:2]==('CN','204007.SS') for call in chart.call_args_list)
    repo=r.data['histories']['CN:204007.SS']
    assert repo['valuation_kind']=='repo_principal'
    assert repo['points']==[]
    assert not any('204007' in error for error in r.data['errors'])
