"""Temporary, synthetic UI data; never opens the user's configuration or database."""
import math
import sys
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from test_webapp import make_config
from quant_news_monitor.security_master import normalize, CURRENCIES, cached_identity
from quant_news_monitor.portfolio_chart import build_technical_analysis
from quant_news_monitor.webapp import AppState, DashboardServer, _watch_news_factors


def identity(market, symbol):
    market, symbol = normalize(market, symbol)
    return {**(cached_identity(market, symbol) or {"name": "QA " + symbol}),
            "market": market, "symbol": symbol, "currency": CURRENCIES[market], "source": "QA 合成目录"}


def chart(market, symbol, period, mode="daily"):
    delta = 60 if mode == "intraday" else 604800 if mode == "weekly" else 86400
    end = int(datetime(2026, 10, 23, 7, tzinfo=timezone.utc).timestamp())
    candles = []
    for i in range(120):
        price = 100 + i * .1 + math.sin(i / 4) * 3
        stamp = end - (119 - i) * delta
        candles.append({"timestamp": stamp, "date": datetime.fromtimestamp(stamp, timezone.utc).isoformat() if mode == "intraday" else datetime.fromtimestamp(stamp, timezone.utc).date().isoformat(),
                        "open":price-.4,"high":price+1,"low":price-1,"close":price,"volume":1000+i*5})
    return {"symbol":symbol,"mode":mode,"kind":"candlestick","period":period,"interval":{"daily":"1d","weekly":"1wk","intraday":"1m"}[mode],
            "currency":CURRENCIES[market],"exchange_timezone":"Asia/Shanghai","candles":candles,
            "stats":{"latest":candles[-1]["close"],"high":115,"low":96,"points":120,"change_pct":2,"latest_timestamp":end},
            "technical":build_technical_analysis(candles,mode=mode,is_fund=False),
            "note":"QA 合成行情，仅用于交互测试", "source":"QA fixture", "source_url":"https://example.com/qa-chart"}


with TemporaryDirectory(prefix="stock-watch-chart-qa-") as folder, \
        patch("quant_news_monitor.security_master.resolve", side_effect=identity), \
        patch("quant_news_monitor.webapp.fetch_portfolio_chart", side_effect=chart):
    app = AppState(make_config(Path(folder)), start_asset_monitor=False)
    app.config_store.add_watch_item({"market":"KR","symbol":"000660.KS","name":"SK Hynix"})
    app.config_store.add_position({"market":"US","symbol":"MU","quantity":10,"average_cost":100})
    original = app.dashboard
    def dashboard(*args, **kwargs):
        data = original(*args, **kwargs)
        for watch in data["watchlist"]:
            rows = [{"market":watch["market"],"symbol":watch["symbol"],"score":score,"evidence_status":"supported",
                     "analysis_metadata":{"direction_eligible":True},"impact_reason":reason,"analysis_summary":reason,
                     "title":"测试新闻："+reason,"source":"QA 合成新闻","published_at":"2026-10-24T09:00:00Z","url":"https://example.com/qa-news"}
                    for score, reason in [(.6,"测试：订单增长支持收入"),(-.5,"测试：成本增加挤压利润")]]
            watch["news_factors"] = next(iter(_watch_news_factors(rows).values()))
            watch["news_factors"]["window_hours"] = 72
        return data
    app.dashboard = dashboard
    server = DashboardServer(("127.0.0.1",0), app)
    timer = threading.Timer(1800,server.shutdown); timer.daemon=True; timer.start()
    print(f"http://127.0.0.1:{server.server_port}",flush=True)
    try:
        server.serve_forever()
    finally:
        timer.cancel(); server.server_close(); app.shutdown()
