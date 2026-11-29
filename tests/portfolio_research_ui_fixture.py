"""Temporary workspace for destructive UI checks, isolated from real positions."""
import math
import sys
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from test_webapp import make_config
from quant_news_monitor.webapp import AppState, DashboardServer

with TemporaryDirectory(prefix='stock-portfolio-research-qa-') as folder:
    app = AppState(make_config(Path(folder)), start_asset_monitor=False)
    now = datetime.now(timezone.utc)
    for symbol in ('AAPL', 'MSFT'):
        app.config_store.add_position({'market':'US','symbol':symbol,'name':'Orange','quantity':2,'average_cost':100,'currency':'USD'})
    app.portfolio_monitor._snapshot = {'status':'live','updated_at':now.isoformat(),'quotes':[
        {'symbol':symbol,'price':120,'previous_close':110,'currency':'USD','status':'live','quote_time':now.isoformat()} for symbol in ('AAPL','MSFT')],
        'fx_rates':{'CNY':1,'USD':7,'HKD':0.9},'errors':[]}
    app.config_store.set_portfolio_account({'base_currency':'USD','principal':2800,'principal_currency':'CNY','cash':70,'cash_currency':'CNY','owner':'QA analyst','strategy':'QA growth','benchmark':'US:SPY'})
    points = [{'time':(now-timedelta(days=140-i)).isoformat(),'close':100+i+math.sin(i),'adjusted_close':100+i+math.sin(i),'volume':1000+i} for i in range(139)]
    peers = [{'target':'US:'+symbol,'name':name,'market':'US','industry':'Application Software','sector':'Technology','source':'QA fixture only','source_url':'https://www.apple.com/newsroom/','observed_at':now.isoformat(),
        'market_cap':{'value':value,'basis':'QA market cap','as_of':now.isoformat(),'currency':'USD'},'revenue_growth':{'value':12,'basis':'QA YoY %','as_of':now.isoformat(),'period':'2026Q2','currency':'percent'}} for symbol,name,value in [('AAPL','Apple Inc.',1000),('MSFT','Microsoft Corporation',1200)]]
    if '--peer-engine' in sys.argv:
        for i, row in enumerate(peers):
            row.update(currency='USD', asset_type='stock')
            for metric, value in dict(pe=20-i*2, ps=4-i, net_margin=12+i, fcf_margin=10+i, leverage=1, dividend_yield=3, payout_ratio=30+i*90).items():
                row[metric] = dict(value=value, basis='QA '+metric, currency='ratio' if metric in ('pe','ps','leverage') else 'percent',
                                   as_of=now.isoformat(), period='2026Q2')
    consensus = {'US:AAPL': {'target': 'US:AAPL', 'source': 'QA synthetic consensus', 'source_url': 'https://www.apple.com/newsroom/', 'observed_at': now.isoformat(), 'annual': {'asOf': None, 'rows': [
        {'fiscalEnd': 'Jun '+str(now.year+1), 'consensusEPSForecast': 10, 'highEPSForecast': 12, 'lowEPSForecast': 8, 'noOfEstimates': 20, 'up': 3, 'down': 1},
        {'fiscalEnd': 'Jun '+str(now.year+2), 'consensusEPSForecast': 15, 'highEPSForecast': 20, 'lowEPSForecast': 12, 'noOfEstimates': 15, 'up': 1, 'down': 0}]}}}
    app.portfolio_research.data = {'consensus':consensus,'benchmark':'US:SPY','histories':{'US:'+s:{'points':points,'currency':'USD','source':'QA synthetic daily prices','observed_at':now.isoformat()} for s in ('AAPL','MSFT','SPY')},
        'events':[{'target':'US:AAPL','title':'QA Earnings','date':(now+timedelta(days=7)).date().isoformat(),'status':'estimated','source_url':'https://www.apple.com/newsroom/','observed_at':now.isoformat()}],
        'peers':peers,'posts':[],'errors':[],'attention':[],'observed_at':now.isoformat()}
    if '--event-linkage' in sys.argv:
        app.portfolio_research.data['posts'] = [{'title': 'QA synthetic event evidence, not live investment information',
            'targets': ['US:AAPL'], 'url': 'https://www.apple.com/newsroom/', 'source': 'QA synthetic only',
            'published_at': (now-timedelta(days=6)).isoformat(), 'observed_at': (now-timedelta(days=4)).isoformat()}]
    if '--attention' in sys.argv:
        attention = []
        for i in range(240):
            at = now-timedelta(days=250-i)
            for platform in ('新闻', '小红书'):
                attention.append(dict(target='US:AAPL', platform=platform, date=at.date().isoformat(),
                    observed_at=at.isoformat(), count=85 if i % 17 < 2 else 10+i % 13, total=100,
                    source='QA synthetic only', coverage='fixed synthetic QA', source_url='https://example.org', closed=True, complete=True))
        app.portfolio_research.data['attention'] = attention
        app.portfolio_research.data['target'] = 'US:AAPL'
    # Keep the UI refresh control deterministic and free of external traffic.
    app.portfolio_research.refresh = lambda target: True
    if '--backtest-learning' in sys.argv:
        def fixture_chart(market, symbol, period=None, mode='daily'):
            if symbol == 'SPY':
                raise ValueError('QA benchmark temporarily unavailable')
            return dict(points=points, currency='USD', source='QA refreshed daily prices', observed_at=now.isoformat())
        app.portfolio_chart = fixture_chart
    server = DashboardServer(('127.0.0.1',0),app)
    timer=threading.Timer(900,server.shutdown);timer.daemon=True;timer.start()
    print('http://127.0.0.1:'+str(server.server_port),flush=True)
    try: server.serve_forever()
    finally: timer.cancel();server.server_close();app.shutdown()
