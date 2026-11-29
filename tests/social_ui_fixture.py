"""Isolated UI fixture. Never reads or changes the production configuration/database."""

import json
import sys
import threading
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"src"))

from test_social_sentiment import config, post
from quant_news_monitor.webapp import AppState, DashboardServer


if __name__ == "__main__":
    with TemporaryDirectory(prefix="quantify-social-ui-") as directory:
        path = config(Path(directory))
        raw = json.loads(path.read_text(encoding="utf-8"))
        raw["auto_monitor_enabled"] = False
        raw["watchlist"].append({"market": "US", "symbol": "TEST", "name": "No Sample Test", "query": "TEST", "aliases": []})
        path.write_text(json.dumps(raw), encoding="utf-8")
        state = AppState(path, start_asset_monitor=False)
        records = [post(i, f"[UI TEST {i}] $MU bullish because earnings guidance and demand support the valuation", age=.25, platform=platform) for i, platform in enumerate(["x", "douyin", "threads", "xiaohongshu", "x", "threads"], start=1)]
        records += [post(30, "[UI TEST] $MU bearish because valuation seems very expensive"), post(31, "[UI TEST] $NVDA bearish"),
                    post(32, "[UI TEST] $NVDA bullish"), post(33, "[UI TEST] $NVDA earnings tomorrow")]
        records += [post(40, "[UI TEST baseline] $MU bullish", age=25)]
        state.social_monitor.store.save_posts(records)
        server = DashboardServer(("127.0.0.1", 0), state)
        print(f"UI_TEST_URL=http://127.0.0.1:{server.server_port}/", flush=True)
        # The disposable fixture stops itself even if the UI verification is interrupted.
        timer = threading.Timer(600, server.shutdown)
        timer.daemon = True
        timer.start()
        try:
            server.serve_forever()
        finally:
            timer.cancel()
            server.server_close()
            state.shutdown()
