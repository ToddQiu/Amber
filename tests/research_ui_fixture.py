"""Disposable UI data; never opens the production configuration or database."""

import sys
import threading
from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"src"))

from test_webapp import make_config
from test_research_ledger import ENGINE, POLICY, quote, signal
from quant_news_monitor.models import iso_utc, utc_now
from quant_news_monitor.webapp import AppState, DashboardServer


if __name__ == "__main__":
    with TemporaryDirectory(prefix="quantify-research-ui-") as directory:
        state = AppState(make_config(Path(directory)), start_asset_monitor=False)
        ledger = state.research_ledger
        base = utc_now()-timedelta(hours=5)
        for index in range(12):
            start = base+timedelta(minutes=20*index)
            for asset in ("GOLD","BTC"):
                probability = [70,35,50,80][index%4]
                context = {"news":[{"title":"[UI TEST] Frozen news input", "summary":"Test-only evidence"}],"market":quote(start,asset=asset)}
                ledger.create_forecast(signal(start,probability,asset),quote(start,asset=asset),context,policy=POLICY,engine=ENGINE,now=start)
            ledger.advance([quote(start+timedelta(seconds=2),asset=a) for a in ("GOLD","BTC")],now=start+timedelta(seconds=2))
            end = start+timedelta(minutes=15)
            ledger.advance([quote(end,102 if index%3 else 98,asset=a) for a in ("GOLD","BTC")],now=end)
        start = utc_now()-timedelta(minutes=30)
        ledger.create_forecast(signal(start,asset="BTC"),quote(start),{},policy=POLICY,engine=ENGINE,now=start)
        ledger.advance([],now=utc_now())
        now = utc_now()
        for asset in ("GOLD","BTC"):
            for horizon in ("15m","1h","24h"):
                ledger.create_forecast(signal(now,65,asset,horizon),quote(now,asset=asset),{},policy=POLICY,engine=ENGINE,now=now)
        original = ledger.observe("social","x:ui-fixture",{"text":"[UI TEST] $MU bullish, source snapshot", "metrics":{"likes":3},"platform":"x","url":"https://example.com/test"},published_at=iso_utc(base-timedelta(hours=1)),now=base)
        ledger.record_analysis(original["id"],"US:MU",{"direction":1,"summary":"[UI TEST] Initial opinion"},started_at=base,completed_at=base+timedelta(seconds=1),engine="ui-test",metadata={"latency_seconds":1})
        ledger.observe("social","x:ui-fixture",{"text":"[UI TEST] $MU bearish, revised source snapshot", "metrics":{"likes":999},"platform":"x","url":"https://example.com/test"},published_at=iso_utc(base-timedelta(hours=1)),now=now)
        server = DashboardServer(("127.0.0.1",0),state)
        print(f"UI_TEST_URL=http://127.0.0.1:{server.server_port}/",flush=True)
        timer = threading.Timer(600,server.shutdown)
        timer.daemon = True
        timer.start()
        try:
            server.serve_forever()
        finally:
            timer.cancel()
            server.server_close()
            state.shutdown()
