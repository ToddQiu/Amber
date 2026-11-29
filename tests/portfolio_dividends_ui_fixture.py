"""Disposable dividend portfolio; never reads the user's holdings or credentials."""
import json
import sys
import threading
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock
from uuid import uuid4

sys.path.insert(0,str(Path(__file__).resolve().parents[1] / 'src'))
from test_webapp import make_config
from quant_news_monitor.models import iso_utc, utc_now
from quant_news_monitor.webapp import AppState, DashboardServer
from quant_news_monitor import dividend_announcements


if __name__ == '__main__':
    stop = Path(sys.argv[1])
    with TemporaryDirectory(prefix='stock-dividends-qa-') as directory:
        path = make_config(Path(directory))
        data = json.loads(path.read_text(encoding='utf-8'))
        symbols = ['000333.SZ','515000.SS','512480.SS','515230.SS','512890.SS','513310.SS','601169.SS','000543.SZ','513010.SS']
        positions = [dict(market='CN',symbol=symbol,name='测试持仓',quantity=100,average_cost=10,currency='CNY') for symbol in symbols]
        data['portfolio'] = dict(name='股息验证（隔离数据）',positions=positions,cash=100,cash_currency='CNY',base_currency='CNY')
        path.write_text(json.dumps(data,ensure_ascii=False),encoding='utf-8')
        state = AppState(path,start_asset_monitor=False)
        dividend_announcements.lookup=lambda market,symbol: {'items':[dict(symbol=symbol,currency='CNY',per_share=.5,
            notice_date='2026-01-01',record_date='2026-01-02',ex_date='2026-01-03',payment_date='',
            description='隔离测试公告：10派5元(含税)',source_url='https://example.test/disclosure')],
            'note':'隔离测试公告，不代表真实派息。'}
        state.portfolio_monitor._notifier = Mock(available=False)
        def refresh():
            stamp=iso_utc(utc_now())
            state.portfolio_monitor._save(dict(status='live',updated_at=stamp,interval_seconds=20,fx_rates={'CNY':1},fx_valid=True,errors=[],
                quotes=[dict(market='CN',symbol=symbol,price=11,previous_close=10,status='live',quote_time=stamp) for symbol in symbols]))
        state.portfolio_monitor.trigger_refresh=refresh
        refresh()
        state.config_store.save_dividend(dict(id=str(uuid4()),market='CN',symbol='512890.SS',currency='CNY',status='received',
            payment_date='2026-01-05',gross_amount=100,tax=20,fee=0,cash_action='record_only',note='隔离测试：历史到账'))
        state.config_store.save_dividend(dict(id=str(uuid4()),market='CN',symbol='601169.SS',currency='CNY',status='expected',
            payment_date='2026-12-01',gross_amount=150,tax=None,fee=None,cash_action='record_only',note='隔离测试：非真实分红公告'))
        server=DashboardServer(('127.0.0.1',0),state)
        def stop_when_requested():
            deadline=time.monotonic()+1200
            while time.monotonic()<deadline and not stop.exists():
                time.sleep(1)
            server.shutdown()
        threading.Thread(target=stop_when_requested,daemon=True).start()
        print(f'UI_TEST_URL=http://127.0.0.1:{server.server_port}/',flush=True)
        try:
            server.serve_forever()
        finally:
            server.server_close();state.shutdown()
