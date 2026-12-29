import copy
from datetime import timedelta
import json
import sqlite3
import time
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from quant_news_monitor.briefing import BriefingMonitor
from quant_news_monitor.briefing_narrative import build_narrative, _evidence
from test_briefing import FixtureCalendar, chart, instant, news
from test_briefing_narrative import fixture, model_answer, client, config


@pytest.fixture
def monitor(tmp_path):
    path = tmp_path / 'config.json'
    path.write_text(json.dumps({'analysis': {'mode': 'rules'}, 'portfolio': {'positions': []},
                               'storage': {'database': 'data/news.db'}}), encoding='utf8')
    clock = [instant('2026-11-09T00:31:00+00:00')]
    def market_news(market, now):
        return [news(market=market, symbol='', event_key=market, title=market+'市场背景',
                     news_summary=market+'公布市场相关数据，实际影响需结合盈利与价格验证。')]
    m = BriefingMonitor(path, lambda: {'news': []}, chart_fetcher=chart, calendar=FixtureCalendar(),
                        now=lambda: clock[0], market_news_fetcher=market_news, release_fetcher=lambda source: [],
                        session_quote_fetcher=lambda symbol, timeout: {})
    m.update_settings({'auto_export_pdf': False})
    yield m, clock
    m._executor.shutdown(wait=True)
    m.shutdown()


def done(m, job):
    for _ in range(300):
        row = m.get(job['report_id'])
        if row['status'] not in {'queued', 'running'}:
            assert row['status'] in {'ready', 'partial'}, row.get('error')
            return row
        time.sleep(.01)
    pytest.fail('Report did not complete')


def test_four_markets_without_holdings_and_correct_cross_timezone_sessions(monitor):
    m, clock = monitor
    row = done(m, m.trigger('GLOBAL', 'morning'))
    r = row['report']
    assert {s['market'] for s in r['markets']} == {'CN', 'US', 'HK', 'KR'}
    assert {q['market'] for q in r['quotes']} == {'CN', 'US', 'HK', 'KR'}
    assert {n['market'] for n in r['news']} == {'CN', 'US', 'HK', 'KR'}
    phases = {s['market']: s['phase'] for s in r['markets']}
    assert phases == {'CN': '盘前', 'HK': '盘前', 'US': '休市', 'KR': '盘中'}
    assert all(q['session_date'] == '2026-11-06' for q in r['quotes'])
    assert len(r['narrative']['market_views']) == 4
    assert r['window']['timezone'] == 'Asia/Shanghai'
    assert [section['title'] for section in r['sections']] == ['重要新闻与行业影响', '地缘政治', '产业／行业动态', 'IPO／再融资',
        '上市公司公告', '本周重要事件前瞻', '今日重点关注板块', '综合盘前判断与风险提示']
    assert r['front_page']['market_analysis'][0]['refs']
    assert r['narrative']['hypotheses'][0]['event']


def test_complete_data_with_rules_is_ready(monitor, monkeypatch):
    from quant_news_monitor import briefing_global
    m, _ = monitor
    monkeypatch.setattr(briefing_global, 'build_us_update', lambda *args, **kwargs: ([{'rows': [], 'summary': '休市'}, {'rows': [], 'summary': '公告源正常'}], False))
    row = done(m, m.trigger('GLOBAL', 'morning'))
    assert row['report']['narrative']['mode'] == 'evidence_rules'
    assert row['status'] == 'ready'
    assert row['report']['data_gaps'] == []


def test_report_does_not_attribute_a_move_to_an_undated_analysis_or_future_link():
    from quant_news_monitor.briefing import verified_events
    move = dict(market="CN", symbol="600000", detected_at="2026-11-08T21:00:00Z",
                price=110, change_pct=10, evidence_title="晚于截稿",
                evidence_source="公告", evidence_url="https://example.test/future",
                evidence_published_at="2026-11-09T01:00:00Z",
                reason_summary="事后归因", reason_details={"status": "linked", "relation": "aligned"})
    events, checks = verified_events(
        {"events": [move], "news": [news(analyzed_at=None)]}, ("CN",),
        instant("2026-11-08T00:00:00Z"), instant("2026-11-09T00:00:00Z"))
    assert not events[0].get("evidence_url")
    assert not events[0].get("reason_summary")
    assert move["reason_summary"] == "事后归因"
    assert checks[0]["status"] == "insufficient"
    assert [row["kind"] for row in checks[0]["evidence"]] == ["neutral"]


@pytest.mark.parametrize("market", ["GLOBAL", "CN"])
@pytest.mark.parametrize("kind", ["morning", "close"])
def test_report_freezes_movement_evidence_by_market_and_cutoff(monitor, market, kind):
    m, clock = monitor
    if kind == "close":
        clock[0] = instant("2026-11-09T10:01:00+00:00")
    future = (clock[0] + timedelta(minutes=1)).isoformat()
    movement = dict(market="CN", symbol="600000", name="样本公司", detected_at="2026-11-08T21:00:00Z",
                    price=110, change_pct=10)
    events = [movement, dict(movement, market="US", symbol="AAPL"),
              dict(movement, symbol="600001", detected_at=future),
              dict(movement, symbol="600002", detected_at="2026-11-01T00:00:00Z")]
    def story(key, **kwargs):
        return news(title=key, event_key=key, fingerprint=key, url=f"https://example.test/{key}", **kwargs)
    rows = [story("contract"), story("lawsuit", score=-.6),
            story("later", published_at="2026-11-08T22:00:00Z", discovered_at="2026-11-08T22:01:00Z",
                  analyzed_at="2026-11-08T22:02:00Z"),
            story("future", published_at=future), story("undiscovered", discovered_at=future),
            story("unanalyzed", analyzed_at=future)]
    m.context_provider = lambda: {"news": rows, "events": events, "news_last_scan_at": clock[0].isoformat()}
    record = done(m, m.trigger(market, kind))
    checks = record["report"]["reverse_verifications"]
    assert [check["market"] for check in checks] == (["CN", "US"] if market == "GLOBAL" else ["CN"])
    check = checks[0]
    assert check["reference_price"] == 100
    assert check["status"] == "mixed"
    assert {e["fingerprint"]: e["kind"] for e in check["evidence"]} == {
        "contract": "supporting", "lawsuit": "contrary", "later": "followup"}
    assert "本期所选组合" in record["report"]["analysis_skill"]
    assert "异动反推验证" in record["digest"]["reasoning"][0]["title"]
    rows.clear()
    movement.update(price=95)
    assert m.get(record["id"])["report"]["reverse_verifications"] == checks


def test_legacy_report_uses_only_archived_evidence_without_mutating_payload(monitor):
    m, _ = monitor
    m.context_provider = lambda: {"news": [news()], "events": [
        dict(market="CN", symbol="600000", name="样本公司", detected_at="2026-11-08T21:00:00Z",
             price=110, change_pct=10)]}
    record = done(m, m.trigger("GLOBAL", "morning"))
    report = record["report"]
    report.pop("reverse_verifications")
    # Old reports did not store raw analysis metadata, only the frozen signal.
    assert "analysis_metadata" not in report["news"][0]
    payload = json.dumps(report, ensure_ascii=False)
    with m._db() as db:
        db.execute("UPDATE briefing_reports SET payload=? WHERE id=?", (payload, record["id"]))
    m.context_provider = Mock(side_effect=AssertionError("live context must not be loaded"))
    derived = m.get(record["id"])
    m.context_provider.assert_not_called()
    assert derived["report"]["reverse_verifications_derived"] is True
    assert derived["report"]["reverse_verifications"][0]["status"] == "supporting"
    assert "存档补算" in derived["digest"]["reasoning"][0]["title"]
    with m._db() as db:
        assert db.execute("SELECT payload FROM briefing_reports WHERE id=?", (record["id"],)).fetchone()[0] == payload


def test_market_news_uses_bing_after_google_failure(monkeypatch):
    from quant_news_monitor import briefing_global, sources
    cutoff = instant('2026-11-09T00:31:00+00:00')
    fetch = Mock(side_effect=[OSError('Google 退避'), [
        {'title':'港股早报', 'url':'https://example.test/news', 'source':'Test', 'published_at':'2026-11-09T00:20:00Z'},
        {'title':'未来文章', 'url':'https://example.test/future', 'source':'Test', 'published_at':'2026-11-09T00:32:00Z'},
    ]])
    monkeypatch.setattr(sources, '_fetch_rss', fetch)
    rows = briefing_global.fetch_market_news('HK', cutoff)
    assert [(r['title'], r['feed']) for r in rows] == [('港股早报', 'Bing News RSS')]


def test_wire_failure_uses_named_backup():
    from quant_news_monitor.briefing_us import _collect_wire, BACKUP_WIRE
    fetch = Mock(side_effect=[OSError('HTTP 403'), []])
    data = _collect_wire(fetch, 'GlobeNewswire')
    assert data['wire_error', 'GlobeNewswire'] == 'HTTP 403'
    assert data['releases', BACKUP_WIRE] == []


def test_overnight_quote_uses_frozen_trade_when_next_poll_is_after_cutoff():
    from quant_news_monitor.briefing_us import build_us_update, freeze_overnight_references
    at = instant('2026-11-09T10:15:23+08:00')
    calendar = FixtureCalendar()
    def fetch(symbol, timeout):
        return {'symbol':symbol, 'currency':'USD', 'quoteSourceName':'BOATS Real Time Price',
                'overnightMarketTime':(at-timedelta(seconds=4)).timestamp(), 'overnightMarketPrice':102}
    frozen = freeze_overnight_references(fetch, at)
    newer = {**fetch('QQQ', 1), 'overnightMarketTime':(at+timedelta(seconds=1)).timestamp(), 'overnightMarketPrice':999}
    sections, partial = build_us_update(calendar, calendar.last_completed('US', at), at, {'QQQ':'ETF'}, {'QQQ':100},
                                       {('tick','QQQ'):newer}, overnight_ticks=frozen)
    row = next(r for r in sections[0]['rows'] if r['phase'] == 'overnight')
    assert row['price'] == 102 and row['at_cutoff'] and row['source'].endswith('Blue Ocean ATS')
    assert instant(row['as_of']) == at-timedelta(seconds=4)


def test_market_views_interpret_local_prices_with_partial_evidence_and_no_model():
    report = fixture()
    report['market'] = 'GLOBAL'
    base = report['quotes'][0]
    def index(market, symbol, name, change, **fields):
        return {**base, 'market': market, 'role': 'index', 'symbol': symbol, 'name': name, 'change_pct': change, **fields}
    report['quotes'] = [index('CN', 'SH', '上证指数', -.5), index('CN', '300', '沪深300', None),
                        index('US', 'SP', '标普500', -1.03), index('US', 'SOX', '费城半导体指数', .34),
                        index('HK', 'HSI', '恒生指数', 5, status='partial', requested_session_date='2026-11-10')]
    report['news'][0].update(symbol='SH', published_at='2026-11-09T07:30:00+00:00', discovered_at='2026-11-09T07:40:00+00:00')
    for service, sdk in [(config(), None), (config('openai'), client({'invalid': True}))]:
        narrative = build_narrative(report, service, client=sdk)
        views = {v['market']: v for v in narrative['market_views']}
        assert '-0.50%' in views['CN']['summary'] and '晚于' in views['CN']['drivers']
        assert views['CN']['refs'] == ['Q1', 'N1']
        assert all(t in views['US']['summary'] for t in ('标普500', '-1.03%', '费城半导体指数', '+0.34%'))
        assert '分化' in views['US']['drivers'] and '反转' in views['US']['watch']
        assert '历史收盘' in views['HK']['summary'] and views['HK']['refs'] == ['Q5']
        assert not views['KR']['refs'] and '中性观察' in views['KR']['summary'] and '韩国综合指数' in views['KR']['watch']


def test_refresh_and_next_edition_compare_observations_without_changing_published_report(monitor):
    m, clock = monitor
    first = done(m, m.trigger('GLOBAL', 'morning'))
    assert all('update' not in v for v in first['report']['narrative']['market_views'])
    clock[0] += timedelta(minutes=1)
    second = done(m, m.trigger('GLOBAL', 'morning', refresh=True))
    assert all('尚无新增验证' in v['update'] for v in second['report']['narrative']['market_views'])
    def revised(market, symbol, *args, **kwargs):
        result = chart(market, symbol)
        if market == 'CN' and symbol == '000001.SS':
            result['candles'][-1]['close'] = 99
        return result
    m.chart_fetcher = revised
    clock[0] = instant('2026-11-09T10:01:00+00:00')
    close = done(m, m.trigger('GLOBAL', 'close'))
    cn = next(v for v in close['report']['narrative']['market_views'] if v['market'] == 'CN')
    assert '方向反转' in cn['update'] and '-10.00%' in cn['summary'] and '由同向转为背离' in cn['update']
    assert m.get(first['id'])['report']['narrative'] == first['report']['narrative']


def test_evening_uses_asian_closes_and_us_previous_close_not_future(monitor):
    m, clock = monitor
    clock[0] = instant('2026-11-09T10:01:00+00:00')
    r = done(m, m.trigger('GLOBAL', 'close'))['report']
    for q in r['quotes']:
        assert q['session_date'] == ('2026-11-06' if q['market'] == 'US' else '2026-11-09')
    assert next(s for s in r['markets'] if s['market'] == 'US')['phase'] == '盘前'
    assert 'market_detail' in r
    assert r['sections'][-1]['title'] == '明日展望与风险提示'


def test_click_freezes_quotes_and_published_results_even_when_collection_runs_later(monitor):
    m, clock = monitor
    click = instant('2026-11-10T09:15:23+08:00')
    clock[0] = click
    # Simulate a queued report starting after the next release.
    def context():
        clock[0] += timedelta(seconds=20)
        return {}
    m.context_provider = context
    def wire(title, when):
        return dict(title=title, published_at=when, summary='(NASDAQ: TEST) net income was $2 million.',
                    url='https://example.test/' + title.split()[0])
    releases = [wire('First reports quarterly results', '2026-11-09T21:10:00Z'),
                wire('Next announces quarterly results', '2026-11-10T01:15:24Z'),
                wire('Future to report financial results', '2026-11-09T22:00:00Z'),
                wire('Schedule announces earnings conference call', '2026-11-09T22:00:00Z'),
                {**wire('Revised reports quarterly results', '2026-11-09T22:00:00Z'), 'modified': '2026-11-10T02:00:00Z'}]
    m.release_fetcher = lambda source: releases
    def charts(market, symbol, period, *, mode, timeout_seconds):
        if mode == 'daily':
            return chart(market, symbol)
        return dict(symbol=symbol, currency='USD', interval='1m', source='分钟样本', source_url='https://example.test/minute',
                    candles=[dict(datetime='2026-11-10T00:59:00Z', session='post', close=125)])
    m.chart_fetcher = charts
    def tick(symbol, timeout):
        return dict(symbol=symbol, currency='USD', overnightMarketTime=(click + timedelta(seconds=1)).timestamp(),
                    overnightMarketPrice=126, quoteSourceName="BOATS Real Time Price")
    m.session_quote_fetcher = tick
    first = done(m, m.trigger('GLOBAL', 'morning'))
    r = first['report']
    quotes, earnings = r['us_update']
    assert instant(r['window']['end']) == click < instant(r['generated_at'])
    assert {row['phase'] for row in quotes['rows']} == {'post'}
    assert {row['price'] for row in quotes['rows']} == {125}
    assert len(earnings['rows']) == 1 and 'First reports' in earnings['rows'][0]['title']
    facts = r['narrative']['evidence']
    assert any(row['kind'] == 'session_quote' and '盘后' in row['label'] for row in facts)
    assert any(row['kind'] == 'news' and 'First reports' in row['label'] for row in facts)
    second = done(m, m.trigger('GLOBAL', 'morning', refresh=True))['report']
    assert {row['phase'] for row in second['us_update'][0]['rows']} == {'post', 'overnight'}
    assert len(second['us_update'][1]['rows']) == 2
    assert m.get(first['id'])['report']['us_update'] == r['us_update']


@pytest.mark.parametrize("kind,hour", [("morning", 9), ("close", 19)])
def test_each_edition_freezes_market_snapshot_when_clicked(monitor, kind, hour):
    from quant_news_monitor.briefing_front import cutoff_quote_section
    m, clock = monitor
    clock[0] = instant(f"2026-11-10T{hour:02d}:15:33+08:00")
    current = {"price":100, "unit":"USD", "quote_status":"live", "price_time":clock[0].isoformat(), "source":"fixture"}
    m.quote_snapshot_provider = lambda at: cutoff_quote_section(at, {"current_quotes":{"BTC":current}}, {}, {}, [])
    first = done(m, m.trigger("GLOBAL", kind))
    clock[0] += timedelta(minutes=5)
    current.update(price=120, price_time=clock[0].isoformat())
    second = done(m, m.trigger("GLOBAL", kind, refresh=True))
    for edition, expected in [(first, 100), (second, 120)]:
        report = m.get(edition["id"])["report"]
        tick = next(row for row in report["cutoff_quotes"]["rows"] if row["symbol"] == "BTC")
        assert tick["price"] == expected and instant(tick["as_of"]) == instant(report["window"]["end"])


@pytest.mark.parametrize('cutoff,phase', [
    ('2026-11-10T19:07:22+08:00', 'pre'), ('2026-07-07T19:12:08+08:00', 'pre'),
    ('2026-11-11T00:20:40+08:00', 'regular'), ('2026-11-11T06:03:41+08:00', 'post')])
def test_arbitrary_click_selects_only_completed_minutes_of_current_market_phase(cutoff, phase):
    from quant_news_monitor.briefing_us import build_us_update
    at = instant(cutoff)
    calendar = FixtureCalendar()
    minute = at.replace(second=0)
    before = minute - timedelta(minutes=1)
    data = {('chart', 'QQQ'): dict(symbol='QQQ', interval='1m', currency='USD', source='fixture',
            source_url='https://example.test/qqq', candles=[
                dict(session=phase, datetime=before.isoformat(), close=102),
                dict(session=phase, datetime=minute.isoformat(), close=990),
                dict(session=phase, datetime=(before-timedelta(days=1)).isoformat(), close=991)])}
    sections, partial = build_us_update(calendar, calendar.last_completed('US', at), at, {'QQQ': 'ETF'}, {'QQQ':100}, data)
    quote, = sections[0]['rows']
    assert quote['phase'] == phase and quote['price'] == 102 and '+2.00%' in quote['detail']
    assert instant(quote['as_of']) == minute
    assert partial and '未能读取' in sections[1]['summary']


def test_next_report_reviews_frozen_hypothesis(monitor):
    m, clock = monitor

    def narrative(report, settings):
        result = build_narrative(report, settings)
        q = next(row for row in result['evidence'] if row['kind'] == 'quote' and row['market'] == 'CN')
        n = next(row for row in result['evidence'] if row['kind'] == 'news' and row['market'] == 'CN')
        result['hypotheses'] = [{'event': '公开样例事件', 'sector': 'A股', 'signal': 'bullish',
                                  'target': f"CN:{q['symbol']}", 'impact': '待核对价格反应', 'validation': '核对下一收盘',
                                  'refs': [n['id'], q['id']]}]
        return result

    m.narrative_builder = narrative
    morning = done(m, m.trigger('GLOBAL', 'morning'))['report']
    original = morning['narrative_review']['tracking'][0]
    assert original['baseline']['session_date'] == '2026-11-06'
    clock[0] = instant('2026-11-09T10:01:00+00:00')
    evening = done(m, m.trigger('GLOBAL', 'close'))['report']
    checked = next(row for row in evening['narrative_review']['items'] if row['id'] == original['id'])
    assert checked['next_day']['session_date'] == '2026-11-09'
    assert checked['next_day']['status'] == 'aligned'
    assert checked['week']['status'] == 'pending'
    clock[0] = instant('2026-11-10T00:31:00+00:00')
    next_morning = done(m, m.trigger('GLOBAL', 'morning'))['report']
    replayed = next(row for row in next_morning['narrative_review']['items'] if row['id'] == original['id'])
    assert replayed['next_day'] == checked['next_day']


@pytest.mark.parametrize('fresh_fx', [True, False])
def test_front_page_freezes_recent_news_us_closes_and_selected_portfolios(monitor, fresh_fx):
    m, clock = monitor
    clock[0] = instant('2026-11-09T10:01:00+00:00')
    cn = {'market': 'CN', 'symbol': '600000.SS', 'currency': 'CNY', 'quantity': 2, 'average_cost': 80}
    hk = {'market': 'HK', 'symbol': '0700.HK', 'currency': 'HKD', 'quantity': 3, 'average_cost': 90}
    selected = 'b' * 32
    raw = m.config_store.read()
    raw.update(portfolio={'name': '成都', 'positions': [cn]}, portfolios=[
        {'id': 'a' * 32, 'name': '原记录', 'positions': [hk]},
        {'id': selected, 'name': '温州', 'positions': [cn, hk], 'base_currency': 'CNY'},
    ], briefing={'portfolio_ids': ['default', selected]})
    m.config_store.write(raw)
    headline = dict(market='US', symbol='', title='芯片厂商发布新产品和销售指引', published_at='2026-11-09T09:00:00+00:00',
                    discovered_at='2026-11-09T09:02:00+00:00', event_type='guidance')
    fx = {'status': 'delayed', 'quote_time': '2026-11-09T09:56:00+00:00' if fresh_fx else '2026-11-09T09:30:00+00:00', 'source': 'fixture'}
    snapshot = {'status': 'ready', 'fx_rates': {'CNY': 1, 'HKD': .8}, 'fx_valid': True, 'quotes': [
        {**cn, 'price': 124, 'previous_close': 120, 'status': 'closed', 'quote_time': '2026-11-09T07:00:00+00:00'},
    ], 'fx_details': {'USD_CNY': {**fx, 'price': 6.4}, 'USD_HKD': {**fx, 'price': 8}}}
    m.context_provider = lambda: {'portfolio_snapshot': snapshot, 'news': [
        news(**headline, source='媒体甲', event_key='a', url='https://example.test/a'),
        news(**headline, source='媒体乙', event_key='b', url='https://example.test/b'),
        news(title='未来消息', event_key='future', published_at='2026-11-09T10:05:00+00:00'),
    ]}
    def chart_without_cn_holding(market, symbol, *args, **kwargs):
        result = {**chart(market, symbol, *args, **kwargs), 'currency': 'HKD' if market == 'HK' else 'CNY'}
        if symbol == cn['symbol']:
            result['candles'] = []
        return result
    m.chart_fetcher = chart_without_cn_holding
    result = done(m, m.trigger('GLOBAL', 'close'))['report']
    front = result['front_page']
    assert len(front['markets']) == 8 and front['markets'][0]['market'] == 'US'
    assert next(row for row in front['markets'] if row['market'] == 'US')['session_date'] == '2026-11-06'
    assert front['events'][0]['title'] == headline['title']
    assert sum(row['title'] == headline['title'] for row in front['events']) == 1
    assert all(row['title'] != '未来消息' for row in front['events'])
    refs = {row['id'] for row in result['narrative']['evidence']}
    assert all(row['ref'] in refs for row in front['events'] + front['markets'])
    chengdu, wenzhou = front['portfolios']
    assert [chengdu['name'], wenzhou['name']] == ['成都', '温州']
    assert chengdu['daily_pnl'] == pytest.approx(8)
    assert chengdu['change_pct'] == pytest.approx(100 * 4 / 120)
    if not fresh_fx:
        assert (wenzhou['status'], wenzhou['covered'], wenzhou['total']) == ('partial', 1, 2)
        assert wenzhou['change_pct'] is None and wenzhou['fx_quote_time'] is None
        return
    assert wenzhou['status'] == 'ready' and wenzhou['covered'] == 2
    assert wenzhou['currency'] == 'CNY' and wenzhou['daily_pnl'] == pytest.approx(34.4)
    assert wenzhou['change_pct'] == pytest.approx(100 * 34.4 / 504)
    assert wenzhou['fx_quote_time'] == fx['quote_time']
    assert '混合' in wenzhou['note'] and '收盘' in wenzhou['note'] and '17:56' in wenzhou['note']


def test_front_page_policy_action_precedes_unverified_single_source_controversy(monitor):
    m, clock = monitor
    clock[0] = instant('2026-11-09T10:01:00+00:00')
    m.context_provider = lambda: {'news': [
        news(market='US', symbol='', title='China extends pause on import tariffs', event_key='policy',
             published_at='2026-11-09T08:00:00+00:00', discovered_at='2026-11-09T08:01:00+00:00', event_type='other'),
        news(market='US', symbol='', title='China extends pause on major tariffs and port fees', event_key='policy-copy',
             published_at='2026-11-09T07:59:00+00:00', discovered_at='2026-11-09T08:01:00+00:00', event_type='other'),
        news(market='US', symbol='', title='某公司高管游戏演示卷入版权争议', event_key='routine',
             published_at='2026-11-09T09:59:00+00:00', discovered_at='2026-11-09T10:00:00+00:00',
             event_type='legal', evidence_status='unverified'),
    ]}
    events = done(m, m.trigger('GLOBAL', 'close'))['report']['front_page']['events']
    assert events[0]['title'] == 'China extends pause on import tariffs'
    assert all('版权争议' not in event['title'] for event in events)
    assert sum('extends pause' in event['title'] for event in events) == 1


def test_morning_picks_distinct_market_developments_before_the_archive_limit(monitor):
    m, _ = monitor
    macro = ['Fed cuts interest rates by 25 basis points', '中国央行宣布降准',
             '欧盟宣布新关税生效', '美国非农就业数据低于预期', 'OPEC extends production cuts']
    industry = ['Memory supply shortage disrupts shipments', '银行业并购获批',
                '电动车产业供应中断', '能源集团宣布百亿收购', '航运行业停运']
    def article(i, title, **kw):
        return news(event_key=str(i), url=f'https://example.test/news/{i}', title=title, **kw)
    articles = [article(i, f'普通公司 {i} 公布财报发布日期') for i in range(205)]
    articles.extend(article(i, title) for i, title in enumerate(macro + industry, 205))
    articles.extend([article(220, '美联储宣布降息25个基点', market='HK'),
                     article(221, industry[0] + ' - Reuters', source='Reuters'),
                     article(222, 'Could the Fed cut interest rates again?'),
                     article(223, '英国央行宣布加息', published_at='2026-11-09T02:00:00+00:00')])
    m.context_provider = lambda: {'news': articles}
    report = done(m, m.trigger('GLOBAL', 'morning'))['report']
    leads = report['front_page']['events']
    items = report['sections'][0]['rows']
    assert len(leads) == len(items) == 5
    assert {row['title'] for row in leads} - {macro[0], '美联储宣布降息25个基点'} == set(macro[1:])
    assert {row['title'] for row in items} == set(industry)
    refs = {row['ref'] for row in leads} | {row['refs'][0] for row in items}
    assert len(refs) == 10 and refs <= {r['id'] for r in report['narrative']['evidence']}
    assert len(report['news']) == 200


def test_morning_does_not_fill_empty_slots_with_routine_news(monitor):
    m, _ = monitor
    report = done(m, m.trigger('GLOBAL', 'morning'))['report']
    assert report['news'] and not report['front_page']['events']
    assert not report['sections'][0]['rows']


def test_verified_sector_impact_can_qualify_without_a_directional_signal(monitor):
    m, _ = monitor
    item = news(title="航运行业启用新的运价结算机制", event_type="regulation", importance=.9, score=0)
    future = dict(item, title="能源行业更新交易机制", event_key="future-analysis",
                  url="https://example.test/later", analyzed_at="2026-11-09T02:00:00+00:00")
    m.context_provider = lambda: {'news': [item, future]}
    report = done(m, m.trigger('GLOBAL', 'morning'))['report']
    assert [r['title'] for r in report['sections'][0]['rows']] == [item['title']]


def test_morning_distinguishes_follow_up_from_repeated_earnings_coverage():
    from quant_news_monitor.briefing_front import morning_news_picks
    titles = ["Nvidia retreats as strong outlook fails to dispel uncertainty",
              "Samsung Stocks Rise as Nvidia Beat Lifts Korean Chipmakers",
              "英伟达业绩超预期提振亚太股市", "Moody’s cuts Nvidia credit outlook to stable after CEO Jensen Huang exits",
              "Microsoft outage leads to cancellation of next City Council meetings"]
    rows = [news(title=title, event_key=str(i), url=f'https://example.test/{i}') for i, title in enumerate(titles)]
    leads, items = morning_news_picks(rows, instant('2026-11-09T00:31:00+00:00'))
    assert len(leads) == 1 and leads[0]['title'] in titles[1:3]
    assert [row['title'] for row in items] == [titles[3]]


def test_front_page_missing_closes_preserve_partial_amount_and_coverage(monitor):
    m, clock = monitor
    clock[0] = instant('2026-11-09T10:01:00+00:00')
    cn = {'market': 'CN', 'symbol': '600000.SS', 'currency': 'CNY', 'quantity': 2, 'average_cost': 80}
    raw = m.config_store.read()
    raw['portfolio'].update(positions=[cn, {**cn, 'market': 'HK', 'symbol': '0700.HK', 'currency': 'HKD'}])
    m.config_store.write(raw)
    m.context_provider = lambda: {'portfolio_snapshot': {'status': 'ready', 'quotes': [
        {**cn, 'price': 105, 'previous_close': 100, 'status': 'closed', 'quote_time': '2026-11-09T07:00:00+00:00'},
    ]}}
    report = done(m, m.trigger('GLOBAL', 'close'))['report']
    row = report['front_page']['portfolios'][0]
    assert (row['status'], row['covered'], row['total']) == ('partial', 1, 2)
    assert row['change_pct'] is None and row['daily_pnl'] == pytest.approx(10)


def test_refresh_creates_revision_and_preserves_original_report_and_pdf_identity(monitor):
    m, clock = monitor
    first = done(m, m.trigger('GLOBAL', 'morning'))
    clock[0] = instant('2026-11-09T03:00:00+00:00')
    second = done(m, m.trigger('GLOBAL', 'morning', refresh=True))
    assert first['id'] != second['id']
    assert (first['revision'], second['revision']) == (1, 2)
    assert m.get(first['id']) == first
    assert m._pdf_path(first) != m._pdf_path(second)
    assert second['report']['late'] and not second['report']['is_preopen']
    assert second['report']['window']['end'] == clock[0].isoformat()
    assert m.trigger('GLOBAL', 'morning')['report_id'] == second['id']
    with pytest.raises(ValueError):
        m.trigger('GLOBAL', 'morning', '2026-11-08', refresh=True)


def test_schedule_uses_chosen_beijing_times_once_and_does_not_backfill_missed_run(monitor):
    m, clock = monitor
    m._tick(); m._tick()
    reports = m.snapshot()['reports']
    assert len(reports) == 1 and reports[0]['kind'] == 'morning'
    done(m, {'report_id': reports[0]['id']})
    assert m.snapshot()['schedule']['next_close_at'] == '2026-11-09T10:00:00+00:00'
    clock[0] = instant('2026-11-10T04:00:00+00:00')
    m._tick()
    assert len(m.snapshot()['reports']) == 1
    assert m.snapshot()['schedule']['next_morning_at'] == '2026-11-11T00:30:00+00:00'
    for value in ('25:00', '1:00', '08:30:10', True):
        with pytest.raises(ValueError):
            m.update_settings({'morning_time': value})


def test_scheduled_and_manual_reports_use_their_skill_and_preserve_old_revisions(monitor):
    from quant_news_monitor.analysis_skills import save_skills
    from quant_news_monitor.briefing_skills import DEFAULTS
    m, clock = monitor
    calls = []
    def narrative(report, config):
        calls.append((report['kind'], report['analysis_skill']))
        return build_narrative(report, config)
    m.narrative_builder = narrative
    save_skills(m.config_store, {'morning': '# 晨间主线', 'close': '# 收盘复核'}, 'briefing')
    m._tick()
    first = done(m, {'report_id': m.snapshot()['reports'][0]['id']})
    assert calls[-1] == ('morning', '# 晨间主线')
    save_skills(m.config_store, {'morning': '# 新晨间策略', 'close': '# 收盘复核'}, 'briefing')
    clock[0] = instant('2026-11-09T03:00:00+00:00')
    updated = done(m, m.trigger('GLOBAL', 'morning', refresh=True))
    assert updated['report']['analysis_skill'] == '# 新晨间策略'
    assert m.get(first['id']) == first
    clock[0] = instant('2026-11-09T10:01:00+00:00')
    m._tick()
    close = next(row for row in m.snapshot()['reports'] if row['kind'] == 'close')
    done(m, {'report_id': close['id']})
    assert calls[-1] == ('close', '# 收盘复核')
    save_skills(m.config_store, {'morning': '', 'close': ''}, 'briefing')
    done(m, m.trigger('GLOBAL', 'close', refresh=True))
    assert calls[-1] == ('close', DEFAULTS['close'])


def test_news_balance_preserves_all_four_markets_and_cutoff(monitor):
    m, clock = monitor
    m.context_provider = lambda: {'news': [news(event_key=str(i), title='CN持仓'+str(i)) for i in range(300)]}
    r = done(m, m.trigger('GLOBAL', 'morning'))['report']
    facts, quotes, selected, targets = _evidence(r)
    assert {n['market'] for n in selected} == {'CN', 'US', 'HK', 'KR'}
    assert all(instant(n['published_at']) <= clock[0] for n in selected)
    assert len(r['news']) <= 200


def test_running_regeneration_requests_coalesce(monitor):
    m, _ = monitor
    m._executor.submit = Mock()
    first = m.trigger('GLOBAL', 'morning', refresh=True)
    second = m.trigger('GLOBAL', 'morning', refresh=True)
    assert first['accepted'] and not second['accepted']
    assert first['report_id'] == second['report_id']
    m._active.clear()


def test_legacy_schema_migration_retains_payloads_and_report_ids(tmp_path):
    path = tmp_path / 'config.json'
    path.write_text('{"storage":{"database":"news.db"}}', encoding='utf8')
    db = sqlite3.connect(tmp_path / 'briefing.db')
    db.execute('CREATE TABLE briefing_reports (id TEXT PRIMARY KEY,market TEXT,kind TEXT,session_date TEXT,status TEXT,created_at TEXT,completed_at TEXT,error TEXT,payload TEXT,UNIQUE(market,kind,session_date))')
    db.execute("INSERT INTO briefing_reports VALUES ('old','CN','morning','2026-11-09','ready','2026-11-09T00:00:00Z',NULL,NULL,'{\"title\":\"original\"}')")
    db.commit(); db.close()
    m = BriefingMonitor(path, lambda: {})
    try:
        assert m.get('old')['report'] == {'title': 'original'}
        assert m.get('old')['revision'] == 1
    finally:
        m.shutdown()


def global_model_fixture():
    r = fixture(); r['market'] = 'GLOBAL'
    for market in ('US', 'HK', 'KR'):
        r['quotes'].append({**r['quotes'][0], 'market': market, 'symbol': market, 'role': 'index'})
    answer = model_answer()
    for row in answer['reasoning']:
        row['contrary_refs'] = [ref for ref in row['contrary_refs'] if not ref.startswith('E')]
    answer['market_views'] = [{'market': market, 'summary': market+'市场解释', 'drivers': '由盈利和估值提出待验证原因',
                              'watch': '观察后续披露与相对表现', 'refs': ['Q'+str(i+1)]} for i, market in enumerate(('CN','US','HK','KR'))]
    return r, answer


def test_global_model_receives_one_cross_market_packet_and_requires_four_evidenced_views():
    r, answer = global_model_fixture()
    c = client(answer)
    output = build_narrative(r, config('openai'), client=c)
    assert output['mode'] == 'model' and len(output['market_views']) == 4
    request = c.responses.create.call_args.kwargs
    assert 'market_views' in request['text']['format']['schema']['required']
    schema = request['text']['format']['schema']
    fields = schema['properties']
    assert fields['market_views']['items']['properties']['refs']['maxItems'] == 8
    assert fields['reasoning']['items']['properties']['supporting_refs']['maxItems'] == 6
    assert '共同叙事' in request['input'][0]['content']
    packet = json.loads(request['input'][1]['content'])
    assert schema['$defs']['evidence_id']['enum'] == [row['id'] for row in packet['evidence']]
    assert fields['reasoning']['items']['properties']['supporting_refs']['items'] == {'$ref': '#/$defs/evidence_id'}
    assert fields['portfolio']['items']['properties']['target']['enum'] == list(packet['targets'])
    assert all(row.get('price_type') == 'completed_daily_close' and row.get('is_live') is False for row in packet['evidence'] if row['kind'] == 'quote')
    assert not any(row['kind'] == 'event' for row in packet['evidence'])
    answer['market_views'][3]['refs'] = ['Q1']
    output = build_narrative(r, config('openai'), client=client(answer))
    assert output['mode'] == 'evidence_rules'


def test_event_hypotheses_pin_news_and_exact_tracking_quote():
    report, answer = global_model_fixture()
    report['editorial_version'] = 2
    facts, _, _, _ = _evidence(report)
    event = next(row for row in facts if row['kind'] == 'news')
    quote = next(row for row in facts if row['kind'] == 'quote')
    answer['hypotheses'] = [{'event': '引用事件', 'sector': '半导体', 'signal': 'bullish',
        'target': f"{quote['market']}:{quote['symbol']}", 'impact': '盈利预期可能提高', 'validation': '看下一交易日表现与订单披露',
        'refs': [event['id'], quote['id']]}]
    sdk = client(answer)
    narrative = build_narrative(report, config('openai'), client=sdk)
    assert narrative['mode'] == 'model'
    assert narrative['hypotheses'][0]['event'] == event['label'].removeprefix('来源报道：')[:160]
    schema = sdk.responses.create.call_args.kwargs['text']['format']['schema']
    assert 'hypotheses' in schema['required']
    fields = schema['properties']['hypotheses']['items']['properties']
    assert fields['refs']['items'] == {'$ref': '#/$defs/evidence_id'}
    assert answer['hypotheses'][0]['target'] in fields['target']['enum']
    answer['hypotheses'][0]['target'] = 'US:UNVERIFIED'
    assert build_narrative(report, config('openai'), client=client(answer))['mode'] == 'evidence_rules'
