"""Isolated fixture server + explicitly authorized, never-visible Electron UI QA."""
from __future__ import annotations

import argparse
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import threading
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from quant_news_monitor.webapp import AppState, DashboardServer
from quant_news_monitor.security_master import normalize
from quant_news_monitor.models import NewsItem, Analysis, Alert
from quant_news_monitor.storage import NewsStore


def histories(target, year, **kwargs):
    now = datetime.now(timezone.utc)
    cursor = datetime(year - 1, 12, 15, tzinfo=timezone.utc)
    end = min(datetime(year, 12, 31, tzinfo=timezone.utc), now - timedelta(days=1))
    points = []
    while cursor <= end:
        if cursor.weekday() < 5:
            i = len(points)
            value = 100 * (1 + (.001 if target.endswith('AAPL') else .0003) * i) + 5 * math.sin(i / 9)
            points.append({'time': cursor.date().isoformat(), 'close': value, 'adjusted_close': value})
        cursor += timedelta(days=1)
    return {'year': year, 'currency': 'USD', 'source': 'QA隔离合成行情',
            'source_url': 'https://example.test/qa-history', 'observed_at': now.isoformat(), 'points': points}


def identity(market, symbol):
    market, symbol = normalize(market, symbol)
    return {'market': market, 'symbol': symbol, 'name': {'AAPL': 'Apple Inc.', 'MSFT': 'Microsoft Corporation', 'NVDA': 'NVIDIA Corporation'}.get(symbol, symbol),
            'currency': 'USD', 'source': 'QA隔离证券目录', 'source_url': 'https://example.test/qa', 'as_of': '2026-11-08',
            'asset_type': 'stock', 'sector': 'Electronic Technology', 'industry': 'Semiconductors'}


def make_report(kind):
    return {'title': 'QA隔离样例 · ' + ('盘前早报' if kind == 'morning' else '盘后晚报'), 'kind': kind,
            'market': 'US', 'session_date': '2026-11-06', 'generated_at': '2026-11-06T22:00:00+00:00', 'late': False,
            'window': {'start': '2026-11-05T21:00:00+00:00', 'end': '2026-11-06T21:30:00+00:00', 'timezone': 'America/New_York'},
            'summary': '这是隔离测试资料，用于验证报表操作、来源显示和红涨绿跌。',
            'quotes': [{'market': 'US', 'symbol': 'AAPL', 'name': '苹果测试', 'session_date': '2026-11-06', 'close': 120, 'change_pct': 2,
                        'currency': 'USD', 'source': 'QA合成报价', 'source_url': 'https://example.test/aapl', 'as_of': '2026-11-06T21:00:00Z', 'status': 'ready'},
                       {'market': 'US', 'symbol': 'MSFT', 'name': '微软测试', 'session_date': '2026-11-06', 'close': 75, 'change_pct': -2,
                        'currency': 'USD', 'source': 'QA合成报价', 'source_url': 'https://example.test/msft', 'as_of': '2026-11-06T21:00:00Z', 'status': 'ready'}],
            'news': [{'market': 'US', 'symbol': 'NVDA', 'title': 'QA样例：新增订单公告', 'source': 'QA合成公告', 'url': 'https://example.test/qa-news',
                      'published_at': '2026-11-06T13:00:00Z', 'related': True, 'signal': 'bullish', 'analysis': '测试逻辑：订单增长，仍需核对利润与交付。'}],
            'focus': [{'name': 'NVIDIA', 'symbol': 'NVDA', 'signal': 'bullish', 'reason': 'QA白名单研究样例'}], 'events': [], 'earnings': [],
            'review': {'note': 'QA冻结观点与收盘核对样例', 'items': [{'name': '苹果测试', 'symbol': 'AAPL', 'signal': 'bullish', 'change_pct': 2, 'matched': True}]},
            'sources': [{'name': 'QA合成资料', 'status': 'ready', 'as_of': '2026-11-06T21:00:00Z', 'note': '仅用于隔离界面测试'}],
            'coverage': {'quote_available': 2}, 'limitations': ['QA测试数据，不作为投资研究结果。']}


def main():
    parser = argparse.ArgumentParser(); parser.add_argument('--run-hidden-electron', action='store_true'); parser.add_argument('--overview-layout', action='store_true'); parser.add_argument('--pdf-diagnostic', action='store_true'); parser.add_argument('--pdf-without-dashboard-csp', action='store_true')
    args = parser.parse_args()
    if not args.run_hidden_electron:
        print('Prepared only. Launch requires the user-authorized --run-hidden-electron flag.'); return
    run_dir = ROOT / '.qa-runtime' / 'workbench-20261108' / datetime.now().strftime('run-%H%M%S-%f')
    run_dir.mkdir(parents=True)
    now = datetime.now(timezone.utc).isoformat()
    positions = [{'market': 'US', 'symbol': symbol, 'name': symbol, 'quantity': quantity, 'average_cost': 100, 'currency': 'USD'}
                 for symbol, quantity in [('AAPL', 50), ('MSFT', 40)]]
    whitelist = {'market': 'US', 'symbol': 'NVDA', 'name': 'NVIDIA Corporation', 'analysis': 'QA：分析订单、毛利和竞争风险',
                 'reason': 'QA：等待合理估值后分批建仓', 'created_at': now, 'updated_at': now}
    raw = {'auto_monitor_enabled': False, 'news_translation_enabled': False, 'fundamentals_enabled': False,
           'analysis': {'mode': 'rules'}, 'storage': {'database': 'data/monitor.db', 'alerts': 'data/alerts.jsonl'},
           'sources': {'google_news_rss': False, 'yahoo_finance_rss': False, 'bing_news_rss': False, 'inbox': 'data/inbox.jsonl', 'rss_feeds': []},
           'portfolio': {'name': 'QA隔离测试组合（合成数据）', 'positions': positions, 'base_currency': 'USD', 'cash': 1000, 'cash_currency': 'USD', 'principal': 10000, 'principal_currency': 'USD'},
           'watchlist': [{'market': row['market'], 'symbol': row['symbol'], 'name': row['name']} for row in positions + [whitelist]],
           'stock_whitelist': [whitelist]}
    if args.overview_layout:
        raw['stock_whitelist'].append({'market': 'HK', 'symbol': '0700.HK', 'name': 'QA空报告市场', 'analysis': '隔离空状态验证', 'reason': '测试选择市场'})
    config = run_dir / 'config.json'; config.write_text(json.dumps(raw, ensure_ascii=False), encoding='utf-8')
    state = AppState(config, start_asset_monitor=False)
    state.portfolio_monitor.trigger_refresh = lambda: None
    state.portfolio_monitor._snapshot.update({'quotes': [{'market': 'US', 'symbol': symbol, 'price': price, 'previous_close': previous, 'change_pct': (price / previous - 1) * 100,
                                                        'currency': 'USD', 'status': 'live', 'quote_time': now, 'source': 'QA隔离合成报价'}
                                                       for symbol, price, previous in [('AAPL', 120, 118), ('MSFT', 75, 77), ('NVDA', 130, 128)]],
                                              'fx_rates': {'CNY': 1, 'USD': 7, 'HKD': .9, 'KRW': .005}, 'updated_at': now, 'status': 'ready', 'errors': []})
    state.portfolio_research.performance = {'year': 2025, 'histories': {f'US:{s}': histories(f'US:{s}', 2025) for s in ['AAPL', 'MSFT']}, 'errors': [], 'observed_at': now}
    monitor = state.briefing_monitor
    monitor._schedules['US'] = {'calendar_status': 'ready', 'calendar_note': 'QA隔离交易日历', 'next_morning_at': now, 'next_close_at': now}
    with monitor._db() as db:
        for kind in ['morning', 'close']:
            db.execute('INSERT INTO briefing_reports (id,market,kind,session_date,status,created_at,completed_at,error,payload) VALUES (?,?,?,?,?,?,?,?,?)', ('qa-' + kind, 'US', kind, '2026-11-06', 'ready', now, now, None, json.dumps(make_report(kind), ensure_ascii=False)))
        if args.overview_layout:
            partial = make_report('morning'); partial['session_date'] = '2026-11-05'; partial['summary'] = 'QA历史报表：部分来源缺失，保留已核验的数据，不推断缺失行情。'
            partial['quotes'][1].update({'close': None, 'change_pct': None, 'status': 'unavailable', 'reason': 'QA来源暂不可用'})
            db.execute('INSERT INTO briefing_reports (id,market,kind,session_date,status,created_at,completed_at,error,payload) VALUES (?,?,?,?,?,?,?,?,?)', ('qa-partial','US','morning','2026-11-05','partial',now,now,None,json.dumps(partial,ensure_ascii=False)))
    if args.overview_layout:
        news_store = NewsStore(run_dir / 'data/monitor.db')
        at = datetime.now(timezone.utc) - timedelta(minutes=10)
        items = [NewsItem('US', symbol, f'QA合成：{symbol} {title}', 'QA隔离测试资料；用于验证长内容下内部滚动和数据布局，不代表真实市场事件。', 'manual', f'https://example.test/qa-layout-{i}', at - timedelta(minutes=i))
                 for i, (symbol,title) in enumerate([('AAPL','订单与收入增长，上调全年收入指引'),('MSFT','云业务投入增加，利润率承压'),('NVDA','发布新一代芯片，交付节奏仍待跟踪')])]
        news_store.add_items(items)
        for i,item in enumerate(items):
            analysis = Analysis('earnings', 1 if i != 1 else -1, .9,.8,1,.9,'short','QA：结合已发布数据跟踪订单和利润；后续仍需核对交付与竞争情况。',('QA合成测试',),'qa-fixture')
            news_store.save_analysis(item,analysis,at)
        alert = Alert(items[1].fingerprint, at, 'US','MSFT',items[1].title,items[1].url,-.8,'bearish','high','earnings','short','QA：成本与资本支出增加，关注现金流。',('QA合成测试',))
        news_store.create_alert(alert)
        (run_dir / 'data/alerts.jsonl').write_text(json.dumps(alert.as_dict(),ensure_ascii=False)+'\n',encoding='utf-8')
    server = DashboardServer(('127.0.0.1', 0), state)
    server_thread = threading.Thread(target=server.serve_forever, daemon=True); server_thread.start()
    url = f'http://127.0.0.1:{server.server_port}'
    print(json.dumps({'fixture_url': url, 'output': str(run_dir)}, ensure_ascii=True), flush=True)
    env = os.environ.copy(); env.pop('ELECTRON_RUN_AS_NODE', None)
    env['STOCK_QA_OUTPUT'] = str(run_dir)
    env['STOCK_QA_URL'] = url
    if args.pdf_diagnostic: env['STOCK_QA_DIAGNOSTIC'] = '1'
    if args.pdf_without_dashboard_csp: env['STOCK_QA_PDF_NO_DASHBOARD_CSP'] = '1'
    harness = 'qa_overview_layout_20261108.cjs' if args.overview_layout else 'qa_workbench_20261108.cjs'
    command = [str(ROOT / 'desktop/node_modules/electron/dist/electron.exe'), str(ROOT / 'scripts' / harness)]
    try:
        subprocess.run(['node', '--check', str(ROOT / 'scripts' / harness)], check=True, capture_output=True)
        startup = subprocess.STARTUPINFO() if os.name == 'nt' else None
        if startup:
            startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            startup.wShowWindow = subprocess.SW_HIDE
        with patch('quant_news_monitor.security_master.resolve', side_effect=identity), patch('quant_news_monitor.portfolio_research.fetch_performance_history', side_effect=histories):
            process = subprocess.run(command, cwd=ROOT, env=env, startupinfo=startup, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=150)
        (run_dir / 'electron.stdout.log').write_bytes(process.stdout); (run_dir / 'electron.stderr.log').write_bytes(process.stderr)
        print(process.stdout.decode('utf-8', errors='replace'))
        print('Electron return code:', process.returncode, flush=True)
        if process.returncode: print(process.stderr.decode('utf-8', errors='replace'))
        if process.returncode: raise SystemExit(process.returncode)
        if not args.overview_layout:
            final = state.config_store.read()
            nvda = next((row for row in final['portfolio']['positions'] if row['symbol'] == 'NVDA'), None)
            if not nvda or nvda.get('plan', {}).get('buy_reason') != 'QA：用户已编辑的买入原因':
                raise AssertionError('Whitelist buy flow did not preserve edited reason in the isolated server')
        print('PASS: isolated fixture UI checks completed; real profile untouched.')
    finally:
        server.shutdown(); server.server_close(); server_thread.join(2); state.shutdown()


if __name__ == '__main__':
    main()
