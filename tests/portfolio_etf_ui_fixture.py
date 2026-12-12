"""Isolated book with real public ETF disclosures and synthetic account values."""
import json
import sys
import threading
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from test_webapp import make_config
from quant_news_monitor.models import iso_utc, utc_now
from quant_news_monitor.webapp import AppState, DashboardServer
from quant_news_monitor.etf_research import save_holdings

if __name__=='__main__':
    fixture=json.loads(Path(sys.argv[1]).read_text(encoding='utf-8'))
    with TemporaryDirectory(prefix='stock-etf-qa-') as directory:
        config=make_config(Path(directory))
        data=json.loads(config.read_text(encoding='utf-8'))
        symbols=['AIPO','SOXL','INTW','GDXU','GS']
        data['portfolio']=dict(name='ETF 验证（隔离数据）',positions=[dict(market='US',symbol=s,name=s,quantity=10,average_cost=90,currency='USD',asset_type='stock') for s in symbols],cash=100,cash_currency='USD',base_currency='USD')
        config.write_text(json.dumps(data,ensure_ascii=False),encoding='utf-8')
        app=AppState(config,start_asset_monitor=False)
        stamp=iso_utc(utc_now())
        app.portfolio_monitor._notifier=Mock(available=False)
        app.portfolio_monitor._save(dict(status='live',updated_at=stamp,interval_seconds=20,fx_rates={'CNY':1,'USD':7},fx_valid=True,errors=[],quotes=[dict(market='US',symbol=s,price=100,previous_close=99,status='live',quote_time=stamp) for s in symbols]))
        save_holdings(app.research_ledger,fixture['funds'])
        app.portfolio_research.data=dict(histories={},peers=[],events=[],attention=[],errors=[],observed_at=stamp)
        app.portfolio_research.analysis=dict(funds={},errors=['US:AIPO: '+fixture['aipo_error']],observed_at=stamp)
        app.portfolio_research.refresh=lambda target:True
        server=DashboardServer(('127.0.0.1',0),app)
        timer=threading.Timer(900,server.shutdown);timer.daemon=True;timer.start()
        print('http://127.0.0.1:'+str(server.server_port),flush=True)
        try:server.serve_forever()
        finally:timer.cancel();server.server_close();app.shutdown()
