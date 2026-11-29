"""Isolated desktop UI fixture; never reads or writes the real user database."""
import sys
import threading
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from test_webapp import make_config
from quant_news_monitor.index_monitor import _empty_quote
from quant_news_monitor.webapp import AppState, DashboardServer


def index_quote(definition, timeout):
    return {**_empty_quote(definition), "price": 12345.67, "previous_close": 12000,
            "change_pct": 2.88, "quote_time": datetime.now(timezone.utc).isoformat()}


def etf_quote(ledger, symbol):
    return {"symbol": symbol, "fund": None, "warnings": ["QA 合成行情，仅用于交互测试"],
            "market": {"meta": {"symbol": symbol, "instrumentType": "ETF", "longName": "QA " + symbol},
                       "timestamp": [1760000000 + i * 86400 for i in range(65)],
                       "indicators": {"adjclose": [{"adjclose": [100 + i for i in range(65)]}]}}}


with TemporaryDirectory(prefix="stock-monitor-research-qa-") as folder, \
        patch("quant_news_monitor.index_monitor._fetch_index_quote", side_effect=index_quote), \
        patch("quant_news_monitor.index_monitor.IndexMonitor._refresh_references"), \
        patch("quant_news_monitor.webapp.load_etf", side_effect=etf_quote):
    app = AppState(make_config(Path(folder)), start_asset_monitor=False)
    app.index_monitor.start()
    for ticker, name in (("MSFT", "Microsoft Corporation"), ("NVDA", "NVIDIA Corporation")):
        app.research_ledger.save_card({"name": name, "target": "US:" + ticker, "kind": "stock", "stance": "neutral",
                                      "facts": "QA fixture only", "fundamentals": "资料待补充", "scenarios": {}, "evidence": []})
    server = DashboardServer(("127.0.0.1", 0), app)
    timer = threading.Timer(1800, server.shutdown)
    timer.daemon = True
    timer.start()
    print(f"http://127.0.0.1:{server.server_port}", flush=True)
    try:
        server.serve_forever()
    finally:
        timer.cancel()
        server.server_close()
        app.shutdown()
